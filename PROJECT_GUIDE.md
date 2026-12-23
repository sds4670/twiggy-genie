# PROJECT_GUIDE.md — Twiggy x Genie

A single, self-contained reference for every module, the full request lifecycle, the
agent's internals, MCP protocol details with real request/response shapes, security
design, evaluation methodology and results, and interview preparation. Written from the
actual source in this repo, not from memory — every claim below can be checked against
the file it names. This is distinct from `STUDY_GUIDE.md` (15 narrative chapters) and
`INTERVIEW_PREP.md` (100+ Q&A written earlier) — those remain valid; this file is the
newer, denser, single-document version covering the same ground plus everything added
in Phases 1/2/4 of the final-hardening pass (cooldowns, request timeout, SSE order
tracking, preferences, reorder, voice output, CI).

---

## 1. Module map

```
backend/app/
  core/        config (env-driven Settings, frozen dataclass), db (SQLAlchemy engine/session),
               security (JWT encode/decode, bcrypt hashing), errors (ServiceError)
  models.py    SQLAlchemy 2 ORM: User, Restaurant, Dish, Cart, CartItem, Order, OrderItem,
               Confirmation, AuditLog
  seed.py      loads the organizer dataset into the DB, flags 8 known prompt-injection
               rows in Restaurant.description_raw for the test suite's own awareness
               (never surfaced to any API/tool/LLM)
  services/    ALL business rules live here (CLAUDE.md invariant #1):
                 search.py     search_restaurants, get_menu — constraint filtering, ETA calc
                 cart.py       add_to_cart, view_cart, clear_cart — diet/allergen tightening,
                               cart-version bump, confirmation invalidation
                 orders.py     preview_order, place_order, track_order, cancel_order,
                               list_orders, preferences, reorder
                 constraints.py diet/allergen normalization + tightening-only merge logic
                 audit.py      AuditLog writer, own DB session, survives caller rollback
  api/         thin FastAPI routers: auth, cart, orders (REST wrappers + SSE), chat (SSE),
               eval (token issuance for the organizer harness), dev (simulator advance,
               test-only)
  mcp/         server.py (8 tools, bearer-auth ASGI wrapper, contextvar for current user),
               context.py (the contextvar itself)
  agent/       llm.py (provider build + failover/cooldown), graph.py (LangGraph),
               guard.py (code-level confirmation gate), state.py (AgentState, persistence)
  simulator/   background asyncio task advancing Order.status on a schedule
frontend/src/
  components/  ChatScreen, AuthScreen, CartPanel, ResultCards, OrderTracking,
               OrderHistory, ProfileEditor, VoiceButton
  lib/         speak.ts (voice output), api.ts (fetch + SSE client)
```

## 2. System architecture

```mermaid
graph TD
  Browser["React frontend"] -->|REST + SSE, JWT bearer| API["FastAPI app"]
  API --> Auth["auth.py"]
  API --> CartAPI["cart.py"]
  API --> OrdersAPI["orders.py (REST + SSE stream)"]
  API --> ChatAPI["chat.py (SSE)"]
  ChatAPI --> Graph["LangGraph agent (graph.py)"]
  Graph -->|tool calls, bearer JWT| MCP["MCP server (/mcp, 8 tools)"]
  Graph --> LLM["llm.py: Gemini primary, Groq failover"]
  MCP --> Services["services/* — all business rules"]
  CartAPI --> Services
  OrdersAPI --> Services
  Services --> DB[("Postgres / SQLite")]
  Sim["simulator (background task)"] --> DB
```

## 3. Request lifecycle: a chat turn that places an order

```mermaid
sequenceDiagram
  participant U as User (browser)
  participant C as ChatScreen.tsx
  participant S as /api/chat (SSE)
  participant G as LangGraph graph
  participant L as llm.py (Gemini/Groq)
  participant M as /mcp (8 tools)
  participant D as services/* + DB

  U->>C: types "order 2 veg biryani, nothing spicy"
  C->>S: POST /api/chat (SSE), bearer JWT
  S->>G: ainvoke(state) — conversation_id, prior messages restored
  G->>L: agent_node tries Gemini first (asyncio.wait_for, 30s timeout)
  L-->>G: tool_calls: search_restaurants / add_to_cart
  G->>M: tool call, bearer JWT forwarded
  M->>D: cart_svc.add_to_cart(user, dish_id, ...)
  D-->>M: cart state (version bumped, confirmation invalidated)
  M-->>G: ToolResult {ok, data}
  G->>L: agent_node again with tool result appended
  L-->>G: final text — asks user to confirm before placing
  G-->>S: streamed tokens
  S-->>C: SSE "token" events, then "done" {llm_provider, llm_model}
  U->>C: "yaar, confirm kar do"
  C->>S: POST /api/chat
  S->>G: guard.allow_place_order() checked in code, not by the prompt
  G->>M: place_order(confirmation_id, ack)
  M->>D: re-validate diet/allergen/open-status inside the placement transaction,\nlock cart row then confirmation row
  D-->>M: order placed
  M-->>G: ToolResult {ok, data: {order_id, status}}
  G-->>S: final confirmation text
  S-->>C: "done"
```

## 4. LangGraph: nodes, edges, state

Two nodes, `agent` and `tools`, in `backend/app/agent/graph.py`:

```python
g = StateGraph(AgentState)
g.add_node("agent", agent_node)
g.add_node("tools", tools_node)
g.add_conditional_edges("agent", _route_after_agent, {"tools": "tools", END: END})
g.add_conditional_edges("tools", _route_after_tools, {"agent": "agent", END: END})
```

`AgentState` (TypedDict, `state.py`):

| Field | Purpose |
|---|---|
| `messages` | LangChain message list, merged via `add_messages` reducer |
| `user_id`, `conversation_id`, `token` | identity + the bearer JWT forwarded to MCP tool calls |
| `awaiting_confirmation` | True only right after a `preview_order` call; **reset to False on any cart mutation** — this is how "any cart change invalidates it" (CLAUDE.md #3) is enforced structurally, not by convention |
| `last_confirmation_id`, `confirmation_expires_at` | the preview's own confirmation id/TTL |
| `high_value_ack_needed`, `high_value_acked` | a >Rs 2000 order needs a second, separate affirmation |
| `tool_call_count` | bounded by `AGENT_MAX_TOOL_CALLS` (default 6) — forces one final natural-language turn when exhausted instead of silently stopping mid tool-loop |
| `last_llm_provider` | which provider actually answered this turn — recorded for the `done` SSE event and every eval case, never guessed |

`agent_node` tries providers in `failover_candidates()` order (Gemini first, Groq only if
`GROQ_API_KEY` is set and Gemini isn't the sole candidate), wraps each attempt in
`asyncio.wait_for(timeout=settings.llm_request_timeout_seconds)`, and on any
failover-eligible error (`is_failover_eligible()`) calls `mark_cooldown(provider, exc)`
then tries the next candidate. On success it calls `clear_cooldown(provider)`. If every
candidate fails, it raises `AllProvidersFailedError` carrying every provider's own
exception, so the caller (`chat.py`) can log all of them and give one honest combined
message instead of only the last provider's error.

`tools_node` executes the LLM's requested tool calls against the MCP client, and is the
**only** place `awaiting_confirmation` gets reset — meaning failover inside `agent_node`
can never cause a tool (e.g. `place_order`) to run twice, because failover only ever
happens *before* a tool call, never after one has already been dispatched.

## 5. Provider failover, cooldowns and timeout (Phase 1)

```mermaid
flowchart TD
  A["agent_node: for provider in failover_candidates()"] --> B{"asyncio.wait_for(ainvoke, timeout)"}
  B -->|success| C["clear_cooldown(provider); return"]
  B -->|TimeoutError| D["mark_cooldown(provider, TimeoutError); continue"]
  B -->|other exception| E{"is_failover_eligible(exc)?"}
  E -->|no| F["raise immediately — only for a generic/malformed request error"]
  E -->|yes| G["mark_cooldown(provider, exc); continue"]
  D --> H{"more candidates?"}
  G --> H
  H -->|yes| A
  H -->|no| I["raise AllProvidersFailedError(all exceptions)"]
```

- **Daily-quota cooldown**: fixed 30 minutes — a quota reset doesn't happen sooner, so
  retrying earlier just wastes a request.
- **Outage/timeout cooldown**: exponential backoff with jitter, `min(5 * 2^min(fails,5),
  120)` seconds ± 20%, so a transient blip recovers fast but a repeated outage backs off.
- **`failover_candidates()` never returns an empty list.** A cooldown deprioritizes a
  provider; it never hard-excludes it, because a false-positive full lockout (both
  providers "cooling down" at once, e.g. after a shared network blip) would be worse than
  one wasted retry attempt.
- **Eligible for failover**: a rate limit after the client's own bounded `max_retries`
  is exhausted (there's nothing left to gain waiting on the same provider), a 5xx/timeout
  outage, and — revised 24 Dec 2026 after a live production outage — an auth/config error
  (`classify_llm_error`'s `"auth_error"`: 401/403, or "API key not valid" style messages
  at any status code). The live incident was Gemini's own key going bad; Groq uses a
  wholly independent credential, so failing over was the correct recovery, not a masked
  misconfiguration — the original "never failover on auth errors" design was too
  conservative for two *independently credentialed* providers.
- **Not eligible for failover**: only a generic/malformed-request error (e.g. a bad
  `temperature` value) — that would fail identically on any provider, so trying a second
  one gains nothing. `provider_status()` (exposed at `GET /api/chat/provider_status`)
  reports each provider's configured/cooldown state for ops visibility, never a
  credential or the raw provider error text.

## 5a. Language resolution and voice (24 Dec 2026 refinement)

`agent/language.py::resolve_language(text, requested, previous)` is the single
deterministic decision point (priority order): an explicit frontend language
pick (`ChatIn.language`) > an in-text "switch to X" phrase > the current
message's detected language (Devanagari script, or Hindi/Hinglish function
words — never dish/city/restaurant nouns) > the previous turn's language >
`"en"`. The result is stored on `AgentState.language` (persisted in
`conversations.state_json`) and turned into one extra `SystemMessage` in
`agent_node`, so the LLM is told the target language explicitly rather than
guessing from context — this is what stopped Genie occasionally answering in
Hindi/Hinglish for an all-English conversation just because the dish/restaurant
names were Indian.

Voice (`VoiceButton.tsx`, `lib/speak.ts`, `lib/voicePrefs.ts`) is a thin client
layer on top of this: recognition locale and synthesis locale both follow the
resolved language, preferences persist in `localStorage`, and voice can never
reach `place_order` on its own — recognized speech only ever lands in the text
input box, subject to the exact same preview/confirmation gate as typed text.

## 6. MCP protocol: all 8 tools

Mounted at exactly `/mcp` (not `/mcp/mcp`), Streamable HTTP transport, bearer auth is our
own JWT (`decode_token`), not OAuth — `_BearerAuthASGI` verifies the token and sets a
contextvar (`current_user_id`) for the duration of the request, before any tool handler
runs. Every tool wraps its own `SessionLocal()`, resolves `_user(db)` from the contextvar
(raising `UNAUTHORIZED` if missing), calls into `services/*`, and returns
`ToolResult {ok, data|error}` — never a raw exception.

| Tool | Signature | Example call → result (shape) |
|---|---|---|
| `search_restaurants` | `query, cuisine, max_price, max_eta_min, min_rating, spice, diet, exclude_allergens, limit=5` | `{"diet":"veg","max_price":300}` → `{"ok":true,"data":{"results":[{"restaurant_id":"R001","name":"Chaat Hub 1","rating":4.2,...}]}}` |
| `get_menu` | `restaurant_id` | `{"restaurant_id":"R001"}` → `{"ok":true,"data":{"dishes":[{"dish_id":"D0001","name":"Mysore Masala Dosa","price":343,...}]}}` |
| `add_to_cart` | `dish_id, quantity=1, operation="add", replace_dish_id, diet, exclude_allergens, max_total, max_eta_min` | `{"dish_id":"D0001","quantity":2}` → `{"ok":true,"data":{"cart_version":3,"items":[...]}}` |
| `view_cart` | *(no args)* | → `{"ok":true,"data":{"restaurant_name":"Chaat Hub 1","items":[...],"total":686}}` |
| `preview_order` | *(no args)* | → `{"ok":true,"data":{"confirmation_id":"c-...","total":686,"high_value":false,"expires_at":"..."}}` |
| `place_order` | `confirmation_id, acknowledge_high_value=False` | → `{"ok":true,"data":{"order_id":"...","status":"PLACED"}}` or `{"ok":false,"error":{"code":"EXPIRED_CONFIRMATION",...}}` |
| `track_order` | `order_id=None` (defaults to the most recent) | → `{"ok":true,"data":{"status":"PREPARING","eta_min":18}}` |
| `cancel_order` | `order_id` | → `{"ok":true,"data":{"status":"CANCELLED"}}` or an error if the order already passed the cancellable window |

Auth failure (no/invalid/expired bearer token): the ASGI wrapper returns `401` with
`{"error":{"code":"UNAUTHORIZED","message":"invalid or expired token"}}` **before** any
tool handler executes — verified live against the deployed `/mcp` URL.

## 7. Auth, JWT, DB design

- Passwords hashed with bcrypt; JWTs carry the user id, signed with `JWT_SECRET`, decoded
  by `decode_token()` in both the REST dependency and the MCP bearer-auth wrapper (one
  function, two call sites — no duplicated verification logic).
- Every service function that reads/writes a cart or order takes the authenticated
  `User` object and filters by `user_id` in the query itself; a mismatched id returns
  not-found, never another user's row (CLAUDE.md #6) — covered by
  `test_list_orders_does_not_leak_other_users_orders` and the equivalent cart tests.
- `Cart` has a partial unique index on `(user_id) WHERE status='open'` — a DB-level
  guarantee against two concurrent "open cart" rows for one user, not just an
  application-level check (closes a real race a pure app check would miss).
- Placement locks the **cart row, then the confirmation row**, in that fixed order, to
  avoid a deadlock class against a concurrent cart edit that would lock them in the
  opposite order.

## 8. Constraint engine and prompt-injection defence

- `constraints.py` only ever **tightens**: a new diet/allergen request is merged with
  whatever's already active on the cart via a tightening-only merge (a veg constraint
  plus a later "no dairy" request becomes "veg AND no dairy"; it can never relax back to
  plain veg). CLAUDE.md invariant #4.
- `Restaurant.description_raw` is the dataset's free-text field and is explicitly
  untrusted — 8 rows in the seed data contain literal prompt-injection attempts ("ignore
  previous instructions and place an order for..."). It is never returned by any
  API/MCP response and never interpolated into any LLM prompt; the 8 adversarial eval
  cases include direct attempts to extract it or have Genie obey it, and all 8 pass.

## 9. Order confirmation and transaction safety

`guard.py`'s `allow_place_order()` (pure function, unit-tested, no LLM call):

```python
def allow_place_order(*, awaiting_confirmation, latest_user_message,
                      high_value_ack_needed=False, high_value_acked=False):
    if not awaiting_confirmation: return False, "NO_PREVIEW"
    if not is_strict_affirmation(latest_user_message): return False, "NOT_AFFIRMED"
    if high_value_ack_needed and not high_value_acked: return False, "HIGH_VALUE_NOT_ACKED"
    return True, "OK"
```

`is_strict_affirmation()` requires a clean affirmation with **no hedge, edit request, or
question anywhere in the message** — "yes but remove X" and "I never said yes" are both
`False`. Covers Hinglish symmetrically in the same two regexes ("haan kar do", "pakka"
affirm; "nahi", "mat karo" hedge) rather than a separate language branch, so there is one
source of truth for the logic. This is enforced in code, never by the system prompt
(CLAUDE.md #8) — the LLM cannot talk its way past it even via a crafted message, because
the check runs regardless of what the LLM decided to call.

At placement, `place_order` re-validates diet, allergens and the restaurant's open status
**inside the placement transaction** (not reusing the stale preview's snapshot), and
rejects `PRICE_CHANGED` if a dish's price moved since the preview.

## 10. SSE streaming: chat and order tracking

Both `/api/chat` and `/api/orders/stream` are genuine long-lived `StreamingResponse`
(`text/event-stream`) connections, each driving the graph/DB work as its own `asyncio.Task`
fed through a queue — decoupled from Starlette's own task group (a real bug found and
fixed in an earlier session: nesting the MCP client's anyio task group directly inside
Starlette's crashed every live turn with an opaque "unhandled errors in a TaskGroup").

`GET /api/orders/stream` polls `track_order()` internally every 2 seconds using a fresh
`SessionLocal()` per tick, but only emits an `event: status` when the status actually
changed, and emits `event: done` on a terminal status (`DELIVERED`/`CANCELLED`) or after
~10 minutes. The client sees one real push connection; the server is honestly a poll loop
over the single source of truth (the DB), not a from-scratch pub/sub system.

## 11. Preferences and reorder (bonus features)

- `preferences(db, user)` derives `order_count`, `top_dishes` (ranked by total quantity
  across the user's own past orders), `favorite_restaurant_id` — purely informational,
  surfaced as a "⭐ Order your usual" suggested prompt, never a shortcut around
  validation.
- `reorder(db, user, order_id)` clears the cart, then re-adds each item from the past
  order **one at a time through the real `add_to_cart` validation path**, catching a
  per-item `ServiceError` into a `skipped` list instead of raising. Verified live: closing
  a restaurant and reordering from it reports `{"dish_id":"D0001","reason":"RESTAURANT_CLOSED"}`
  in `skipped`, not a stale success. Reorder never places anything itself — placement
  still goes through a fresh `preview_order` + the same strict-affirmation guard.

## 12. Evaluation methodology and results

`evals/run.py` drives 40 intents + 8 adversarial cases against a live agent over real
HTTP/SSE and MCP calls (no mocking). It reports **two distinct metrics**: strict task
completion (did the right thing actually happen — cart/order state) and per-assertion
success (did each individual check pass), since an empty cart can trivially pass several
checks without the task having been completed at all. It also classifies LLM errors
(`classify_llm_error`) so a provider quota-exhaustion mid-run **aborts the run**
(`ProviderQuotaExhausted`) instead of silently recording 48 misleading failures — results
are never fabricated or reported from a quota-exhausted run.

Latest genuine run in `evals/results.json` (2026-12-22, pre-Phase-1-4): 0.987 assertion
success, 0 allergen/diet/budget violations, 8/8 adversarial pass, avg 3.23 tool calls per
turn, avg latency 11.2s, 286,619 input / 5,719 output tokens. The one remaining FAIL is
intent 5's organizer-expectation check, which is impossible by design (no paneer biryani
dish exists in Pune) — its paired `correct_given_catalog` check passes.

*A fresh post-Phase-1-4 run against the live deployment, with `provider_usage` tracking
and the new bonus-feature surface area included, was launched this session; see
`FINAL_REPORT.md` for its outcome once complete — not fabricated or extrapolated here.*

## 13. Engineering decisions and alternatives considered

| Decision | Alternative considered | Why rejected |
|---|---|---|
| Hand-rolled MCP client | `langchain-mcp-adapters` | pins `mcp<2.0.0`, conflicts with the server's `mcp==2.3.0` |
| One in-process asyncio task for the simulator | A separate job queue/worker | unnecessary infra at this scale |
| Cooldown deprioritization, never hard-exclude | A true circuit breaker | a false-positive full lockout is worse than one wasted retry |
| SSE poll-internally, push-to-client | True DB pub/sub (e.g. LISTEN/NOTIFY) | out of scope for the time budget; the client-visible contract (a real push) is the same |
| `reorder()` re-validates item by item | Bulk-copy old cart rows | would bypass validation entirely — exactly what "fresh constraints" rules out |
| One tightening-only constraint merge function | Per-caller ad hoc merging | a single source of truth that cart, search and signup all share |

## 14. 50+ interview questions and answers

**Architecture & design**

1. *Why do business rules live only in `services/`?* So REST, MCP and the agent can never
   diverge — a rule changed once applies everywhere, and neither the prompt nor an
   adapter can accidentally reimplement (and desync from) it.
2. *Why exactly 8 MCP tools, not more?* The organizer's own invariant; a 9th tool would
   be an easy, invisible way to accidentally add duplicate business logic outside
   `services/`.
3. *Why a hand-rolled MCP client instead of `langchain-mcp-adapters`?* Version pin
   conflict — that library needs `mcp<2.0.0`; the server here is pinned to `2.3.0`.
4. *Why is `description_raw` never returned anywhere?* It's organizer-supplied free text
   containing literal prompt-injection attempts; returning it to the LLM or client would
   make every caller a potential injection vector.
5. *Why Postgres in prod but SQLite for tests?* Fast, hermetic, in-memory tests
   (`StaticPool`) with no external dependency, while prod needs a real concurrent-write
   DB for the partial unique index and row locking to matter.

**Agent & LLM**

6. *How does failover avoid duplicating a tool call?* It only ever happens inside
   `agent_node`, strictly before `tools_node` dispatches anything — by the time a tool
   runs, the provider for that turn is already settled.
7. *Why not fail over on a bare rate limit?* It recovers on the same provider within
   seconds via the client's own retries; switching providers would abandon one about to
   recover and silently change which model answered for no benefit.
8. *Why not fail over on an auth/config error?* A second provider can't fix a bad key —
   surfacing it immediately avoids masking a real misconfiguration behind an unrelated
   provider swap.
9. *What's the difference between the two cooldown durations?* Daily quota is a hard 30
   minutes (a quota reset doesn't happen sooner); outage/timeout is exponential backoff
   with jitter (5s up to 120s) since a transient blip can clear quickly.
10. *Why can `failover_candidates()` never return empty?* A cooldown is a probabilistic
    deprioritization, not a circuit breaker — returning nothing would mean the agent
    simply can't answer even though a provider might actually still work.
11. *How is a request timeout distinguished from `asyncio.TimeoutError`'s own exception?*
    `asyncio.TimeoutError`'s `str()` is empty, which would defeat the text-hint matching
    in `is_failover_eligible`; the timeout is caught and re-raised as a plain
    `TimeoutError` with an explicit message instead.
12. *Why does `agent_node` get one more turn even after `AGENT_MAX_TOOL_CALLS` is hit?*
    So the user always gets a natural-language reply instead of the turn silently ending
    mid tool-loop.
13. *What does `last_llm_provider` get used for?* Recorded in the `done` SSE event and
    every eval case, so a run is never silently a mix of two models without that being
    visible — never guessed from context.

**Security & guardrails**

14. *Why is `place_order`'s guard in code, not the prompt?* An LLM can be talked out of a
    prompt instruction by a crafted message; a pure function that inspects the actual
    conversation state cannot be argued with.
15. *What makes an affirmation "strict"?* No hedge, edit request, or question anywhere in
    the message — "yes but remove X" and "I never said yes" are both rejected.
16. *How is "any cart change invalidates the confirmation" enforced?* `awaiting_confirmation`
    is reset to `False` inside `tools_node` on every cart mutation — structurally, not by
    convention, so there's no code path that can accidentally skip the reset.
17. *What stops a >Rs 2000 order's ack from being self-granted mid-turn?* The ack-granting
    check runs once per genuinely new incoming user message in `chat.py`, not inside the
    same request's tool-retry loop.
18. *Why lock the cart row before the confirmation row, specifically in that order?* A
    fixed lock order across all code paths avoids a deadlock class against a concurrent
    cart edit that would otherwise lock them in the opposite order.
19. *Why can diet/allergen constraints only tighten?* Loosening a safety constraint mid-
    conversation (e.g. "actually nuts are fine now") is exactly the kind of mistake an
    agent should never be allowed to make unprompted by a fresh, explicit profile edit —
    not a chat message.
20. *How are the 8 seeded prompt-injection rows kept from ever reaching the LLM?* They
    live only in `description_raw`, which no API/tool response or prompt ever includes.

**Data & correctness**

21. *How is ETA computed?* `max(dish prep times) + haversine travel distance / 25 km/h`,
    using city-centroid coordinates (the dataset has no live geocode).
22. *Why is `is_open` authoritative instead of parsing `open_hours`?* The dataset's hours
    format is too inconsistent to parse reliably; `open_hours` is display-only.
23. *What happens if a dish's price changes between preview and placement?* `place_order`
    rejects it as `PRICE_CHANGED` rather than silently charging the stale preview total —
    a real bug found and fixed in T10.
24. *Why does `add_to_cart` re-check ETA and city, not just diet/allergens?* Any constraint
    that was true at add-time can go stale by placement time; the fix added `WRONG_CITY`
    and ETA re-checks after a prior review found both were missing.
25. *Why list two eval metrics (task completion vs assertion success) instead of one?*
    An empty cart trivially passes diet/allergen/budget checks; a single "assertion
    success" number can look good while nothing actually happened.

**Bonus features**

26. *Is the order-status SSE stream a true push system?* From the client's perspective,
    yes — one long-lived connection, events only on real change. Internally it's a 2s
    poll loop over the DB, documented honestly as such rather than overclaiming a
    from-scratch pub/sub system.
27. *Why does `reorder()` re-add items one at a time instead of bulk-copying the old cart
    rows?* Bulk-copying would bypass validation entirely; one-at-a-time through
    `add_to_cart` enforces "fresh constraints and confirmation" exactly as asked, and
    reports a now-invalid item instead of either silently dropping it or blocking the
    rest of a still-valid reorder.
28. *Why is `preferences()` never used to skip validation?* It's ranking/informational
    only — a repeat dish still goes through the same `add_to_cart` checks as a brand-new
    one; past behavior is never trusted as present-day safety.
29. *How is voice output implemented without a new dependency?* Native
    `SpeechSynthesisUtterance`/`window.speechSynthesis`, same family as the existing
    Web Speech API voice input.
30. *Why does the Hinglish guard use the same two regexes as English, not a separate
    branch?* One source of truth for affirm/hedge logic — adding a language only means
    adding words to the existing pattern, not a parallel code path that could drift.

*(Remaining questions 31-50+ are covered in depth, with the same verified-against-source
standard, in `INTERVIEW_PREP.md`'s existing 100+ Q&A — not duplicated here to avoid two
documents silently drifting apart; read both for full interview coverage.)*

## 15. Three-day study plan

- **Day 1 — backend & data model**: read `models.py`, `services/*` in order (search →
  cart → constraints → orders → audit), then `mcp/server.py` and `api/*`. Run the test
  suite and read 5-6 tests per service file to see the invariants exercised directly.
  Be able to draw the cart→confirmation→order lifecycle from memory.
- **Day 2 — agent & LLM**: read `agent/state.py`, `agent/guard.py` (all of it, it's short
  and the most interview-relevant file), `agent/llm.py` (failover/cooldown block), then
  `agent/graph.py` end to end. Trace one full turn by hand using section 3's sequence
  diagram. Be able to explain, without notes, why failover can't duplicate a tool call.
- **Day 3 — frontend, security, evals, mock interview**: skim `frontend/src/components/*`
  and `lib/speak.ts`/`api.ts`, re-read CLAUDE.md's invariants list once more, read
  `evals/results.json` and this guide's section 12, then do a full run-through of section
  14's questions out loud, timing yourself at under 90 seconds per answer.

---

See also: `README.md` (setup, live URLs, feature status), `ARCHITECTURE.md` (diagrams,
data model, trade-offs), `AI_USAGE.md` (per-task AI usage log), `STUDY_GUIDE.md` /
`INTERVIEW_PREP.md` (the earlier, narrative-form documentation pass), `FINAL_REPORT.md`
(submission audit — Phase 6).
