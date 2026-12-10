"""Route materialisation keeps product identity separate from display order."""

import json
import logging
from unittest.mock import AsyncMock

import pytest

from deeptutor.learning.models import TopicSource, TopicSourceKind
from deeptutor.learning.topic_generation import (
    TopicGenerationError,
    generate_topic_draft,
    materialize_modules,
)


def _module(module_id: str, *points: tuple[str, str]) -> dict:
    return {
        "id": module_id,
        "name": f"Region {module_id}",
        "knowledge_points": [
            {"id": point_id, "name": name, "type": "concept", "module_id": module_id}
            for point_id, name in points
        ],
    }


def _install_topic_agent(monkeypatch, payload: dict):
    """Fake the typed topic agent (LEAR-104): streams one structured result."""
    from contextlib import asynccontextmanager
    from types import SimpleNamespace

    from pydantic_ai.usage import RunUsage

    from deeptutor.learning.topic_generation import TopicDraftOutput

    class _Event:
        def __init__(self, output):
            self.result = SimpleNamespace(
                output=output, usage=lambda: RunUsage(input_tokens=1, output_tokens=1)
            )

    class _Agent:
        model = SimpleNamespace(model_name="dt-fast")

        def __init__(self):
            self.prompts = []

        @asynccontextmanager
        async def run_stream_events(self, prompt, **_kwargs):
            self.prompts.append(prompt)

            async def stream():
                yield _Event(TopicDraftOutput.model_validate(payload))

            yield stream()

    agent = _Agent()

    class _Factory:
        def build(self, _role, **_kwargs):
            return agent

        def budget(self, _role):
            return SimpleNamespace(timeout=30.0, usage_limits=None)

    monkeypatch.setattr("pydantic_ai.AgentRunResultEvent", _Event)
    monkeypatch.setattr(
        "deeptutor.capabilities.mastery.pydantic_runtime.factory.AgentFactory", _Factory
    )
    return agent


def test_edit_reorder_preserves_existing_module_and_objective_ids() -> None:
    raw = [
        _module("topic_m1", ("topic_m1_kp0", "Third objective")),
        _module(
            "topic_m0",
            ("topic_m0_kp1", "Second objective"),
            ("topic_m0_kp0", "First objective"),
        ),
    ]

    modules = materialize_modules(
        "topic",
        raw,
        strict=True,
        existing_module_ids={"topic_m0", "topic_m1"},
        existing_objective_ids={"topic_m0_kp0", "topic_m0_kp1", "topic_m1_kp0"},
    )

    assert [module.id for module in modules] == ["topic_m1", "topic_m0"]
    assert [point.id for point in modules[1].knowledge_points] == [
        "topic_m0_kp1",
        "topic_m0_kp0",
    ]
    assert [module.order for module in modules] == [0, 1]


@pytest.mark.parametrize(
    "module_id, counts, count, accepted",
    [
        ("topic_m0", {"topic_m0": 8}, 8, True),
        ("topic_m0", {"topic_m0": 8}, 9, False),
        ("draft-new", {"topic_m0": 8}, 8, False),
        ("draft-new", {"draft-new": 8}, 8, False),
        ("topic_m0", {"topic_m0": 3}, 8, False),
        ("topic_m0", None, 8, False),
    ],
)
def test_legacy_edit_budget_is_bound_to_the_existing_region(
    module_id: str, counts: dict[str, int] | None, count: int, accepted: bool
) -> None:
    points = [(f"kp{index}", f"Objective {index}") for index in range(count)]
    if not accepted:
        with pytest.raises(TopicGenerationError, match="at most .* waypoints"):
            materialize_modules(
                "topic",
                [_module(module_id, *points)],
                strict=True,
                existing_module_ids={"topic_m0"},
                existing_objective_ids={point_id for point_id, _ in points},
                existing_objective_counts=counts,
            )
        return

    modules = materialize_modules(
        "topic",
        [_module(module_id, *reversed(points))],
        strict=True,
        existing_module_ids={"topic_m0"},
        existing_objective_ids={point_id for point_id, _ in points},
        existing_objective_counts=counts,
    )
    assert [point.id for point in modules[0].knowledge_points] == [
        point_id for point_id, _ in reversed(points)
    ]


def test_duplicate_region_id_does_not_reuse_the_legacy_edit_budget() -> None:
    points = [(f"kp{index}", f"Objective {index}") for index in range(8)]
    raw = [_module("topic_m0", *points), _module("topic_m0", *points)]
    with pytest.raises(TopicGenerationError, match="region 2 may have at most 7 waypoints"):
        materialize_modules(
            "topic",
            raw,
            strict=True,
            existing_module_ids={"topic_m0"},
            existing_objective_ids={point_id for point_id, _ in points},
            existing_objective_counts={"topic_m0": 8},
        )


def test_new_draft_regions_keep_the_generation_limit() -> None:
    points = [(f"kp{index}", f"Objective {index}") for index in range(8)]
    modules = materialize_modules("topic", [_module("draft", *points)])
    assert len(modules[0].knowledge_points) == 7


def test_new_objective_never_reuses_an_existing_or_deleted_position_id() -> None:
    raw = [
        _module(
            "topic_m0",
            ("draft-new", "Brand new objective"),
            ("topic_m0_kp0", "Existing objective"),
        )
    ]

    modules = materialize_modules(
        "topic",
        raw,
        strict=True,
        existing_module_ids={"topic_m0"},
        existing_objective_ids={"topic_m0_kp0", "topic_m0_kp1"},
    )

    ids = [point.id for point in modules[0].knowledge_points]
    assert ids[1] == "topic_m0_kp0"
    assert ids[0] not in {"topic_m0_kp0", "topic_m0_kp1"}
    assert ids[0].startswith("topic_m0_kp_")


@pytest.mark.parametrize(
    "raw, message",
    [
        ([{"id": "m", "name": "", "knowledge_points": []}], "region 1 needs a name"),
        ([{"id": "m", "name": "Region", "knowledge_points": []}], "at least one waypoint"),
        (
            [
                {
                    "id": "m",
                    "name": "Region",
                    "knowledge_points": [{"id": "kp", "name": "", "type": "concept"}],
                }
            ],
            "waypoint 1 needs a name",
        ),
    ],
)
def test_strict_route_rejects_content_that_would_be_silently_dropped(
    raw: list[dict], message: str
) -> None:
    with pytest.raises(TopicGenerationError, match=message):
        materialize_modules("topic", raw, strict=True)


@pytest.mark.asyncio
async def test_selected_knowledge_base_is_retrieved_into_generation_prompt(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    rag_search = AsyncMock(
        return_value={
            "provider": "test-rag",
            "sources": [
                {
                    "title": "Mechanics notes",
                    "content": "Hamiltonian flow preserves symplectic structure.",
                }
            ],
        }
    )
    agent = _install_topic_agent(monkeypatch, json.loads(json.dumps(
            {
                "description": "Mechanics route",
                "modules": [
                    {
                        "name": "Foundations",
                        "knowledge_points": [{"name": "Hamiltonian flow", "type": "concept"}],
                    }
                ],
            }
        )))
    monkeypatch.setattr("deeptutor.tools.rag_tool.rag_search", rag_search)

    result = await generate_topic_draft(
        name="Classical mechanics",
        goal="Understand conserved geometric structure",
        sources=[
            TopicSource(
                id="kb-source",
                kind=TopicSourceKind.KNOWLEDGE_BASE,
                source_id="mechanics-kb",
                label="Mechanics KB",
            )
        ],
        language="en",
    )

    rag_search.assert_awaited_once()
    assert rag_search.await_args.args[:2] == (
        "Classical mechanics\nUnderstand conserved geometric structure",
        "mechanics-kb",
    )
    assert "Hamiltonian flow preserves" in agent.prompts[0]
    assert result["sources"][0]["available"] is True
    assert result["sources"][0]["metadata"]["grounded_for_route"] is True


@pytest.mark.asyncio
async def test_unavailable_knowledge_base_does_not_abort_other_sources(
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    monkeypatch.setattr(
        "deeptutor.tools.rag_tool.rag_search",
        AsyncMock(side_effect=RuntimeError("index offline")),
    )
    _install_topic_agent(monkeypatch, json.loads(json.dumps(
                {
                    "description": "Fallback route",
                    "modules": [
                        {
                            "name": "Goal region",
                            "knowledge_points": [{"name": "Core objective", "type": "concept"}],
                        }
                    ],
                }
            )))

    with caplog.at_level(logging.ERROR, logger="deeptutor.learning.topic_generation"):
        result = await generate_topic_draft(
            name="Fallback",
            goal="Keep generating from the goal",
            sources=[
                TopicSource(
                    id="goal",
                    kind=TopicSourceKind.GOAL,
                    label="Goal",
                    excerpt="Keep generating from the goal",
                ),
                TopicSource(
                    id="offline",
                    kind=TopicSourceKind.KNOWLEDGE_BASE,
                    source_id="offline-kb",
                    label="Offline KB",
                ),
            ],
            language="en",
        )

    assert result["modules"]
    assert result["sources"][0]["available"] is True
    assert result["sources"][1]["available"] is False
    assert result["sources"][1]["metadata"]["unavailable_during_generation"] is True
    assert "Knowledge-base grounding failed" in caplog.text


@pytest.mark.asyncio
async def test_malformed_model_modules_are_reported_in_forgiving_draft(
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    _install_topic_agent(monkeypatch, json.loads(json.dumps(
                {
                    "description": "Partially usable route",
                    "modules": [
                        {"name": "", "knowledge_points": []},
                        {"name": "No list", "knowledge_points": []},
                        {
                            "name": "Usable region",
                            "knowledge_points": [
                                {"name": "Valid objective", "type": "concept"},
                            ],
                        },
                    ],
                }
            )))

    with caplog.at_level(logging.WARNING, logger="deeptutor.learning.topic_generation"):
        result = await generate_topic_draft(
            name="Mixed model output",
            goal="Keep the valid portion",
            sources=[],
            language="en",
        )

    assert len(result["modules"]) == 1
    assert result["discarded_module_count"] == 2
    assert result["discarded_modules"] == [
        {"index": 1, "reason": "module name is missing"},
        {"index": 2, "reason": "module has no usable waypoints"},
    ]
    assert "Discarded 2 generated route module(s)" in caplog.text
