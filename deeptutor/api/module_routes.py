"""Assemble installed module routes for the single-user local server."""

from fastapi import FastAPI

from deeptutor.api.router_loader import RouterLoader
from deeptutor.modules.catalog import manifests, module_enabled


def mount_module_routes(app: FastAPI, loader: RouterLoader) -> None:
    routes = [
        route
        for name, module in manifests().items()
        if module_enabled(name)
        for route in module["routes"]
    ]
    unavailable = tuple(
        prefix
        for name, row in manifests().items()
        if not module_enabled(name)
        for prefix in row.get("http_paths", [])
    )
    for route in sorted(routes, key=lambda row: row["order"]):
        loader.include(
            route["reference"],
            **route["options"],
            exclude_paths=unavailable,
            dependencies=[],
        )
    loader.include(
        "deeptutor.api.routers.modules:router",
        prefix="/api/modules",
        tags=["modules"],
    )
