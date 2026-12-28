"""Owner-private GitHub credentials; never import another application's login."""

from __future__ import annotations

from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from dataclasses import asdict, dataclass, field
import json
import os
from pathlib import Path
import stat
import sys
import tempfile
import threading
from typing import Any, BinaryIO


class _UnsafePathError(RuntimeError):
    pass


def _is_reparse_point(path: Path) -> bool:
    try:
        attributes = getattr(os.lstat(path), "st_file_attributes", 0)
    except FileNotFoundError:
        return False
    return bool(attributes & getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0))


def _unsafe_path() -> _UnsafePathError:
    return _UnsafePathError("GitHub Copilot credential storage uses an unsafe filesystem path.")


def _assert_safe_directory(path: Path) -> None:
    if path.is_symlink() or _is_reparse_point(path):
        raise _unsafe_path()
    if path.exists() and not path.is_dir():
        raise _unsafe_path()


def _assert_safe_regular_path(path: Path) -> None:
    _assert_safe_directory(path.parent)
    if path.is_symlink() or _is_reparse_point(path):
        raise _unsafe_path()
    if path.exists() and not path.is_file():
        raise _unsafe_path()


@contextmanager
def _locked_file(path: Path) -> Iterator[BinaryIO]:
    _assert_safe_regular_path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a+b") as handle:
        os.chmod(path, stat.S_IRUSR | stat.S_IWUSR)
        handle.seek(0, os.SEEK_END)
        if handle.tell() == 0:
            handle.write(b"\0")
            handle.flush()
        handle.seek(0)
        if sys.platform == "win32":
            import msvcrt

            msvcrt.locking(handle.fileno(), msvcrt.LK_LOCK, 1)
        else:
            import fcntl

            fcntl.flock(handle.fileno(), fcntl.LOCK_EX)
        try:
            yield handle
        finally:
            handle.seek(0)
            if sys.platform == "win32":
                msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                fcntl.flock(handle.fileno(), fcntl.LOCK_UN)


def _atomic_write_json(path: Path, payload: Mapping[str, Any]) -> None:
    _assert_safe_regular_path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temp_name = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=path.parent)
    temp_path = Path(temp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as handle:
            json.dump(payload, handle, ensure_ascii=False, indent=2)
            handle.write("\n")
            handle.flush()
            os.fsync(handle.fileno())
        os.chmod(temp_path, stat.S_IRUSR | stat.S_IWUSR)
        os.replace(temp_path, path)
    finally:
        temp_path.unlink(missing_ok=True)



@dataclass(frozen=True)
class GitHubToken:
    access: str = field(repr=False)
    expires: int
    account_id: str | None = None


class GitHubCopilotStorage:
    def __init__(self, owner_root: Path) -> None:
        self.root = owner_root / "private" / "github-copilot"
        self.credentials_path = self.root / "credentials.v1.json"
        self._thread_lock = threading.Lock()

    @contextmanager
    def _locked(self) -> Iterator[None]:
        try:
            with self._thread_lock:
                for directory in (self.root.parent, self.root):
                    _assert_safe_directory(directory)
                    directory.mkdir(parents=True, exist_ok=True)
                    os.chmod(directory, stat.S_IRWXU)
                with _locked_file(self.root / "auth.lock"):
                    _assert_safe_regular_path(self.credentials_path)
                    yield
        except _UnsafePathError as exc:
            raise RuntimeError("GitHub Copilot credential storage uses an unsafe path.") from exc

    def load(self) -> GitHubToken | None:
        with self._locked():
            if not self.credentials_path.exists():
                return None
            try:
                payload = json.loads(self.credentials_path.read_text(encoding="utf-8"))
                if not isinstance(payload, dict) or payload.get("schema_version") != 1:
                    raise ValueError("Invalid schema")
                access = payload.get("access")
                expires = payload.get("expires")
                account = payload.get("account_id")
                if (
                    not isinstance(access, str)
                    or not access
                    or type(expires) is not int
                    or (account is not None and not isinstance(account, str))
                ):
                    raise ValueError("Invalid credential fields")
                return GitHubToken(access=access, expires=expires, account_id=account)
            except (OSError, ValueError) as exc:
                raise RuntimeError(
                    "Stored GitHub Copilot credentials are invalid. "
                    "Run: deeptutor provider login github-copilot"
                ) from exc

    def save(self, token: GitHubToken) -> None:
        with self._locked():
            _atomic_write_json(self.credentials_path, {"schema_version": 1, **asdict(token)})


def get_github_copilot_storage() -> GitHubCopilotStorage:
    from deeptutor.multi_user.paths import get_owner_secrets_dir
    from deeptutor.runtime.home import get_runtime_home

    # Resolve the home per call: `init --home` can change it after paths was imported.
    return GitHubCopilotStorage(get_owner_secrets_dir(runtime_home=get_runtime_home()))
