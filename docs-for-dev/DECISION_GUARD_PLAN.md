# Replace the quiz source guard with a decision model

Status: removed. The guard described here (a decision-model check that the
source pages state the fact the quiz answer key claims) was deleted along with
`deeptutor/learning/source_support.py`, the `decision` block in
`deeptutor/inference.yaml`, and the page-image chain that fed it. Grading is now
fully assessor-owned: every saved answer goes to the assessor agent, which
decides the correct answer itself and grades the learner against it. Source
material is context, never a gate. The plan below is kept as history.

Earlier status: superseded. The five-level `score` rubric plus the `min_confidence`
gate shipped and then refused answers whose score had already passed: a five
level rubric spreads probability, so the top level rarely clears 0.5. It was
replaced by one `noul` question with a single `accept_probability`.

Original status: plan only. No code changed.

## The problem

`mastery_quiz` refuses to post a card unless a second model call says the exact
question and answer key are supported by the source pages. Today that guard is
two steps:

1. `_request` (`deeptutor/learning/semantic_assessment.py:120`) sends the
   question, the answer key, and up to six rendered PDF page images to the chat
   model and asks for JSON: `supported`, `citations`, `provenance`.
2. `_support_contract` (`semantic_assessment.py:429`) then requires each
   citation quote to appear **verbatim** in the page text. The only forgiveness
   is layout folding in `_comparable` (`semantic_assessment.py:29`).

That is a copying task handed to a chat model, then re-checked by a string
search. It is slow, it is nondeterministic, and it fails on any question the
tutor phrases in its own words. In turn `turn_1796220734204_e000e046b0` the
question was "answer in your own words" and the guard answered "does not
support", so the tutor spent the rest of the turn trying again.

## What replaces it

One decision-model request. No chat completion, no JSON parsing, no string
matching, no second-guess loop.

- Model: `google/gemini-decision-1` on OpenRouter.
- Endpoint: `POST https://openrouter.ai/api/alpha/decisions`.
- Price: $0.10 per million input tokens, $0 output tokens.
- Latency: about 0.4-0.6 s p50 at the provider.
- Reads text, images, audio, video, and documents. 262K context.
- Returns a probability per question instead of text.

### Verified facts

- `google/gemini-decision-1` exists on OpenRouter, released 2026-11-11, one
  provider (Google AI Studio), $0.10/M in, $0/M out.
- The model has no chat endpoint. It answers only through `/api/alpha/decisions`.
- Question types are `noul` (yes/no probability), `choice`, `score` (ordered
  rubric), `box` (image localisation), and `refusal`.
- A `score` answer returns `score` on `0..N-1`, `probabilities` per level, an
  optional `legend`, and a `confidence`.
- Images go in the top-level `state` array as
  `{"type": "image_url", "image_url": {"url": "data:image/png;base64,..."}}`.
  Gemini Decision 1 accepts any `image/*` data URL.
- Image parts must sit directly in the top-level `state` array. A nested image
  part returns 400 on this model.
- The provider refuses an individual question with `type: "refusal"` instead of
  failing the whole request.
- LiteLLM serves decision models on `POST /v1/decisions` and
  `POST /v1/systemone`. Gemini Decision 1 needs LiteLLM `v1.111.0-rc.1`, or
  `v1.108.16` on the 1.108.x line.
- The app environment already has LiteLLM `1.112.0`, with `litellm.asystemone`
  and `litellm.adecisions` present, plus
  `litellm/llms/openrouter/decisions/transformation.py`.
- The local proxy tool has LiteLLM `1.101.0` and has **no** decision routes and
  no `/openrouter` pass-through. `scripts/litellm/serve.py` pins that version.

## The question we ask

One `score` question replaces the whole guard:

```
key:            key_supported
type:           score
instructions:   "The state holds a quiz question, its answer key, and the
                 source pages it was drawn from. Decide how well the source
                 pages support this exact question together with this exact
                 answer key. Judge meaning, not wording. A question that asks
                 the learner to answer in their own words is supported when the
                 source states the underlying fact the key encodes. Do not
                 reward a claim that appears only in the question text."
criteria:
  0: "Contradicted, or about a different topic than the pages."
  1: "The pages touch on the topic but state neither the asked fact nor the key."
  2: "The pages state the asked fact, but not at the depth or wording the key needs."
  3: "The pages state the asked fact and the key is a fair restatement of them."
  4: "The pages state the asked fact and the key matches them closely."
```

Pass rule: accept when the expected score is `>= 2.0`, which is the "fact is
present, key is a fair restatement" level. That threshold is a single named
constant so it can be tuned without touching the prompt.

If a stricter bar is wanted later, raise it to `2.5`. Nothing else changes.

A second `choice` question records the citation mode so the existing provenance
field keeps working:

```
key:            provenance
type:           choice
instructions:   "How does the answer key relate to the source pages?"
criteria:
  original: "The key is close to the source wording."
  adapted:  "The key is a fair restatement, not the source wording."
```

## Request shape

```json
{
  "model": "google/gemini-decision-1",
  "state": [
    "QUIZ QUESTION\n<question stem>",
    "ANSWER KEY (private)\n<expected_answer>",
    "ACCEPTED EQUIVALENT TERMS\n<accepted_answers>",
    "SOURCE PAGE 1 of 3 - <document_key> page <n>",
    {"type": "image_url", "image_url": {"url": "data:image/png;base64,..."}},
    "SOURCE PAGE 1 TEXT\n<page text>"
  ],
  "questions": {
    "key_supported": {"type": "score", "instructions": "...", "criteria": ["...", "..."]},
    "provenance": {"type": "choice", "instructions": "...", "criteria": {"original": "...", "adapted": "..."}}
  }
}
```

Text items in `state` are plain strings. Each page contributes its label, its
rendered image, and its text, in that order, so the model can tell pages apart.

## Transport, three options

The decision model must be reachable. All three are real; one must be chosen.

### Option A - app calls LiteLLM 1.112 in-process

`deeptutor` already depends on LiteLLM `1.112.0`, which has
`litellm.asystemone`. Call it with `api_base` pointed at the local proxy if the
proxy is upgraded, or straight at OpenRouter.

- Pros: no proxy upgrade, SDK present today, typed answers.
- Cons: the app holds `OPENROUTER_API_KEY`; spend bypasses the proxy's budget
  and usage log unless it goes through the proxy.

### Option B - upgrade the proxy, call `/v1/systemone`

Raise `PINNED_LITELLM` to `1.108.16` (LTS) or `1.111.0-rc.1`, add

```yaml
- model_name: deeptutor-decision
  litellm_params:
    model: gemini/gemini-decision-1
    api_key: os.environ/GEMINI_API_KEY
```

or the `openrouter/google/gemini-decision-1` form, then post System One bodies
to the proxy.

- Pros: one gateway, one key store, spend logging, fallbacks, existing proxy
  policy tests already exercise it.
- Cons: a version bump touches `serve.py`, the pin guard, the proxy policy
  tests, and the router seam that `QuotaOnlyRouter` overrides. Needs a full
  re-run of `scripts/litellm/tests`.

### Option C - keep 1.101.0, add a tiny pass-through

1.101.0 has generic pass-through plumbing but no `/openrouter` Decisions route.

- Cons: most custom code, least tested. Not recommended.

**Recommendation: Option A first, Option B as the durable home.** Option A
proves the guard in a day without touching the gateway. If the answers are
good, move it behind the proxy.

## Code changes, Option A

1. New `deeptutor/learning/source_support.py`
   - `async def judge_source_support(*, question, pages, config) -> SupportVerdict`
   - builds the `state` array and the two questions
   - calls `litellm.asystemone(model="openrouter/google/gemini-decision-1", ...)`
   - returns `SupportVerdict(accepted: bool, score: float, confidence: float,
     provenance: str, reason: str)`
   - refuses closed: a `refusal` answer, a missing answer, an unexpected type,
     a transport error, or `confidence < 0.5` all become `accepted=False`
2. `bind_questions` (`semantic_assessment.py:333`)
   - keeps `validate_evidence` (scope and page identity are still required)
   - replaces the `_request` + `_support_contract` loop with one call to
     `judge_source_support`
   - keeps writing `assessment_contract` with `citations` derived from the
     packet's own source refs, not from model-authored quotes, so
     `service._question_source_pages` and `validate_question` keep working
3. Delete `_support_contract` and `SourceQuoteMismatch` once no caller remains.
   Keep `_comparable` only if another caller still uses it.
4. Config: one new setting block in `data/user/settings/` holding
   `decision_model`, `accept_threshold` (default `2.0`), `min_confidence`
   (default `0.5`), and `timeout_seconds` (default `20`).

## What the engine keeps

- `validate_evidence` still fails closed on a stale scope, a changed page, or a
  packet that is not ready. The decision model never sees that check.
- The engine still owns the saved answer key. The decision model only returns a
  probability.
- Partial packets still do not authorize arbitrary assessment; that rule lives
  in `validate_evidence` and does not move.

## Cost and speed

- Six pages at roughly 1,100 tokens per page image plus text is about 8k input
  tokens. At $0.10/M that is under $0.001 per quiz.
- Today's guard call measured 12,672 prompt tokens, 4,437 output tokens, 73.5 s,
  and $0.0034857 through the paid fallback.
- Expected: one request, no output tokens, sub-second latency, about a third of
  the cost.

## Tests

New `tests/runtime/test_source_support.py`, all against a fake transport:

1. A paraphrased question whose key restates the page scores 3.0 and is accepted.
2. A question about a fact absent from the pages scores 1.0 and is refused.
3. A contradiction scores 0.0 and is refused.
4. `type: refusal` for `key_supported` is refused, not accepted.
5. A transport error is refused.
6. Confidence below the floor is refused even when the score passes.
7. The request body carries one `image_url` part per page, in `state` order, and
   no image part nested inside a question.
8. `assessment_contract` still carries citations and provenance so
   `validate_question` and `_question_source_pages` keep passing.
9. Threshold boundaries: 1.99 refused, 2.0 accepted.

Existing suites that must stay green: `tests/runtime`,
`deeptutor/learning/tests`, `tests/modules`, `scripts/check_references.py`,
`scripts/reachability.py --check`, and the proxy tests if the gateway changes.

## Rollout

1. Spike: one real request with one page image and two questions, run from the
   app environment. Confirm the answer shape, the image being read, and the
   cost. Nothing wired into a turn.
2. Land `source_support.py` plus tests behind a setting that defaults to off.
3. Turn it on for one path. Compare accept and refuse counts against the old
   guard on the same packet.
4. Remove the old guard once one week of turns shows no wrong accept.

## Risks

- Calibration is per model and per prompt. The 66.0 Decision Index for this
  model is mid-table. Verify on our own packets before trusting the threshold.
- No prompt caching on this model, so a repeated identical packet is billed in
  full each time. Batch every facet of one quiz into one request.
- A refusal returns no score. Treat it as "not supported", never as negative.
- Option B's LiteLLM bump reopens the router seam that `QuotaOnlyRouter`
  overrides; the proxy policy tests must be re-run and may need updating.
- Images are capped at 16 per request and 20 MiB decoded on this provider. The
  current packet limit of six pages fits.

## Open questions

1. Which transport: A, B, or A now and B later?
2. Is `>= 2.0` the right accept bar, or should it start stricter at `2.5`?
3. Should a refusal fall back to the old verbatim guard, or just refuse the quiz?
4. Do we keep the two-question shape, or drop `provenance` and derive it from
   the score alone?
