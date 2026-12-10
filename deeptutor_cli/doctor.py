"""``deeptutor doctor``: report exactly what a fresh install is missing.

One line per concern — contract YAML, provider key, knowledge base, and
ports — so a new person can fix setup from this output alone (LEAR-89).
The exit code is nonzero only when the server cannot start or cannot
reach a model: an invalid contract, or a declared credential with no
value from any source. Knowledge-base absence and port state are
reported as findings; an occupied port usually means DeepTutor is
already running, which is healthy.
"""

from __future__ import annotations

import socket


def _port_in_use(port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.settimeout(0.25)
        return sock.connect_ex(("127.0.0.1", port)) == 0


def run_doctor() -> int:
    problems = 0

    from deeptutor.inference_contract import contract_candidates, load_contract

    contract_path = next(
        (str(path) for path in contract_candidates() if path.is_file()), None
    )
    contract = None
    if contract_path is None:
        print("YAML        missing: no inference.yaml found")
        problems += 1
    else:
        try:
            contract = load_contract()
            print(f"YAML        ok      {contract_path} (schema {contract.schema_version})")
        except Exception as exc:
            print(f"YAML        INVALID {contract_path}: {exc}")
            problems += 1

    if contract is None:
        print("Key         unknown (contract did not load)")
        problems += 1
    else:
        from deeptutor.inference_contract import secret_value

        missing = [
            spec.env for spec in contract.secrets if not secret_value(spec.env)
        ]
        if missing:
            print(f"Key         missing {', '.join(missing)}")
            problems += 1
        else:
            names = ", ".join(spec.env for spec in contract.secrets) or "none declared"
            print(f"Key         ok      {names} present")

    try:
        from deeptutor.knowledge.manager import KnowledgeBaseManager
        from deeptutor.services.path_service import get_path_service

        # Same base the kb CLI commands use, not the manager's cwd-relative
        # default, so doctor agrees with `deeptutor kb list` anywhere.
        base_dir = get_path_service().project_root / "data" / "knowledge_bases"
        names = KnowledgeBaseManager(base_dir=str(base_dir)).list_knowledge_bases()
    except Exception as exc:
        names = []
        print(f"Knowledge base unknown ({type(exc).__name__})")
    if names:
        print(f"Knowledge base ok      {len(names)} configured: {', '.join(names)}")
    elif contract is not None:
        print("Knowledge base missing  no knowledge base configured yet")
        problems += 1

    try:
        from deeptutor.services.config import load_system_settings

        settings = load_system_settings()
        for label, key in (("backend", "backend_port"), ("frontend", "frontend_port")):
            port = int(settings[key])
            state = "in use (already running?)" if _port_in_use(port) else "free"
            print(f"Ports       {label} {port} {state}")
    except Exception as exc:
        print(f"Ports       unknown ({type(exc).__name__})")

    if problems:
        print(f"Doctor: NOT READY ({problems} problem(s))")
        return 1
    print("Doctor: ready")
    return 0
