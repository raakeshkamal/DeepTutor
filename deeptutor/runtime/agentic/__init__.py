"""Tool-dispatch primitives shared by the mastery tutor loop."""

from importlib import import_module

__all__ = [
    "MAX_PARALLEL_TOOL_CALLS",
    "DispatchOutcome",
    "dispatch_tool_calls",
    "execute_tool_call",
    "missing_args_message",
    "unsatisfied_required_args",
]

_EXPORT_MODULES = {
    "MAX_PARALLEL_TOOL_CALLS": "tool_dispatch",
    "DispatchOutcome": "tool_dispatch",
    "dispatch_tool_calls": "tool_dispatch",
    "execute_tool_call": "tool_dispatch",
    "missing_args_message": "tool_arg_guard",
    "unsatisfied_required_args": "tool_arg_guard",
}


def __getattr__(name: str):
    module = _EXPORT_MODULES.get(name)
    if module is None:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    value = getattr(import_module(f"{__name__}.{module}"), name)
    globals()[name] = value
    return value
