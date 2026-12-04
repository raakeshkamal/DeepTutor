"""Hosted reranking: one relevance number per candidate, fail open on refusal."""

from __future__ import annotations

from llama_index.core.schema import NodeWithScore, TextNode

from deeptutor.services.rag.pipelines.llamaindex import rerank


def _nodes(texts: list[str]) -> list[NodeWithScore]:
    return [NodeWithScore(node=TextNode(text=text, id_=text), score=0.0) for text in texts]


def _transport(payload: dict) -> dict:
    assert payload["top_n"] == len(payload["documents"])
    # Reverse the first-stage order: last document is the best match.
    count = len(payload["documents"])
    return {
        "results": [
            {"index": index, "relevance_score": (index + 1) / count}
            for index in range(count)
        ]
    }


def test_hosted_reranker_reorders_by_relevance_score():
    nodes = _nodes(["weak", "middle", "strong"])

    ranked = rerank.rerank_nodes(
        "the question",
        nodes,
        top_k=2,
        model_name="cohere/rerank-5-fast",
        transport=_transport,
    )

    assert [hit.node.text for hit in ranked] == ["strong", "middle"]
    assert ranked[0].score > ranked[1].score


def test_hosted_reranker_keeps_the_first_stage_order_on_a_partial_response():
    nodes = _nodes(["weak", "middle", "strong"])

    def partial(payload: dict) -> dict:
        return {"results": [{"index": 2, "relevance_score": 0.9}]}

    ranked = rerank.rerank_nodes(
        "the question",
        nodes,
        top_k=3,
        model_name="cohere/rerank-5-fast",
        transport=partial,
    )

    # An unscored candidate must never be dropped or reordered silently.
    assert [hit.node.text for hit in ranked] == ["weak", "middle", "strong"]


def test_hosted_reranker_keeps_the_first_stage_order_when_the_request_fails():
    nodes = _nodes(["weak", "middle", "strong"])

    def boom(_payload: dict) -> dict:
        raise OSError("connection reset")

    ranked = rerank.rerank_nodes(
        "the question",
        nodes,
        top_k=2,
        model_name="cohere/rerank-5-fast",
        transport=boom,
    )

    assert [hit.node.text for hit in ranked] == ["weak", "middle"]


def test_a_bare_model_name_is_not_treated_as_the_hosted_endpoint():
    assert rerank.is_hosted_model("cohere/rerank-5-fast") is True
    assert rerank.is_hosted_model("BAAI/bge-reranker-v2-m3") is False
    assert rerank.is_hosted_model("") is False
