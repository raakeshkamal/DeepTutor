# Local LiteLLM gateway

This wrapper keeps DeepTutor's existing conversation engine and tools.
It does not run an OpenCode agent or replace mastery behavior.

## Routing

- `deeptutor-chat` calls OpenRouter's `meta/muse-ember`. This is the paid primary.
- Every chat turn bills OpenRouter at the rate on that account.
- One free fallback calls Go's `hy4` through its OpenAI-compatible endpoint.
- `hy4` is Tencent's Hy4, served on the Go subscription.
- Each fallback call draws on the Go allowance. The plan bills no per-request charge.
- Rate limits, timeouts, dropped connections, and server errors all authorize the free fallback.
- A request the primary rejects as malformed, unauthenticated, forbidden, or absent does not fall back. The same request would fail again.
- A Go failure ends the chain. There is no third model.
- `deeptutor-openrouter` still supports explicit OpenRouter calls.
- Background task jobs, including the mastery memory refresh, use `deeptutor-go`.
- They never reach the paid primary, and they have no fallback of their own.
- `deeptutor-embeddings` is available and tested, but the active embedding profile remains direct.

Keep OpenCode Console's **Extra Usage** disabled if an exhausted Go allowance must fail the request instead of spending Console credit.
Otherwise OpenCode can spend its own Console credit before returning an allowance error.
Go usage shares the same allowance as other clients using that subscription.
OpenCode documents coding-agent traffic requirements. A proxy does not change those requirements.

## Preserve the known model settings

DeepSeek V4.1 Flash used a 1,000,000-token context and up to 384,000 output tokens.
Hy4 publishes a 1,048,576-token context and up to 65,536 output tokens.
DeepTutor's per-agent output limits all stay below 10,000 tokens, so the smaller cap fits.
The active chat profile records 1,048,576 as its context and keeps `max` reasoning effort.

Hy4 publishes the reasoning-effort levels `none` and `high`.
Go accepts `max` as well and answers normally, so the existing setting stays unchanged.
It returns its reasoning text, so DeepTutor shows the thinking stream again.
It reads text, PNG, JPEG, WebP, and GIF, so the vision flag stays on.
The existing per-agent output limits remain unchanged.
The `hy4-preview` id is a separate, text-only model. Do not swap the two.

Muse Ember retains its 1,048,576-token context and `max` reasoning setting.
The pinned LiteLLM OpenRouter adapter rejects this model's reasoning parameter.
We therefore use its OpenAI-compatible endpoint explicitly and allow `reasoning_effort` through unchanged.
Do not globally drop unsupported parameters or silently turn reasoning off.
OpenRouter attribution headers are configured on the upstream route.

Cohere remains `cohere/embed-5-fast`, with 2,048 dimensions, through the original OpenRouter connection.
The direct and proxied vectors matched exactly during setup.
However, DeepTutor includes the endpoint URL in its index signature.
Keeping the active embedding profile unchanged preserves every existing index identity.
Do not switch it to the proxy alias without a separate, verified metadata migration.

The former main models were `xiaomi/mimo-v2.6-pro`, then `openai/gpt-6.1-terra`, followed by Muse Ember, then Go's `glm-5.3`, then Go's `deepseek-v4.1-flash`, then Go's `hungerg-free`.
After that the router ran Go's `hungerg-free` and `hy4` as primary, with Muse Ember as the paid fallback.
The order is now reversed: Muse Ember is primary and Go's `hy4` is the free fallback.
A spare `z-ai/glm-5.3-flash` was removed before the fork migration.
Terra used a 1,050,000-token context. A saved snapshot records `xhigh` effort.
These are historical settings, not additional fallback routes.

## Existing fork patches

The following commits follow the v1.7.4 base on `mastery-experiments`:

1. `6d4751ae8afc` separates mastery memory generation from the reply budget.
2. `30664f7dd86d` refreshes mastery memory in the background.
3. `86a86476fd8e` avoids rewriting already-visible chat text after an empty round.
4. `e8beb855e65a` grades recent learner replies together.
5. `c907342ed3e8` validates code choices and prevents questions revealing their answers.

The last patch also preserves fenced code in question cards and answer choices.
The gateway leaves these patches and stored learner progress intact.

## Credentials and state

The source checkout supplies code. `DEEPTUTOR_HOME`, normally `~/deeptutor`, supplies private runtime state.
No upstream credentials belong in this directory or its YAML file.

The server reads OpenRouter credentials from `conn-openrouter` in the active runtime catalog.
It reads the Go key from `OPENCODE_GO_API_KEY`, or Pi's `oc-go` credential when that variable is absent.
It reads the local client key from `~/deeptutor/litellm/proxy.key`.
Files created by the wrapper use owner-only permissions.

The proxy listens only on `127.0.0.1:4000` and requires its local key.
The application resolves a hashed conversation identifier at request time.
Different conversations, owners, and workspaces get different identifiers.
Only that identifier is forwarded to Go. The local proxy key is not forwarded.

`proxy.log` records service status. `usage.jsonl` records usage without prompts, responses, or credentials.
Response headers identify the selected upstream with `x-deeptutor-route`.
Read upstream-reported cost and Go allowance separately; they represent different things.
This LiteLLM version strips Go-specific allowance fields from assembled streams.
Those log fields remain null when unavailable. Use OpenCode Console for authoritative allowance tracking.
There is no persistent response cache. Provider-side prompt caching remains available.

## Lifecycle

The wrapper uses the existing uv-managed LiteLLM tool environment, pinned to 1.101.0.
Its small router subclass restricts fallback to allowance errors.
This seam depends on that version. Re-run policy tests before upgrading LiteLLM.

Run the manager with the checkout environment:

```sh
uv run --frozen python scripts/litellm/manage.py start
uv run --frozen python scripts/litellm/manage.py status
uv run --frozen python scripts/litellm/manage.py stop
```

After live proxy checks succeed, configure the catalog explicitly:

```sh
DEEPTUTOR_HOME="$HOME/deeptutor" uv run --frozen python scripts/litellm/configure.py --apply
```

This creates a private rollback snapshot before changing the catalog.
It preserves existing chat selection IDs and the exact active embedding profile.
The provided `start.sh` template manages both the proxy and DeepTutor.
After taking the configuration snapshot, install it into the runtime home:

```sh
install -m 700 scripts/litellm/start.sh "$HOME/deeptutor/start.sh"
"$HOME/deeptutor/start.sh" restart
```

Restart DeepTutor after changing its settings, and verify the new process and live model resolution.

## Tests

The proxy policy tests use local upstream stubs. They never call paid providers.

```sh
uv run --no-project --python "$HOME/.local/share/uv/tools/litellm/bin/python" python -m unittest discover -s scripts/litellm/tests -v
```

After a restart, ask DeepTutor for one live turn through its own API.
It proves the session header, the alias resolution, and the paid billing path together.

```sh
curl -sS --max-time 120 -X POST http://127.0.0.1:8001/api/system/test/llm -H 'Content-Type: application/json' -d '{}'
tail -1 "$HOME/deeptutor/litellm/usage.jsonl"
```

The usage line must show `meta/muse-ember` and a non-zero `cost`.
A fallback turn records `openai/hy4` with `"billing_source": "go"`.
Every probe now spends OpenRouter credit, so keep the probe count low.

Live checks must verify streaming, tool calls, OpenRouter reasoning, free-fallback billing, and existing knowledge retrieval.
Never exhaust real allowance merely to test fallback. Use the local stub tests instead.

## Rollback

Stop DeepTutor before restoring the saved catalog and startup script from the same private snapshot.
Restart the restored direct setup, then stop the proxy with `manage.py stop`.
Do not delete runtime data, indexes, credentials, or the preserved OpenRouter connection.
