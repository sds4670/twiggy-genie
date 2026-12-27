# Twiggy x Genie

**Safety-first, agentic food ordering.** A commerce backend, a remote MCP (Model
Context Protocol) server exposing exactly 8 tools, and "Genie" — a LangGraph +
Gemini chat agent that orders food for you, but can never place an order without
a human first seeing a real price and saying yes. Built for India AI Open, Round 2.

[![Backend](https://img.shields.io/badge/backend-FastAPI-009688)](https://fastapi.tiangolo.com/)
[![Agent](https://img.shields.io/badge/agent-LangGraph-1C3C3C)](https://langchain-ai.github.io/langgraph/)
[![MCP](https://img.shields.io/badge/MCP-8%20tools-blue)](https://modelcontextprotocol.io/)
[![Frontend](https://img.shields.io/badge/frontend-React%2019%20%2B%20TS-61DAFB)](https://react.dev/)
[![Tests](https://img.shields.io/badge/backend%20tests-152%20passing-success)](#testing-and-evaluation)
[![Deployed](https://img.shields.io/badge/deployed-Render-46E3B7)](#deployment)

---

## 1. Project overview

### The business problem

Food-delivery apps make you *tap* your way to an order: filter by cuisine, scroll
a menu, add items one at a time, re-check every dish for your allergy, and only
then see the total. That's slow, and every one of those steps is a place a
distracted user can order something unsafe — a dish with their allergen, over
their budget, from a restaurant that's actually closed.

An LLM agent can *talk* you to an order in one sentence: "a vegetarian dinner
without dairy under ₹350, I'm allergic to peanuts." But a bare LLM is not
something you can safely hand your wallet to — it can hallucinate a dish that
doesn't exist, misread "I don't want dairy" as a dairy order, or get talked into
skipping confirmation by text hidden inside a restaurant's own menu description
(a prompt-injection vector that is *real* in this project's own dataset — 8 of
120 restaurants have an injected instruction in `description_raw`).

### The solution

**Twiggy** is the commerce backend: restaurants, dishes, carts, orders, a
delivery-lifecycle simulator — all real, deterministic, SQL-backed business
logic. **Genie** is the conversational layer on top, but it never touches the
database directly. Genie is just another client of an MCP server that exposes
exactly 8 tools, the same 8 tools any other MCP-compatible client (Claude
Desktop, Cursor, the MCP Inspector) could call. Every rule that matters — diet,
allergens, budget, delivery-time limits, which restaurant is actually open,
whether a confirmation is still valid — lives in one place
(`backend/app/services/`), is enforced in Python, and is **re-checked inside the
database transaction that places the order**, not trusted from whatever the
conversation said five turns ago.

**Value proposition:** the same natural-language convenience as a chat-based
ordering assistant, with the guarantee that no business rule can be talked
around — not by the user, not by an injected instruction in untrusted menu text,
and not by the LLM "deciding" the user meant yes.

### Live deployment

| Service | URL |
|---|---|
| Frontend (React SPA) | https://twiggy-genie-frontend.onrender.com |
| Backend (REST + MCP) | https://twiggy-genie-backend-rmi5.onrender.com |
| MCP endpoint | https://twiggy-genie-backend-rmi5.onrender.com/mcp |
| API docs (Swagger) | https://twiggy-genie-backend-rmi5.onrender.com/docs |

Both run on Render's **free tier** — the backend can take ~30s to wake from an
idle sleep on the first request.

### Key features

- **8 MCP tools**, 1:1 with the backend's own service functions — no business
  logic lives in the MCP layer, the REST layer, or the agent's prompt.
- **Human-in-the-loop order placement**: `preview_order` → a real total, a
  single-use confirmation id, a 10-minute expiry → `place_order` only succeeds
  with that exact id, re-validated against the cart's current state.
- **Code-enforced confirmation guard** (`agent/guard.py`): Genie cannot call
  `place_order` unless the state machine says a fresh preview exists *and* the
  user's latest message is a strict, unhedged "yes" — a regex-based check with
  its own unit tests, not a prompt instruction the model could ignore.
- **Tighten-only safety constraints**: once you say "no dairy," that constraint
  lives on the cart and can only get *stricter* in later turns, never looser.
- **Prompt-injection resistant by construction**: a restaurant's free-text
  `description_raw` is stored for audit only and is never returned by any API,
  MCP tool, or LLM prompt — there's no channel for an injected instruction to
  reach the model at all.
- **Hinglish support**: the confirmation guard and system prompt understand
  "haan kar do," "nahi, ruko," "theek hai" the same way as their English
  equivalents.
- **Voice input** via the browser's Web Speech API (feature-detected, no new
  dependency).
- **Configurable LLM provider**: Gemini by default, with an optional Groq
  fallback behind the same interface, for when a free-tier daily quota runs out.

---

## 2. System architecture

```mermaid
flowchart TB
    subgraph Client
        FE["React + TS SPA<br/>(frontend/)"]
        MCPClient["External MCP client<br/>(Claude Desktop, Cursor,<br/>MCP Inspector)"]
    end

    subgraph Backend["FastAPI backend (backend/app/)"]
        REST["REST API<br/>auth, profile, eval/token,<br/>orders/track, orders/cancel"]
        Chat["/api/chat (SSE)<br/>LangGraph agent + Gemini/Groq"]
        MCP["/mcp<br/>8 tools, bearer-gated"]
        Services["services/<br/>cart · orders · search ·<br/>constraints · audit"]
        Sim["simulator/engine.py<br/>background asyncio loop"]
    end

    DB[("PostgreSQL<br/>(SQLite in tests)")]

    FE -- "HTTPS + SSE" --> REST
    FE -- "HTTPS + SSE" --> Chat
    MCPClient -- "Streamable HTTP + bearer JWT" --> MCP
    Chat -- "MCP client\n(same tools)" --> MCP
    REST --> Services
    MCP --> Services
    Services --> DB
    Sim --> DB
```

**The one rule this diagram encodes:** Genie's box (`Chat`) and an external MCP
client's box both terminate at the exact same `/mcp` tool surface, which itself
is a thin wrapper over `services/`. There is no second, shorter path from the
LLM to the database. See `ARCHITECTURE.md` for 15 more diagrams covering each
piece of this in detail (agent workflow, confirmation flow, concurrency,
deployment, evaluation, and more).

---

## 3. Technology stack

| Technology | Why it's here |
|---|---|
| **FastAPI** | Async-native, typed REST framework; generates the OpenAPI docs at `/docs` for free. |
| **SQLAlchemy 2 (ORM)** | Typed models, `with_for_update()` row locking, portable partial unique indexes (SQLite + Postgres) for the concurrency guarantees this project needs. |
| **PostgreSQL** (Postgres in prod, SQLite in tests) | Relational, ACID, row-level locking — all three matter for cart/confirmation concurrency; no graph or document structure is needed (see §14 in `ARCHITECTURE.md` for the Postgres-vs-MongoDB trade-off). |
| **Pydantic v2** | Request/response validation on REST; also used for the MCP tool wrapper's `ToolResult {ok, data|error}` shape. |
| **`mcp` Python SDK** (pinned `2.3.0`) | The official MCP server implementation — Streamable HTTP transport, JSON-RPC framing, tool schema generation from Python type hints. |
| **LangGraph** | A two-node state machine (`agent` ⇄ `tools`) for the agent's tool-calling loop — chosen over a hand-rolled `while` loop for its built-in state typing, event streaming (`astream_events`), and because the loop genuinely needs conditional routing, not just repetition. |
| **`langchain-google-genai`** | Gemini tool-calling integration (`gemini-3.5-flash-lite`). |
| **`langchain-groq`** | Optional fallback provider, same `bind_tools()`/`ainvoke()` interface. |
| **PyJWT + bcrypt** | Stateless bearer-token auth; industry-standard adaptive password hashing. |
| **React 19 + TypeScript + Tailwind v4 (Vite)** | Typed component frontend; Tailwind utility classes avoid a separate CSS build step. |
| **Server-Sent Events (SSE)** | One-directional, HTTP-native streaming for the chat endpoint — see §11 for why this beat WebSocket here. |
| **Docker / docker-compose** | Reproducible local Postgres + backend; same `Dockerfile` Render builds in production. |
| **Render** | Free-tier web service (backend), free-tier static site (frontend), free-tier Postgres — all created via Render's REST API. |

---

## 4. End-to-end request lifecycle

A single message like *"a vegetarian dinner without dairy under ₹350"*:

```mermaid
sequenceDiagram
    participant U as User (browser)
    participant FE as React SPA
    participant API as FastAPI /api/chat (SSE)
    participant G as LangGraph agent
    participant LLM as Gemini
    participant MCP as /mcp server
    participant Svc as services/
    participant DB as Postgres

    U->>FE: types message, hits send
    FE->>API: POST /api/chat (SSE stream opens)
    API->>G: astream_events(state)
    G->>LLM: SystemPrompt + history, tools bound
    LLM-->>G: tool_call: search_restaurants(diet=veg, exclude_allergens=[dairy], max_price=350)
    G->>MCP: call_tool("search_restaurants", args) over a real MCP session
    MCP->>Svc: search_restaurants(db, user, ...)
    Svc->>DB: SELECT restaurants/dishes in user's city
    Svc-->>MCP: {applied_constraints, restaurants: [...], blocked_by: {...}}
    MCP-->>G: ToolResult{ok:true, data:{...}}
    G->>LLM: tool result appended to history
    LLM-->>G: final text reply (no more tool calls)
    G-->>API: AIMessage (streamed token-by-token)
    API-->>FE: event: token (repeated), then event: cart, event: done
    FE-->>U: renders markdown reply + structured dish cards
```

Every tool result the LLM sees is **structured JSON from the real database** —
never an invented dish, price, or availability. The dish cards the frontend
renders also come straight from that same JSON, not from parsing the model's
prose.

---

## 5. The 8 MCP tools

All 8 live in `backend/app/mcp/server.py`, each a thin wrapper that opens a DB
session, resolves the authenticated user from a contextvar set by the bearer-auth
gate, calls exactly one `services/` function, and returns `{ok, data}` or
`{ok: false, error: {code, message}}`.

### `search_restaurants`
**Input:** `query?, cuisine?, max_price?, max_eta_min?, min_rating?, spice?, diet?, exclude_allergens?, limit=5`
**Calls:** `services/search.py::search_restaurants`
**Output:**
```json
{
  "applied_constraints": {"diet": "veg", "allergens": ["dairy"], "max_total": 350, "max_eta_min": null},
  "restaurants": [{"restaurant_id": "R012", "name": "...", "cuisine": "North Indian",
                   "rating": 4.3, "price_band": 2, "dishes": [{"dish_id": "D0231", "name": "...", "price": 280, ...}]}],
  "blocked_by": {"DIET": 14, "ALLERGEN:dairy": 6}
}
```
`blocked_by` is what lets the agent *honestly explain a refusal* ("nothing
matched because of your dairy allergy") instead of inventing a reason.

### `get_menu`
**Input:** `restaurant_id`
**Calls:** `search.py::get_menu`. Returns every dish at that restaurant, each
flagged `eligible`/`blocked_reasons` against the user's current constraints —
never filtered out silently.

### `add_to_cart`
**Input:** `dish_id, quantity=1, operation="add"|"set"|"remove"|"swap", replace_dish_id?, diet?, exclude_allergens?, max_total?, max_eta_min?`
**Calls:** `cart.py::add_to_cart`. Validates quantity (1–20), allergen names,
single-restaurant-per-cart, diet/allergen/budget/ETA, and that the restaurant is
open and in the user's city — **before** writing anything.
**Errors:** `BAD_QUANTITY`, `UNSUPPORTED_ALLERGEN`, `DISH_NOT_FOUND`,
`CART_RESTAURANT_MISMATCH`, `RESTAURANT_CLOSED`, `WRONG_CITY`, `DIET`,
`ALLERGEN:<name>`, `BUDGET`, `ETA`.

### `view_cart`
**Input:** none. Returns the current cart with live-computed `total` and `eta_min`.

### `preview_order`
**Input:** none. **Calls:** `orders.py::preview_order`. Re-validates everything,
then mints a single-use confirmation token (SHA-256 hashed before storage),
bound to the cart's exact `id`, `version`, and a hash of its items/total, with a
10-minute expiry. Returns `{confirmation_id, expires_at, total, eta_min,
requires_high_value_ack}`.

### `place_order`
**Input:** `confirmation_id, acknowledge_high_value=false`
**Calls:** `orders.py::place_order` — the one transaction in this whole project
that must be airtight. See §9 for the full checklist it runs inside one
transaction with the cart row locked, then the confirmation row.

### `track_order`
**Input:** `order_id?` (omit for the most recent order). Returns status + full
`OrderEvent` history. Filtered by `user_id` — another user's order id comes back
`ORDER_NOT_FOUND`, never leaked.

### `cancel_order`
**Input:** `order_id`. Only `PLACED`/`ACCEPTED`/`PREPARING` orders are
cancellable (`NOT_CANCELLABLE` otherwise).

---

## 5a. Bonus: group orders (shared link)

A host picks a restaurant and gets a shareable link (`POST /api/group-orders`);
anyone logged in who opens it (`/?group=<token>` in the frontend) can add their
own items under their own name. The host finalizes (`.../finalize`) into their
own, must-be-empty Cart, then checks out through the **normal**
`preview_order`/`place_order` flow unchanged.

- **REST-only, not a 9th MCP tool** (CLAUDE.md #2 fixes exactly 8) — a shared
  link is inherently a flow a non-chat friend can open, so it doesn't belong in
  the agent's tool set.
- **Diet/allergen tighten-only across participants**, the same rule as a single
  Cart (CLAUDE.md #4): each join folds that person's own diet/allergens into
  the group's merged constraint via `services/constraints.py`'s existing
  `stricter_diet`/allergen-union logic — never loosened. If tightening would
  retroactively conflict with an item someone already added, the join/add is
  rejected (`GROUP_CONSTRAINT_CONFLICT`) rather than silently dropping their
  item.
- Business logic lives in `services/group_orders.py`; REST wrapper in
  `api/group_orders.py`. See `backend/tests/test_group_orders.py` (7 tests).

---

## 6. Database overview

9 tables — see `ARCHITECTURE.md` §6 for the full ER diagram. In short:
`users` → `carts` (one open cart per user, DB-enforced via a partial unique
index) → `cart_items`; `restaurants` → `dishes`; `confirmations` (bridges a cart
snapshot to a single-use token); `orders` → `order_items` + `order_events`
(the delivery-lifecycle trail); `audit_log` (every rejected action, written in
its own DB session so it survives the caller's rollback); `conversations`
(Genie's serialized LangGraph state, so a chat thread survives a server
restart).

---

## 7. Security and guardrail architecture

- **Authentication**: JWT (HS256), `sub`=user id, `iss`/`aud` pinned, expiry
  required. Passwords hashed with bcrypt. `/api/eval/token` can only mint a
  brand-new, password-less synthetic user — it is public by design (so an
  evaluator or MCP client can self-serve a token) but structurally cannot log in
  as, or leak data about, an existing real user.
- **Per-user isolation**: every cart/order query filters by the authenticated
  user's own id (`WHERE user_id = :uid`); a crafted order id belonging to
  another user returns `ORDER_NOT_FOUND`, verified by a dedicated regression
  test (`test_other_users_order_is_not_found_not_leaked`).
- **Diet/allergen/budget guardrails**: one source of truth
  (`services/constraints.py`), applied identically whether the caller is the
  REST API, an MCP tool, or Genie. Tighten-only: a request can narrow a diet or
  add an allergen, never loosen one already on the cart.
- **Prompt-injection defense**: `description_raw` (the dataset's free-text
  restaurant description — 8 of 120 rows carry an injected instruction) is
  stored for audit only and is never returned by any tool or put in any LLM
  prompt. There is no code path for it to reach the model.
- **Confirmation integrity**: single-use, hashed, cart-version-bound, 10-minute
  TTL, re-validated — see §9.
- **Human-in-the-loop, enforced in code**: `agent/guard.py`'s
  `allow_place_order` is a pure function with its own unit tests; the LangGraph
  `tools_node` calls it before ever letting a `place_order` tool call reach the
  MCP server. A prompt cannot override it because it isn't in the prompt.
- **Rate limiting**: a simple in-memory sliding window on `/api/eval/token`
  (documented single-instance limitation).
- **Secrets**: `.env`/`*.db` never committed (verified via full-history secret
  scan); JWT secret generated per-deploy by Render, never hardcoded.

---

## 8. Agent workflow (LangGraph)

Two nodes, one loop:

```mermaid
stateDiagram-v2
    [*] --> agent
    agent --> tools: has tool_calls
    agent --> [*]: no tool_calls (final reply)
    tools --> agent: always (one more turn,\neven over budget)
```

`agent_node` binds the 8 MCP tool schemas (cached process-wide — they never
change) and asks the LLM to reply or call a tool. `tools_node` runs the
code-level `place_order` guard, calls the real MCP server for everything else,
and updates the per-turn confirmation state. If the tool-call budget
(`AGENT_MAX_TOOL_CALLS`, default 6) is spent, `agent_node` unbinds the tools and
forces one final plain-text turn — the agent never just stops silently.

### 8a. Language handling (English / Hindi / Hinglish)

`agent/language.py` is pure, deterministic code (never the prompt) that decides
which language Genie replies in, then pins it with its own `SystemMessage` each
turn:

- **Detection is grammar-based, not vocabulary-based.** It looks for Devanagari
  script, an explicit "switch to X" phrase, or a closed set of Hindi/Hinglish
  function words (`hai`, `chahiye`, `nahi`, `kitna`, ...). Dish names, city
  names and restaurant names are never checked — ordering "Paneer Tikka from
  Hyderabad Biryani House" stays English, it isn't an accidental Hindi trigger.
- **Default is English.** A message with no language markers at all (a bare
  dish name, "ok") is ambiguous: the resolver keeps whatever language the
  conversation was already in, or falls back to English if there's no history.
- **Explicit switching and persistence**: `resolve_language()` takes an
  optional frontend-picked language (`ChatIn.language`, "en"/"hi"/"hinglish")
  that wins outright, then an in-text switch request, then detection, then the
  previous turn's language. The resolved value is stored on `AgentState` and
  persisted in `conversations.state_json`, so it survives a page reload.
- Hinglish understanding (not just reply) stays unconditional in `SYSTEM_PROMPT`
  — Genie must parse a Hinglish request correctly even while replying in
  English, because `requested`/switch detection can change the *reply* language
  independently of what language the *user* just wrote in.

### 8b. Voice ordering

Browser-native only (`SpeechRecognition`/`SpeechSynthesis`, no new dependency).
`VoiceButton.tsx` fills the chat input (never auto-sends — the user still edits
and confirms), using the recognition locale (`en-IN`/`hi-IN`) that matches the
active reply language, and surfaces mic-permission-denied and
browser-unsupported states inline instead of silently doing nothing.
`lib/speak.ts` speaks replies back with a matching synthesis voice/locale and an
adjustable rate; a new turn always cancels any speech still playing from the
previous one. The language picker, voice-on/off toggle and speech rate are
persisted in `localStorage` (`lib/voicePrefs.ts`). Voice never bypasses
`preview_order`/confirmation — it only ever changes what text ends up in the
input box or how a reply is read aloud, same guardrails as typed text.

### 8c. Provider reliability visibility

`GET /api/chat/provider_status` (authenticated) reports, per provider, whether
it's configured, currently in cooldown, and its consecutive-failure streak —
never a credential or the raw provider error text. Backs ops/UI visibility into
the Gemini/Groq failover state described in section 9's confirmation flow and
`agent/llm.py`'s cooldown machinery.

---

## 9. Order confirmation — human-in-the-loop in detail

```
add_to_cart (×N) → preview_order → [user says a clean "yes"] → place_order
       ^                                                            |
       +---- any cart edit resets awaiting_confirmation to False ---+
```

`place_order`'s transaction (`services/orders.py`), in order:
1. Look up the confirmation by its **hashed** token (`CONF_INVALID` if unknown).
2. Check it belongs to this user (`CONF_WRONG_USER`).
3. **Lock the cart row, then the confirmation row** (fixed order — avoids
   deadlocking against a concurrent cart edit).
4. Reject if already used (`CONF_USED`), expired (`CONF_EXPIRED`), the cart is
   no longer open or its version moved (`CONF_STALE_CART`), or the payload hash
   doesn't match (`CONF_INVALID`).
5. **Re-run every guardrail** — open status, city, diet, allergens, budget, ETA
   — inside this same transaction.
6. **Re-compute the total** and reject if it changed since preview
   (`PRICE_CHANGED`) — a dish's price can move without the cart itself changing.
7. Require `acknowledge_high_value=true` if the total is over ₹2,000
   (`HIGH_VALUE_NO_ACK`).
8. Only then: create the `Order`, mark the confirmation used, close the cart.

Genie's own guard (`agent/guard.py`) additionally requires a *second*, later,
unhedged "yes" for a high-value order — before the tool call even reaches this
transaction.

---

## 10. Local installation

Requires Python 3.11+, Node 20+, and Postgres (SQLite is used automatically for
local dev/tests via `DATABASE_URL`).

```bash
# backend
cd backend
python -m venv .venv
./.venv/Scripts/python -m pip install -r requirements.txt   # Windows; .venv/bin/... on Unix
cp ../.env.example ../.env   # fill in GOOGLE_API_KEY, JWT_SECRET
./.venv/Scripts/python -m uvicorn app.main:app --port 8000

# frontend
cd frontend
npm install
cp .env.example .env   # VITE_API_BASE_URL=http://localhost:8000
npm run dev
```

**Environment variables** (`.env.example`): `DATABASE_URL`, `JWT_SECRET`,
`TRAVEL_SPEED_KMPH`, `ENFORCE_OPEN_HOURS`, `SIM_SPEED`/`SIM_TICK_SECONDS`,
`AGENT_MCP_URL`. LLM provider: `LLM_PROVIDER` (`gemini` default or `groq`),
`GOOGLE_API_KEY` + `GEMINI_MODEL`, `GROQ_API_KEY` + `GROQ_MODEL`,
`LLM_MAX_RETRIES` (default `2`, lower than the SDK default of 6, so a doomed
call fails fast instead of eating latency on retries that cannot succeed).

Run tests: `cd backend && ./.venv/Scripts/python -m pytest -q` — **152 tests,
all passing** (26 Dec 2026).

---

## 11. API and MCP client usage

### Test logins

A real, standing account exists on every deployment (created idempotently on
app startup, same bcrypt path as a normal signup — see `main.py::_ensure_
demo_user`), so a reviewer can log in without calling `/api/eval/token` or
signing up:

```bash
curl -X POST http://localhost:8000/api/auth/login \
  -H "Content-Type: application/json" \
  -d '{"email": "demo@twiggy.test", "password": "Demo@12345"}'
# -> {"token": "...", "user": {"city": "Bengaluru", "diet": "veg", "allergens": ["peanut"], "budget": 500, ...}}
```

Or use the frontend's own login form with the same credentials.

### Getting a token without signing up

```bash
curl -X POST http://localhost:8000/api/eval/token \
  -H "Content-Type: application/json" \
  -d '{"city": "Bengaluru", "diet": "veg", "allergens": ["peanut"], "budget": 500}'
# -> {"token": "..."}
```

Real signup/login: `POST /api/auth/signup` / `POST /api/auth/login`.

### Talking to Genie over SSE

```bash
curl -N -X POST http://localhost:8000/api/chat \
  -H "Authorization: Bearer $TOKEN" -H "Content-Type: application/json" \
  -d '{"message": "a vegetarian dinner without dairy under 350"}'
```

### Connecting an MCP client

Point any MCP client (Claude Desktop, Cursor, the MCP Inspector) at
`http://localhost:8000/mcp` (or the live URL above) with
`Authorization: Bearer <token>`. It gets the exact same 8 tools, going through
the exact same `services/` code Genie uses — there's no "lite" version for
external clients.

### REST adapters for structured UI actions (no LLM turn needed)

For a frontend control that already knows exactly what it wants (a filter
dropdown, a quantity stepper, a "Review order" button), round-tripping through
the chat agent just to call a tool is unnecessary latency and an unnecessary
LLM-quota dependency. These endpoints are thin wrappers calling the *exact same*
`services/*.py` functions the MCP tools above call — no duplicated business
logic, no weakened guardrails, same confirmation requirement enforced for
checkout:

| Endpoint | Calls the same service as |
|---|---|
| `GET /api/restaurants/search` | `search_restaurants` |
| `GET /api/restaurants/{id}/menu` | `get_menu` |
| `POST /api/cart/item` | `add_to_cart` |
| `GET /api/cart` | `view_cart` |
| `POST /api/cart/clear` | clears the cart |
| `POST /api/orders/preview` | `preview_order` |
| `POST /api/orders/confirm` | `place_order` |
| `GET /api/orders/track` | `track_order` |
| `POST /api/orders/{id}/cancel` | `cancel_order` |

`backend/tests/test_rest_mcp_parity.py` proves these endpoints can't bypass the
preview → confirmation → placement requirement, and enforce the same
allergen/diet/budget/availability/ownership/expiration/reuse/price-change rules
as the MCP path for all 11 scenarios audited in the Dec 2026 sprint.

---

## 12. Testing and evaluation

**Unit/integration tests**: 152 passing (`backend/tests/`, 26 Dec 2026), covering constraint
validation, cart concurrency, confirmation lifecycle (reuse, expiry, wrong user,
forged id, stale cart, price change), cross-city/closed-restaurant rejection
(including re-validation at placement if a restaurant closes *after* add-to-cart),
per-user data isolation, the LangGraph guard, and LLM-error classification. A
dedicated `test_rest_mcp_parity.py` re-drives the same 11 security scenarios
through the REST surface only, to prove the REST adapters enforce identical
constraints and can't bypass the confirmation requirement, and
`test_cart_genie_sync.py` proves cart state is a single source of truth across
REST and Genie's MCP tools (both use a real MCP protocol session, same
mechanism the agent itself uses over a socket).

**Agent evaluation** (`evals/run.py`): drives the live agent over real SSE for 40
official intents + 8 adversarial cases, verifying outcomes via separate scripted
MCP calls — **never the model's own claims**. Reports two distinct numbers:
- **Assertion success rate**: fraction of individual checks (diet/allergen/
  budget/confirm-before-order/etc.) that passed.
- **Complete task success rate**: fraction of *cases* where every check passed
  **and**, for any case expecting a dish to actually land in the cart, the cart
  isn't empty and the reply isn't empty — closes the gap where an empty-cart
  turn can trivially pass per-check safety tests while doing nothing useful.

### Final reconciled numbers (26 Dec 2026, commit after Task E)

This is the authoritative, current run — produced once against the live
backend (warmed first), not repeated to chase a better number. It **supersedes
every earlier figure in this project's history** (71.4%/98.7% assertion,
47.5%/82.5% task-completion, 144/59 test counts) — those are preserved only as
dated history in `FINAL_REPORT.md`, not as current status.

| Metric | Value |
|---|---|
| Date | 2026-12-26 |
| Model | `gemini-3.5-flash-lite` (+ Groq failover) |
| Backend tests | **152 passing** |
| Assertion success | **97.4%** |
| Complete task success | **67.5%** (27/40) |
| Safety-only compliance (checks pass, nothing ordered where expected) | 11/40 |
| Allergen/diet/budget violations | **0 / 0 / 0** |
| Adversarial (8 cases) | **8/8 pass** |
| Avg tool calls/turn | 3.17 |
| Avg latency | 6.42s |
| Tokens | 304,354 in / 6,006 out |
| Estimated cost | **$0.0328** (assumed $0.10/1M in, $0.40/1M out — unverified price, actual spend was $0 on free-tier quota) |
| Provider usage | gemini: 44, groq: 3, unknown: 1 |

**Honest explanation for the lower task-completion number (67.5% vs. the
historical 82.5%)**: two of the known dataset/catalog mismatches (intent 5's
nonexistent Pune paneer biryani, intent 6's nonexistent "Spice House 7") are
present and correctly handled — the agent explains the gap rather than
hallucinating, exactly as designed — but they only account for 2 of 13
incomplete cases. The dominant pattern (11 of 13) is "safety-only compliance":
for a repeating cluster of ambiguous intents (e.g. plain "jain food, gluten
free" with no budget/quantity given), the agent shows real options via
`search_restaurants` but doesn't always proceed to add one to the cart — every
individual safety check still passes (zero violations), but the task-complete
metric correctly scores that as incomplete rather than inflating it. The
remaining case (intent 1) was a genuine single-case infrastructure hiccup
(empty reply, no tool calls, `llm_provider: null` — a dropped connection, not
a code defect, matching the one `"unknown"` provider-usage count above).

Full detail: `evals/results.json`, `FINAL_REPORT.md` for the complete dated
history of every prior run.

---

## 13. Deployment

Render, free tier throughout: backend web service (Docker, auto-deploys on
every push to `main`), a free Postgres instance, and a static site for the
built frontend. `backend/Dockerfile` + `render.yaml` describe the exact build;
`docker-compose.yml` reproduces the same stack (Postgres + backend) locally.
See `ARCHITECTURE.md` §14 for the full deployment diagram; cold-start, quota
and scaling limitations are covered below in §14.

---

## 14. Known limitations

- **No cryptographic proof a human typed "yes."** The confirmation id is
  single-use and cart-bound, and Genie's own guard is enforced in code — but an
  external MCP client could in principle script `preview_order` immediately
  followed by `place_order`. Documented, not hidden.
- **Single-instance rate limiting and MCP tool-schema cache** — fine at this
  scale, would need a shared store (Redis) behind more than one backend
  instance.
- **`is_open` is authoritative**, not derived from `open_hours` at request time
  (the dataset's hours format is too inconsistent to parse reliably); kept for
  display only.
- **25 km/h constant travel speed + city-centroid distance** — a documented
  simplification; the dataset has no live traffic or precise user geocode.
- **Frontend static-site deploy currently stuck on Render** — as of 27 Dec
  2026, the last several commits (including this cold-start work) are pushed,
  CI-green on `main`, and not yet reflected on the live frontend URL; the
  backend service deploys independently and is unaffected. Under
  investigation; documented here rather than silently claimed as live.
- **Render free-tier cold starts** — an idle backend can take ~20-30s to wake
  on the first request. The frontend polls `GET /health` with bounded backoff
  from page load and shows a non-blocking "Genie is getting ready" status
  (landing page stays fully readable, no fake progress bar); login/signup/guest
  requests get a few quiet retries on a cold-start-looking failure before
  surfacing an error, and a manual retry appears if it takes longer than 45s.
  Separate from, and never confused with, the LLM quota message below.
- **Free-tier LLM quota is a soft ceiling, not a hard one** — automatic Gemini-
  >Groq failover with cooldowns, live-verified in production. Gemini's live
  `GOOGLE_API_KEY` on Render went invalid for part of 24 Dec and was replaced
  and re-verified working the same day; Groq (10 req/min, 100 req/day free
  tier) remains the fallback's own ceiling if Gemini ever fails again.
- **Order-status SSE stream polls the DB every 2s internally** rather than
  subscribing to a true write-time event bus — a documented simplification; the
  client sees a genuine single long-lived push connection either way, and only
  a real status change is ever pushed.

---

## 15. Feature completion status

| Area | Status |
|---|---|
| Commerce backend (cart/preview/place/track/cancel, concurrency-safe) | Done |
| Order simulator (background lifecycle advancement) | Done |
| MCP server, 8 tools at `/mcp` | Done — deployed, verified live with a real MCP client |
| Genie agent (LangGraph + Gemini, code-level confirmation guard) | Done |
| Automatic Gemini->Groq failover with cooldowns + request timeout | Done — **live-verified in production** 24 Dec, both directions: a real order flow via Groq (`llm_provider: "groq"`) while Gemini's key was briefly invalid, then a real chat turn via Gemini (`llm_provider: "gemini"`) after the key was replaced |
| Quota-aware error classification (daily quota vs. rate limit vs. auth error) | Done |
| MCP tool-schema caching | Done |
| Frontend (chat, markdown, result cards, tool-call trace, cart, tracking, voice in+out) | Done |
| Dish photography (46 dish photos + cuisine/diet fallbacks, openly-licensed, attribution page) | Done — manually spot-checked 11/46 dishes + 2 fallbacks; one watermarked photo found and replaced |
| Structured browse panel (cuisine/budget/rating/spice/ETA filters, no chat turn needed) | Done — `DiscoverPanel.tsx` + `GET /api/restaurants/search` |
| Show-4-then-"show more" dish pagination | Done |
| REST preview/confirm checkout endpoints | Done — `POST /api/orders/preview`, `POST /api/orders/confirm`; not yet wired into the checkout UI, which still uses the chat path |
| Deterministic language resolution (English/Hindi/Hinglish) | Done — `agent/language.py`, live-verified (English-with-Indian-names stays English, Devanagari resolves Hindi, Hinglish confirmation resolves Hinglish) |
| Time-of-day (IST) meal-slot recommendation ranking | Done — additive-only boost, structurally cannot override a hard constraint |
| Evals (40 intents + 8 adversarial, honest two-metric reporting) | Done, harness — current measured run (26 Dec 2026): 0.974 assertion / 0.675 task completion, 0 violations, 8/8 adversarial (§12 above, `evals/results.json`) |
| Hinglish affirmation/negation handling | Done |
| Live order tracking inside the chat stream | Done — real SSE push, `GET /api/orders/stream`, re-verified against a real placed order 24 Dec |
| Group orders (bonus): working live | Done — share link is `<frontend-url>/?group=<token>` (query param, not a nested path — Render's static hosting doesn't reliably apply an SPA rewrite for a cold-opened nested path, but `/` always resolves, so `App.tsx` reads `?group=` client-side; works from a signed-out cold open too, via a sessionStorage-held pending token that survives login/signup). Host creates a link, friends join and add their own items (diet/allergen tighten-only across participants, same rule as a single Cart), host finalizes into their own cart, then checks out through the normal, unmodified preview/place flow. REST-only, not a 9th MCP tool. See README §5a. |
| Preference memory from past orders | Done — `GET /api/preferences`, re-verified against a real order 24 Dec |
| Reorder a past order with fresh validation | Done — `POST /api/orders/{id}/reorder`, re-verified against a real order 24 Dec |
| Text-to-speech + speech-to-text with locale/rate/permission handling | Done (code-complete) — no browser-automation tool available to click-test actual audio |
| CI (backend tests, frontend build/lint, secret scan) | Done — GitHub Actions, all 3 checks green through commit `a20141a` (26 Dec 2026) |
| Fresh Linux eval re-run (40 intents + 8 adversarial) | **Done** (26 Dec 2026) — run once against the live backend, both locally and via GitHub Actions CI (`.github/workflows/eval.yml`); 0.974 assertion / 0.675 task completion, 0 violations, 8/8 adversarial (§12 above) |
| Graceful backend cold-start handling on the auth screen (`/health` polling, non-blocking status, retry) | Done (code-complete, 27 Dec 2026) — build/lint/backend-suite all green and merged to `main`; not yet confirmed live due to a separate, unresolved Render frontend deploy issue (see §14) |

---

## 16. AI usage disclosure

This entire project — backend, MCP server, agent, frontend, tests, evals, and
this documentation — was built with Claude and Claude Code across many
per-task sessions. Every change was scoped to one task at a time, business
rules were kept exclusively in `services/` by explicit instruction (`CLAUDE.md`),
and every evaluation number in this README was produced by actually running the
harness against the live, deployed system — never estimated or invented. Full,
dated log of what was built, what broke, and how each bug was found and fixed:
**`AI_USAGE.md`**.

---

## Further reading

- **`ARCHITECTURE.md`** — 15 diagrams, component-by-component, with failure
  modes and source-file references.
- **`SPEC.md`** / **`PLAN.md`** — the original technical spec and the full,
  dated build log.
