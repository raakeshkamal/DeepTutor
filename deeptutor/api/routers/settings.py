"""Settings API Router
===================

The handful of interface-preferences endpoints the mastery shell reads:
public UI projection, learning typography, page customization, chat attachment
limits, and LLM options. The rest of the upstream settings surface (drafts,
presets, profile import/export, readiness, provider edits, connection tests,
tour, usage, themes, sidebar, enabled tools) was removed with the settings UI.
"""

from __future__ import annotations

import json
import logging
from typing import Any, Literal

from fastapi import APIRouter
from pydantic import BaseModel, field_validator

logger = logging.getLogger(__name__)

from deeptutor.multi_user.context import get_current_user
from deeptutor.multi_user.model_access import allowed_llm_options
from deeptutor.services.config import get_model_catalog_service, get_runtime_settings_service
from deeptutor.services.config.runtime_settings import (
    CHAT_ATTACHMENT_CHARS_RANGE,
    CHAT_ATTACHMENT_MAX_FILE_MB_RANGE,
    CHAT_ATTACHMENT_MAX_TOTAL_MB_RANGE,
    compute_ws_max_size,
)
from deeptutor.services.model_selection import list_llm_options
from deeptutor.services.path_service import get_path_service
from deeptutor.services.settings.interface_settings import (
    DEFAULT_UI_SETTINGS as INTERFACE_DEFAULTS,
)
from deeptutor.services.settings.interface_settings import (
    atomic_update,
    resolve_display_settings,
    resolve_languages,
    sanitize_enabled_tools,
)
from deeptutor.tools.builtin import USER_TOGGLEABLE_TOOL_NAMES


# --- merged from deeptutor.services.settings.page_customization ---

from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

ShortText = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=160)]
PromptText = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=4000)]
Guide = Literal["explain", "solve", "practice", "plan", "research"]


class StarterPrompt(BaseModel):
    model_config = ConfigDict(extra="forbid")
    label: ShortText
    prompt: PromptText


class ComposerControls(BaseModel):
    model_config = ConfigDict(extra="forbid")
    preferences: bool = True


class ChatPageCustomization(BaseModel):
    model_config = ConfigDict(extra="forbid")
    hidden_modes: list[ShortText] = Field(default_factory=list, max_length=64)
    controls: ComposerControls = Field(default_factory=ComposerControls)
    # Missing group follows translated defaults; [] deliberately removes all its prompts.
    starters: dict[Guide, Annotated[list[StarterPrompt], Field(max_length=20)]] = Field(
        default_factory=dict
    )


class LearningPageCustomization(BaseModel):
    model_config = ConfigDict(extra="forbid")
    hidden_features: list[Literal["books", "mastery", "practice", "reading"]] = Field(
        default_factory=list, max_length=4
    )


class PageCustomization(BaseModel):
    chat: ChatPageCustomization = Field(default_factory=ChatPageCustomization)
    learning: LearningPageCustomization = Field(default_factory=LearningPageCustomization)

router = APIRouter()
public_router = APIRouter()


def _settings_file():
    return get_path_service().get_settings_file("interface")


DEFAULT_SIDEBAR_NAV_ORDER = {
    "start": ["/", "/history", "/knowledge-bases"],
    "learnResearch": ["/question", "/solver", "/research", "/co_writer"],
}

DEFAULT_UI_SETTINGS = {
    **INTERFACE_DEFAULTS,
    "sidebar_description": "✨ Data Intelligence Lab @ HKU",
    "sidebar_nav_order": DEFAULT_SIDEBAR_NAV_ORDER,
    "enabled_optional_tools": list(USER_TOGGLEABLE_TOOL_NAMES),
    "chat_response_timeout": 180,
}


class DisplaySettings(BaseModel):
    """Account-scoped learning text preferences; no interface chrome settings."""

    content_font_scale: Literal[90, 100, 110, 125, 150] = 100
    content_line_spacing: Literal["compact", "normal", "relaxed"] = "normal"

    @field_validator("content_font_scale", mode="before")
    @classmethod
    def validate_font_scale(cls, value: Any) -> Any:
        """Reject coerced strings, floats and booleans as preference values."""
        if type(value) is not int:
            raise ValueError("content_font_scale must be an integer percentage")
        return value


def load_ui_settings() -> dict[str, Any]:
    settings_file = _settings_file()
    if settings_file.exists():
        try:
            with open(settings_file, encoding="utf-8") as handle:
                saved = json.load(handle)
                merged = {
                    **DEFAULT_UI_SETTINGS,
                    **saved,
                    **resolve_languages(saved),
                    **resolve_display_settings(saved),
                }
                merged["enabled_optional_tools"] = sanitize_enabled_tools(
                    merged.get("enabled_optional_tools")
                )
                return merged
        except Exception:
            pass
    return DEFAULT_UI_SETTINGS.copy()


def _chat_attachments_payload() -> dict[str, Any]:
    service = get_runtime_settings_service()
    stored = service.load_system(include_process_overrides=False)
    effective = service.load_system(include_process_overrides=True)
    max_total_bytes = int(effective["chat_attachment_max_total_mb"]) * 1024 * 1024
    return {
        "settings": {
            "max_file_mb": stored["chat_attachment_max_file_mb"],
            "max_total_mb": stored["chat_attachment_max_total_mb"],
            "max_chars_per_doc": stored["chat_attachment_max_chars_per_doc"],
            "max_chars_total": stored["chat_attachment_max_chars_total"],
        },
        "effective": {
            "max_file_bytes": int(effective["chat_attachment_max_file_mb"]) * 1024 * 1024,
            "max_total_bytes": max_total_bytes,
            "max_chars_per_doc": effective["chat_attachment_max_chars_per_doc"],
            "max_chars_total": effective["chat_attachment_max_chars_total"],
            "ws_max_size": compute_ws_max_size(max_total_bytes),
        },
        "bounds": {
            "max_file_mb": list(CHAT_ATTACHMENT_MAX_FILE_MB_RANGE),
            "max_total_mb": list(CHAT_ATTACHMENT_MAX_TOTAL_MB_RANGE),
            "chars": list(CHAT_ATTACHMENT_CHARS_RANGE),
        },
        "restart_required_for_larger_uploads": True,
    }


@router.get("/chat-attachments")
async def get_chat_attachment_settings():
    """Chat attachment policy. Readable by any user — the composer needs the
    caps to gate file picks client-side."""
    return _chat_attachments_payload()


@router.get("/llm-options")
async def get_llm_options():
    if not get_current_user().is_admin:
        return allowed_llm_options()
    return list_llm_options(get_model_catalog_service().load())


PRESESSION_UI_FIELDS = ("theme", "language", "response_language")


@public_router.get("/ui")
async def get_ui_settings():
    """Return the pre-session UI preferences: theme and the two languages."""
    settings = load_ui_settings()
    return {field: settings.get(field) for field in PRESESSION_UI_FIELDS}


# Private: user-authored starting prompts must never enter the public /ui payload.
def _page_customization() -> PageCustomization:
    return PageCustomization.model_validate(load_ui_settings().get("page_customization") or {})


@router.get("/page-customization")
async def get_page_customization():
    return _page_customization().model_dump()


def _save_page_section(section: str, value: BaseModel) -> dict[str, Any]:
    def update(stored):
        current = PageCustomization.model_validate(stored.get("page_customization") or {})
        setattr(current, section, value)
        return {**stored, "page_customization": current.model_dump()}

    atomic_update(_settings_file(), update)
    return _page_customization().model_dump()


@router.put("/page-customization/chat")
async def update_chat_page_customization(update: ChatPageCustomization):
    return _save_page_section("chat", update)


@router.put("/page-customization/learning")
async def update_learning_page_customization(update: LearningPageCustomization):
    return _save_page_section("learning", update)


@router.get("/display", response_model=DisplaySettings)
async def get_display_settings() -> DisplaySettings:
    """Read learning typography through the authenticated, request-scoped router."""
    return DisplaySettings(**resolve_display_settings(load_ui_settings()))
