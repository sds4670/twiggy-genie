# CODEBASE_WALKTHROUGH.md

Every source file in `backend/app/`, `frontend/src/`, and the deployment
configs — what it's for, its important functions, dependencies, who calls
it, and where it sits in the architecture. Read in the order below (top to
bottom) for the least-overwhelming path through the codebase.

## Recommended reading order

1. `backend/app/models.py` — the data model everything else operates on.
2. `backend/app/core/{config,db,errors,security}.py` — the plumbing every
   other file depends on.
3. `backend/app/services/constraints.py` — the one source of truth for safety
   rules.
4. `backend/app/services/{cart,orders,search,audit}.py` — business logic.
5. `backend/app/mcp/{context,server}.py` — the MCP tool surface.
6. `backend/app/agent/{state,guard,llm,mcp_client,graph}.py` — the agent.
7. `backend/app/api/{deps,auth,chat,orders,dev}.py` — REST adapters.
8. `backend/app/{main,seed}.py` — wiring and dataset loading.
9. `backend/app/simulator/engine.py` — the background lifecycle loop.
10. `frontend/src/types.ts`, `frontend/src/api.ts` — the frontend's contract
    with the backend.
11. `frontend/src/components/*.tsx`, `frontend/src/lib/*.tsx` — the UI.
12. `evals/run.py`, `data/intents.json`, `evals/adversarial.json` — evaluation.
13. `render.yaml`, `backend/Dockerfile`, `docker-compose.yml` — deployment.

---

## Backend

### `backend/app/models.py`
**Why it exists**: the single source of the database schema — every other
file imports from here, nothing redefines a table shape elsewhere.
**Responsibilities**: 11 SQLAlchemy model classes (`User`, `Restaurant`,
`Dish`, `Cart`, `CartItem`, `Confirmation`, `Order`, `OrderItem`,
`OrderEvent`, `AuditLog`, `Conversation`).
**Important classes**: `Cart` (the partial unique index
`ix_one_open_cart_unique`), `Confirmation` (hash/version/expiry fields),
`Order` (the two `UNIQUE` duplicate-prevention columns).
**Dependencies**: `core/db.py` (`Base`, `utcnow`).
**Called by**: every `services/`, `api/`, `mcp/server.py` file.
**Design decision worth explaining**: restaurants/dishes keep the organizer's
own string ids (`R001..`, `D0001..`) rather than generating UUIDs, so the
seeded data stays traceable to the source dataset.
**Interview question**: "Why is `Order.cart_id` unique?" → it's a
duplicate-order guard independent of application logic — see
ARCHITECTURE.md §10.

### `backend/app/core/config.py`
**Why it exists**: one place every environment-variable-driven setting is
read, with defaults, so no file reaches into `os.environ` directly.
**Responsibilities**: a frozen `Settings` dataclass; a startup assertion that
`ENV=prod` never runs with the dev-only JWT secret.
**Called by**: almost every other file (`settings.<field>`).
**Interview question**: "Why `frozen=True`?" → immutability — nothing should
mutate global config at runtime.

### `backend/app/core/db.py`
**Why it exists**: the SQLAlchemy engine/session factory, and the one
`utcnow()` used everywhere so every timestamp is naive UTC consistently.
**Responsibilities**: `Base` (declarative base), `engine`, `SessionLocal`,
`get_db()` (FastAPI dependency).
**Interview question**: "Why naive UTC, not timezone-aware?" → SQLite drops
tzinfo silently; one convention (`utcnow()`'s `.replace(tzinfo=None)`) avoids
a whole class of comparison bugs between aware/naive datetimes.

### `backend/app/core/errors.py`
**Why it exists**: one exception type, `ServiceError(code, message)`, so
every adapter (REST, MCP) can catch exactly one thing and shape the response
identically.
**Called by**: every `services/` function (raises it); every `api/` route
and `mcp/server.py` tool wrapper (catches it).

### `backend/app/core/security.py`
**Why it exists**: all password/token/rate-limit logic in one file.
**Important functions**: `hash_password`/`verify_password` (bcrypt),
`make_token`/`decode_token` (JWT), `RateLimiter` (in-memory sliding window).
**Called by**: `api/auth.py`, `api/deps.py`, `mcp/server.py`.
**Interview question**: "Why does `verify_password` catch `ValueError`?" →
`bcrypt.checkpw` raises if the stored hash is malformed (or `None` was
somehow passed) — fail closed (return `False`), never raise past this point.

### `backend/app/services/constraints.py`
**Why it exists**: the one file every diet/allergen/budget/ETA/open-status
rule lives in — CLAUDE.md invariant #1 made concrete.
**Important functions**: `norm_allergen`/`validate_allergens`,
`norm_diet`/`stricter_diet`, `effective()` (merges profile + cart + request
constraints, tighten-only), `diet_ok`/`dish_violations`,
`haversine_km`/`travel_minutes`/`eta_minutes`, `restaurant_open`.
**Dependencies**: `core/config.py`, `core/db.py`, `core/errors.py`. No
dependency on any other `services/` file — this is the leaf of the dependency
tree, by design.
**Called by**: `cart.py`, `orders.py`, `search.py`, `api/auth.py`.
**Interview question**: "Walk through `effective()`'s diet-merge logic." →
`stricter_diet(stricter_diet(profile_diet, cart_diet), request_diet)` — two
nested calls because there are three sources to merge, each only ever
tightening.

### `backend/app/services/audit.py`
**Why it exists**: audit writes must survive the caller's own
`db.rollback()` — a single function, `write_audit`, opens its own session.
**Called by**: `cart.py`, `orders.py`.

### `backend/app/services/search.py`
**Why it exists**: `search_restaurants` and `get_menu` — the only read-side
catalog logic.
**Important functions**: `user_location` (real coords, or a city-centroid
fallback), `search_restaurants` (hard-filter then soft-rank), `get_menu`
(every dish, each flagged eligible/blocked, never silently hidden).
**Dependencies**: `constraints.py`.
**Called by**: `mcp/server.py`.
**Design decision**: `blocked_by` in the output — a dict tallying *why* dishes
were excluded, so a refusal can be explained truthfully.

### `backend/app/services/cart.py`
**Why it exists**: the only place cart state is mutated.
**Important functions**: `get_or_create_cart` (row-locked, handles the
create-race via `IntegrityError` recovery), `_check_qty`,
`_persist_constraints` (tighten-only), `add_to_cart` (the big one — see
STUDY_GUIDE.md Chapter 15 scenario 1 for a full trace), `_apply` (diffs the
hypothetical next item set against the real `CartItem` rows), `view_cart`.
**Dependencies**: `constraints.py`, `audit.py`, `search.py` (for
`user_location`).
**Called by**: `mcp/server.py`.
**Interview question**: "Why recompute the *hypothetical* next item set as a
plain dict before touching the DB?" → lets every validation (quantity,
dishes-exist, single-restaurant, diet/allergen/budget/ETA) run against the
*would-be* final state before any row is written — nothing partially applies
on a late rejection.

### `backend/app/services/orders.py`
**Why it exists**: `preview_order`, `place_order`, `track_order`,
`cancel_order` — the highest-stakes file in the project.
**Important functions**: `_hash`/`_payload_hash`, `_revalidate` (re-checks
everything, shared by both preview and placement), `preview_order`,
`place_order` (see ARCHITECTURE.md §9's full flowchart), `track_order`,
`cancel_order`.
**Dependencies**: `constraints.py`, `audit.py`, `search.py`,
`simulator/engine.py` (`schedule_next`).
**Called by**: `mcp/server.py`, `api/orders.py`.
**Design decision worth explaining**: `_revalidate` is called by *both*
`preview_order` and `place_order` — one function, not two near-duplicates,
so a rule added here automatically applies at both checkpoints.

### `backend/app/mcp/context.py`
**Why it exists**: a `ContextVar` holding the authenticated user id for the
duration of one MCP request — the only way tool functions (which don't
receive the raw HTTP request) learn who's calling.
**Called by**: `mcp/server.py` (sets it), every tool function in
`mcp/server.py` (reads it via `_user()`).

### `backend/app/mcp/server.py`
**Why it exists**: the actual `/mcp` route — exactly 8 tool functions plus
the bearer-auth gate.
**Important classes/functions**: `ToolResult`, `_user`/`_ok`/`_err`, the 8
tool functions themselves, `_BearerAuthASGI`, `build_server`/
`build_mcp_route`.
**Dependencies**: `core/db.py`, `core/errors.py`, `core/security.py`,
`models.py`, `services/cart.py`, `services/orders.py`, `services/search.py`,
`mcp/context.py`.
**Called by**: `agent/mcp_client.py` (Genie), any external MCP client,
`main.py` (mounts the route at startup).
**Design decision worth explaining**: `build_server()`/`build_mcp_route()`
are factories, not module-level singletons, because the SDK's session
manager can only be `.run()` once per instance.

### `backend/app/agent/state.py`
**Why it exists**: the typed `AgentState` LangGraph operates on, plus its
(de)serialization to `conversations.state_json`.
**Important**: `AgentState` TypedDict, `_PERSISTED_FLAGS`, `new_state`,
`load_state`, `dump_state`.
**Called by**: `api/chat.py`, `agent/graph.py`.

### `backend/app/agent/guard.py`
**Why it exists**: the one file that decides if `place_order` is allowed to
run — in code, with its own unit tests, never the prompt.
**Important functions**: `is_strict_affirmation` (regex, English + Hinglish),
`allow_place_order`.
**Called by**: `agent/graph.py::tools_node`, `api/chat.py` (indirectly, via
`is_strict_affirmation` for the high-value-ack check).
**Interview question**: "Why is there no self-flip of `high_value_acked`
inside `allow_place_order` itself?" → it would let one pre-total "yes" satisfy
both the preview confirmation and the high-value ack before the user ever
saw the total — the ack can only be granted in `chat.py`, on a genuinely new
incoming message.

### `backend/app/agent/llm.py`
**Why it exists**: the provider-agnostic LLM factory + error classification,
added this round.
**Important functions**: `build_llm` (Gemini or Groq, by `LLM_PROVIDER`),
`mcp_tool_to_schema`, `classify_llm_error` (`daily_quota`/`rate_limited`/
`other`).
**Called by**: `agent/graph.py` (`build_llm`, `mcp_tool_to_schema`),
`api/chat.py` (`classify_llm_error`).

### `backend/app/agent/mcp_client.py`
**Why it exists**: the host-side MCP client Genie's graph uses.
**Important functions**: `mcp_session` (async context manager — one full
MCP handshake per call), `list_tool_schemas` (cached process-wide, added this
round), `call_tool`.
**Called by**: `agent/graph.py`.
**Design decision worth explaining**: the tool-schema **cache** avoids
re-fetching the tool *list*; it does **not** avoid opening a new MCP session
per tool *call* — a real, documented remaining cost (STUDY_GUIDE.md
Chapter 3).

### `backend/app/agent/graph.py`
**Why it exists**: the actual LangGraph definition — `agent_node`,
`tools_node`, and the routing between them.
**Important**: `SYSTEM_PROMPT`, `_latest_user_text`, `agent_node`,
`tools_node`, `_route_after_agent`, `_route_after_tools`, `build_graph`.
**Dependencies**: `core/config.py`, `agent/mcp_client.py`, `agent/guard.py`,
`agent/llm.py`, `agent/state.py`.
**Called by**: `api/chat.py`.
**Interview question**: "Why does `tools_node` reset
`awaiting_confirmation`/`high_value_ack_needed`/`high_value_acked` to `False`
on a successful `add_to_cart`?" → any cart change invalidates a prior preview
(CLAUDE.md #3) — this is the code that makes that true, not just documented.

### `backend/app/api/deps.py`
**Why it exists**: `current_user` — the FastAPI dependency every
authenticated REST route uses.
**Called by**: `api/auth.py`, `api/chat.py`, `api/orders.py`, `api/dev.py`.

### `backend/app/api/auth.py`
**Why it exists**: signup/login/profile/eval-token REST routes.
**Important**: `Profile`/`Signup`/`Login`/`EvalProfile` Pydantic models (with
validators calling `norm_diet`/`validate_allergens`/`norm_city`), `signup`,
`login`, `get_profile`/`put_profile`, `eval_token`.
**Dependencies**: `core/security.py`, `services/constraints.py`,
`core/errors.py`.
**Interview question**: "Why does `Profile._allergens`'s validator catch
`ServiceError` and re-raise `ValueError`?" → Pydantic validators need to
raise `ValueError` (or `AssertionError`) to produce a clean 422; `ServiceError`
is the `services/`-layer exception type, so it's translated at this one
boundary.

### `backend/app/api/chat.py`
**Why it exists**: the SSE `/api/chat` endpoint — the most intricate file in
the backend.
**Important**: `_sse`, `_text_of` (handles Gemini's list-of-parts content
shape), `_merge_state`, `chat` (the route), `produce` (the independent
`asyncio.Task` running the graph), `gen` (the queue-draining generator).
**Dependencies**: `agent/graph.py`, `agent/guard.py`, `agent/llm.py`,
`agent/state.py`, `services/cart.py`.
**Interview question**: see STUDY_GUIDE.md Chapter 11/ARCHITECTURE.md §12 for
the exact TaskGroup bug this file's `produce`/`gen` split fixes.

### `backend/app/api/orders.py`
**Why it exists**: thin REST wrappers (`/orders/track`, `/orders/{id}/
cancel`) over `services/orders.py`, for the frontend's plain-HTTP tracking
panel.
**Dependencies**: `services/orders.py`.

### `backend/app/api/dev.py`
**Why it exists**: a test-only hook (`POST /dev/advance/{order_id}`) to force
an order's next lifecycle transition, mounted only when `ENV != prod`.
**Dependencies**: `simulator/engine.py::advance_one`.

### `backend/app/main.py`
**Why it exists**: wires everything together — the FastAPI app, its
`lifespan`, all routers, the MCP route, health checks.
**Important**: `lifespan` (creates tables, seeds if empty, backfills the
partial unique index on Postgres if missing, builds a fresh MCP server/route,
starts the simulator task), `health`, `ready`.
**Dependencies**: every router module, `mcp/server.py`, `seed.py`,
`simulator/engine.py`.

### `backend/app/seed.py`
**Why it exists**: loads the organizer dataset (`data/restaurants.json`,
`data/dishes.json`) into the database, idempotently.
**Important**: `is_injection` (flags restaurant descriptions that don't match
the expected template, or match an instruction-like pattern), `seed`.
**Called by**: `main.py` (on startup, if the table is empty).

### `backend/app/simulator/engine.py`
**Why it exists**: the background order-lifecycle advancement loop.
**Important**: `STAGE_FLOW`/`STAGE_MINUTES`, `schedule_next`,
`_advance_locked` (caller must hold the row lock), `advance_one`,
`advance_due_orders`, `run_background_loop`.
**Called by**: `services/orders.py` (`schedule_next`), `main.py`
(`run_background_loop`), `api/dev.py` (`advance_one`).

---

## Frontend

### `frontend/src/types.ts`
**Why it exists**: every shape the frontend and backend agree on —
`User`, `Cart`/`CartItem`, `PreviewStatus`, `OrderStatus`/`OrderEvent`,
`ChatMessage`/`ToolCall`, and the real tool-result shapes
(`SearchDish`/`SearchRestaurant`/`SearchRestaurantsResult`, `MenuItem`/
`MenuResult`) used so `ResultCards.tsx` never has to guess a field name.

### `frontend/src/api.ts`
**Why it exists**: every HTTP/SSE call to the backend, in one file.
**Important**: `request` (shared fetch wrapper, throws `ApiError`),
`signup`/`login`/`evalToken`/`getProfile`/`trackOrder`/`cancelOrder`,
`streamChat` (hand-parses the SSE framing), `cartFromEvent`.

### `frontend/src/App.tsx`
**Why it exists**: the root component — holds the auth token/user in
`localStorage`, renders `AuthScreen` or `ChatScreen`.

### `frontend/src/components/AuthScreen.tsx`
**Why it exists**: login/signup/guest-token UI.
**Dependencies**: `api.ts`.

### `frontend/src/components/ChatScreen.tsx`
**Why it exists**: the main screen — message list, input, cart/tracking
column, mobile drawer. The most stateful component in the frontend.
**Important**: `SUGGESTED_PROMPTS`, `send` (drives `streamChat` and reduces
each SSE event into message/cart/preview state), the loading-skeleton and
failed-message-retry rendering.
**Dependencies**: `api.ts`, `lib/markdown.tsx`, `components/{CartDrawer,
CartPanel, OrderTracking, ResultCards, ToolCallTrace, VoiceButton}.tsx`.

### `frontend/src/components/CartPanel.tsx`
**Why it exists**: renders the cart + the confirm button, gated by
`previewIsFresh` (UX-only; the real gate is server-side).

### `frontend/src/components/CartDrawer.tsx`
**Why it exists**: a mobile bottom-sheet wrapper around the same
cart/tracking content `ChatScreen` shows inline on desktop.

### `frontend/src/components/OrderTracking.tsx`
**Why it exists**: fetches and displays the latest order's status + a cancel
button, gated by the same cancellable-status set the backend enforces.
**Dependencies**: `api.ts`, `components/StatusTimeline.tsx`.

### `frontend/src/components/StatusTimeline.tsx`
**Why it exists**: renders the real `STAGE_FLOW` as a visual progress bar —
`STAGES` here is kept in sync with `simulator/engine.py::STAGE_FLOW` by
convention (never invented).

### `frontend/src/components/ResultCards.tsx`
**Why it exists**: turns the last `search_restaurants`/`get_menu` tool
result in a turn into structured dish cards — the frontend's main defense
against ever showing an invented dish/price.
**Dependencies**: `lib/dishImages.tsx` (the category-illustration component).

### `frontend/src/components/ToolCallTrace.tsx`
**Why it exists**: a collapsible, monospace trace of the raw tool calls/
results for one assistant turn — transparency/debugging, hidden by default.

### `frontend/src/components/VoiceButton.tsx`
**Why it exists**: optional voice input via the browser's
`SpeechRecognition`/`webkitSpeechRecognition` API, feature-detected (renders
nothing if unsupported).

### `frontend/src/lib/markdown.tsx`
**Why it exists**: renders Genie's `**bold**`/`- bullet` conventions without
a markdown library or any HTML injection risk (everything stays text, never
`dangerouslySetInnerHTML`).

### `frontend/src/lib/dishImages.tsx`
**Why it exists**: license-free dish "photos" — Unicode emoji chosen by
matching the dish's real name/cuisine against keyword/cuisine rules drawn
from the actual dataset vocabulary.

### `frontend/src/main.tsx`
**Why it exists**: the Vite/React entry point — mounts `<App />`.

---

## Evaluation and deployment

### `evals/run.py`
**Why it exists**: the harness that drives the live, deployed agent over
real SSE for 40 intents + 8 adversarial cases, verifying every outcome via
separate scripted MCP calls.
**Important**: `run_chat`, `evaluate_case`, the per-check functions
(`check_diet_ok`, `check_no_allergen`, `check_confirm_before_order`, etc.),
`requires_real_order`/`ProviderQuotaExhausted` (added this round), `main`.

### `data/intents.json` / `evals/adversarial.json`
**Why they exist**: the fixed test cases — 40 official intents, 8 written
adversarial scenarios — each with a `profile`, `text`, and `expect` dict the
harness checks against.

### `render.yaml` / `backend/Dockerfile` / `docker-compose.yml`
**Why they exist**: deployment-as-code — the Render service/database
definitions, the container build, and a local-parity Postgres stack.
