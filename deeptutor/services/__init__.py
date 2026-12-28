"""Services Layer
==============

Shared service layer for DeepTutor:
- LLM shared helpers (router, capabilities, metering)
- Embedding client and configuration
- The LlamaIndex RAG pipeline
- Prompt management
- System setup utilities
- Configuration loading

Usage:
    from deeptutor.services.llm import get_llm_config
    from deeptutor.services.embedding import get_embedding_client
    from deeptutor.services.rag import RAGService
    from deeptutor.services.prompt import get_prompt_manager
    from deeptutor.services.setup import init_user_directories
    from deeptutor.services.config import load_config_with_main
"""

# Keep service package import side-effects minimal.
# Modules are lazy-loaded in __getattr__ to avoid circular imports.
from .path_service import PathService, get_path_service

__all__ = [
    "llm",
    "embedding",
    "rag",
    "prompt",
    "search",
    "setup",
    "session",
    "config",
    "PathService",
    "get_path_service",
]


def __getattr__(name: str):
    """Lazy import for modules that depend on heavy libraries."""
    import importlib

    if name == "llm":
        return importlib.import_module("deeptutor.services.llm")
    if name == "prompt":
        return importlib.import_module("deeptutor.services.prompt")
    if name == "setup":
        return importlib.import_module("deeptutor.services.setup")
    if name == "session":
        return importlib.import_module("deeptutor.services.session")
    if name == "config":
        return importlib.import_module("deeptutor.services.config")
    if name == "rag":
        return importlib.import_module("deeptutor.services.rag")
    if name == "embedding":
        return importlib.import_module("deeptutor.services.embedding")
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
