"""Worker identity follows a flock file, never the hostname (LEAR-90)."""

from __future__ import annotations

import os

import psutil

from deeptutor.runtime.coordination.worker_identity import (
    new_worker_id,
    owner_process_may_be_alive,
)


def test_new_worker_id_is_local_and_holds_its_lock(tmp_path, monkeypatch):
    monkeypatch.setenv("DEEPTUTOR_HOME", str(tmp_path))
    worker_id = new_worker_id()
    assert worker_id.startswith(f"local:{os.getpid()}:")
    assert owner_process_may_be_alive({"owner_id": worker_id}) is True
    locks = list((tmp_path / "run" / "workers").glob("*.lock"))
    assert len(locks) == 1


def test_dead_worker_id_is_not_alive(tmp_path, monkeypatch):
    monkeypatch.setenv("DEEPTUTOR_HOME", str(tmp_path))
    forged = f"local:{os.getpid()}:deadbeef:1.0"
    assert owner_process_may_be_alive({"owner_id": forged}) is False


def test_foreign_hostname_no_longer_protects_a_dead_owner(tmp_path, monkeypatch):
    monkeypatch.setenv("DEEPTUTOR_HOME", str(tmp_path))
    born = psutil.Process().create_time()
    legacy = f"renamed-host:{os.getpid()}:abc12345:{born}"
    # No lock file exists for this incarnation and the hostname changed,
    # so recovery may reap the turn instead of waiting forever.
    assert owner_process_may_be_alive({"owner_id": legacy}) is False
