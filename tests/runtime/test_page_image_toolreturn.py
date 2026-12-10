"""Retrieved page images reach the model as BinaryContent (LEAR-111).

The dispatcher carries source pixels as base64 image_url parts on the
private model message. The tutor toolset used to return only the text
result string, dropping the pixels. Missing images must be stated plainly.
"""

from __future__ import annotations

import base64
from pathlib import Path
from types import SimpleNamespace

import pytest
from pydantic_ai.messages import BinaryContent
from pydantic_ai.tools import ToolReturn

from deeptutor.capabilities.mastery.pydantic_runtime import tutor_tools as tutor_tools_module
from deeptutor.capabilities.mastery.pydantic_runtime.tutor_tools import (
    MasteryTools,
    _binary_parts,
)
from deeptutor.tools.builtin import _rag_visual_model_message

PNG_BYTES = b"\x89PNG\r\n\x1a\nfake-pixels"


def _data_uri(data: bytes, media: str = "image/png") -> str:
    return f"data:{media};base64,{base64.b64encode(data).decode('ascii')}"


def test_binary_parts_convert_data_uri_images_only():
    outcome = SimpleNamespace(
        model_messages=[
            {
                "role": "user",
                "content": [
                    {"type": "text", "text": "caption"},
                    {"type": "image_url", "image_url": {"url": _data_uri(PNG_BYTES)}},
                    {"type": "image_url", "image_url": {"url": "https://example.com/x.png"}},
                    {"type": "image_url", "image_url": {"url": "data:image/png;base64,!!bad!!"}},
                ],
            }
        ]
    )

    parts = _binary_parts(outcome)

    assert len(parts) == 1
    assert parts[0].data == PNG_BYTES
    assert parts[0].media_type == "image/png"


@pytest.mark.asyncio
async def test_call_tool_returns_images_inside_tool_return(monkeypatch):
    executor = MasteryTools.__new__(MasteryTools)
    executor.finished = False
    executor.assessment_attempted = False
    executor.calls = 0
    executor.tool_names = set()
    executor.sources = []
    executor.cancellation_token = None
    executor.registry = object()
    executor.stream = object()
    executor.context = SimpleNamespace(
        metadata={}, knowledge_bases=["kb"], session_id="s1", user_message="hi"
    )
    executor.mastery = SimpleNamespace(
        augment_kwargs=lambda _n, a, _c: a,
        final_text_override=lambda _c, _t: None,
    )
    ctx = SimpleNamespace(tool_call_id="call-1", usage=None, run_id="run-1")
    tool = SimpleNamespace(
        tool_def=SimpleNamespace(parameters_json_schema={"type": "object", "properties": {}})
    )

    async def dispatch(**_kwargs):
        return SimpleNamespace(
            sources=[],
            tool_messages=[{"content": "passage text"}],
            tool_metadata_by_id={},
            model_messages=[
                {
                    "role": "user",
                    "content": [
                        {"type": "image_url", "image_url": {"url": _data_uri(PNG_BYTES)}},
                    ],
                }
            ],
            pause=False,
            terminate=False,
        )

    monkeypatch.setattr(tutor_tools_module, "dispatch_tool_calls", dispatch)

    result = await executor.call_tool("rag", {"query": "q", "kb_name": "kb"}, ctx, tool)

    assert isinstance(result, ToolReturn)
    parts = result.return_value
    assert parts[0] == "passage text"
    assert isinstance(parts[1], BinaryContent)
    assert parts[1].data == PNG_BYTES


def test_missing_images_are_stated_plainly(monkeypatch):
    class FakeStore:
        kb_dir = Path("/tmp/kb")

        def __init__(self, _kb_dir):
            pass

        def read(self, asset_id):
            if asset_id == "good":
                return {"mime_type": "image/png"}, PNG_BYTES
            return None

    monkeypatch.setattr(
        "deeptutor.multi_user.knowledge_access.resolve_for_rag",
        lambda _name: SimpleNamespace(base_dir="/tmp", name="kb"),
    )
    monkeypatch.setattr(
        "deeptutor.services.rag.kb_paths.resolve_kb_dir", lambda *_a: Path("/tmp/kb")
    )
    monkeypatch.setattr(
        "deeptutor.services.rag.source_visuals.source_state", lambda *_a: "ok"
    )
    monkeypatch.setattr("deeptutor.services.rag.visual_assets.VisualAssetStore", FakeStore)

    message = _rag_visual_model_message(
        "kb", [{"visual_asset_id": "good"}, {"visual_asset_id": "gone"}]
    )

    assert message is not None
    texts = [part["text"] for part in message["content"] if part.get("type") == "text"]
    images = [part for part in message["content"] if part.get("type") == "image_url"]
    assert len(images) == 1
    assert any("unavailable" in text for text in texts)
