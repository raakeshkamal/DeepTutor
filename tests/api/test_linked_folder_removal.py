"""No route or helper may reach a deleted linked-folder method (LEAR-90).

The folder-link endpoints were deleted with the feature. A surviving caller of
``get_linked_folders`` turned every folder sync into a 500, and the full suite
missed it because nothing exercised the route. This test walks the module for
methods the manager no longer defines and asserts the routes are gone.
"""

from __future__ import annotations

import inspect

import pytest

from deeptutor.api.main import app
from deeptutor.api.routers import knowledge as knowledge_router
from deeptutor.knowledge.manager import KnowledgeBaseManager

DELETED_METHODS = (
    "link_folder",
    "unlink_folder",
    "get_linked_folders",
    "detect_folder_changes",
    "update_folder_sync_state",
    "scan_linked_folder",
)


@pytest.mark.parametrize("method", DELETED_METHODS)
def test_manager_no_longer_defines_the_linked_folder_helpers(method):
    assert not hasattr(KnowledgeBaseManager, method)


def test_the_router_never_calls_a_deleted_manager_method():
    source = inspect.getsource(knowledge_router)
    for method in DELETED_METHODS:
        assert f".{method}(" not in source, f"knowledge router still calls {method}"


def test_folder_link_routes_are_not_served():
    served = {getattr(route, "path", None) for route in app.routes}
    for gone in (
        "/api/knowledge-bases/{kb_name}/link-folder",
        "/api/knowledge-bases/{kb_name}/linked-folders",
        "/api/knowledge-bases/{kb_name}/linked-folders/{folder_id}",
        "/api/knowledge-bases/{kb_name}/sync-folder/{folder_id}",
        "/api/knowledge-bases/probe-folder",
        "/api/knowledge-bases/connect-folder",
    ):
        assert gone not in served


def test_the_openapi_schema_no_longer_advertises_them():
    paths = app.openapi()["paths"]
    for gone in (
        "/api/knowledge-bases/{kb_name}/link-folder",
        "/api/knowledge-bases/{kb_name}/linked-folders",
        "/api/knowledge-bases/{kb_name}/linked-folders/{folder_id}",
        "/api/knowledge-bases/{kb_name}/sync-folder/{folder_id}",
    ):
        assert gone not in paths
