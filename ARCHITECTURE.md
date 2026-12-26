# ARCHITECTURE.md

Fifteen diagrams, each with: what it does, what data enters/leaves, why it's
required, how it talks to its neighbors, what happens if it fails, and the
source files that implement it. Every diagram describes code that actually
exists and runs — nothing here is a proposed or planned design.

---

## 1. High-level system architecture

```mermaid
flowchart TB
    subgraph Client
        FE["React + TS SPA"]
        MCPClient["External MCP client<br/>(Claude Desktop, Cursor, Inspector)"]
    end
    subgraph Backend["FastAPI backend (one process)"]
        REST["REST API"]
        Chat["/api/chat (SSE)"]
        MCP["/mcp (8 tools)"]
        Services["services/"]
        Sim["simulator background loop"]
    end
    DB[("PostgreSQL")]
    FE --> REST
    FE --> Chat
    MCPClient --> MCP
    Chat --> MCP
    REST --> Services
    MCP --> Services
    Services --> DB
    Sim --> DB
```

- **What it does**: one FastAPI process serves REST, SSE chat, and the MCP
  endpoint; all three funnel into one `services/` layer over one database.
- **Data in/out**: HTTP/JSON in from clients; SQL in/out of Postgres.
- **Why required**: CLAUDE.md invariant #1 — business rules live only in
  `services/`. A second entry point to the database would risk rule drift.
- **Communication**: all internal calls are plain Python function calls within
  one process — no network hop between `services/` and its callers.
- **Failure mode**: the whole process is a single point of failure at this
  scale (documented, not hidden — see §14). Render restarts the container on
  crash; in-flight requests are lost.
- **Source**: `backend/app/main.py` wires the three routers plus the MCP route
  into one `FastAPI` app.
- **Dec 2026 update**: the REST surface now also covers `search_restaurants`
  and `get_menu` (`GET /api/restaurants/search`, `GET /api/restaurants/{id}/menu`)
  and `preview_order`/`place_order` (`POST /api/orders/preview`,
  `POST /api/orders/confirm`), so every one of the 8 MCP tools now has a thin
  REST equivalent calling the identical `services/` function — a structured UI
  control (filter dropdown, quantity stepper, checkout button) never needs an
  LLM turn just to call a tool it already knows the arguments for. See
  `backend/tests/test_rest_mcp_parity.py` for the proof these two adapters
  enforce identical guardrails.

---

## 2. Component-level architecture

```mermaid
flowchart LR
    subgraph api["api/"]
        auth[auth.py]
        chat[chat.py]
        orders_api[orders.py]
        dev[dev.py]
    end
    subgraph agent["agent/"]
        graph[graph.py]
        guard[guard.py]
        llm[llm.py]
        mcpc[mcp_client.py]
        state[state.py]
    end
    subgraph mcp["mcp/"]
        server[server.py]
        context[context.py]
    end
    subgraph services["services/"]
        cart[cart.py]
        orders_svc[orders.py]
        search[search.py]
        constraints[constraints.py]
        audit[audit.py]
    end
    subgraph core["core/"]
        config[config.py]
        db[db.py]
        security[security.py]
        errors[errors.py]
    end
    subgraph sim["simulator/"]
        engine[engine.py]
    end

    chat --> graph
    graph --> guard
    graph --> llm
    graph --> mcpc
    graph --> state
    mcpc -->|"HTTP + MCP session"| server
    server --> context
    server --> cart
    server --> orders_svc
    server --> search
    auth --> security
    auth --> constraints
    orders_api --> orders_svc
    cart --> constraints
    cart --> audit
    orders_svc --> constraints
    orders_svc --> audit
    orders_svc --> sim
    search --> constraints
    api --> core
    services --> core
```

- **What it does**: shows every package and which other packages it imports.
- **Why required**: makes the "thin adapter" rule visible — `api/`, `mcp/`,
  and `agent/` all terminate in `services/`, never in each other's internals.
- **Failure mode**: if a future change made `agent/graph.py` import
  `services/` directly, it would bypass the MCP server entirely and break the
  "Genie is just another MCP client" guarantee this project is built around —
  there is no code path for that today.
- **Source**: every file named above.

---

## 3. LangGraph agent workflow

```mermaid
stateDiagram-v2
    [*] --> agent
    agent --> tools: AIMessage has tool_calls
    agent --> [*]: AIMessage has no tool_calls
    tools --> agent: always, even over tool-call budget
```

- **What it does**: `agent_node` calls the LLM (tools bound, unless the
  per-turn tool-call budget is spent); `tools_node` executes any tool calls
  through the guard + real MCP client, then always routes back to `agent` for
  one more turn.
- **Data in/out**: in — `AgentState` (messages, token, counters, confirmation
  flags); out — updated state with new messages appended.
- **Why required**: a single-step LLM call can't both call a tool *and* react
  to its result in one shot; the loop is what lets the agent search, then
  decide, then call `add_to_cart`, then preview, across multiple LLM calls in
  one user turn.
- **How it fails**: if the LLM is unreachable (`llm.py: classify_llm_error`),
  the exception propagates up to `chat.py`'s `except Exception`, which emits a
  classified, honest fallback message instead of silence.
- **Source**: `backend/app/agent/graph.py` (`agent_node`, `tools_node`,
  `_route_after_agent`, `_route_after_tools`, `build_graph`).

---

## 4. MCP host-client-server communication

```mermaid
sequenceDiagram
    participant Host as Host (Genie's graph.py, or an external MCP client)
    participant Client as MCP Client (mcp_client.py, or the external tool's own)
    participant Server as MCP Server (/mcp, server.py)
    participant Svc as services/

    Host->>Client: list_tool_schemas(token) / call_tool(token, name, args)
    Client->>Server: HTTP POST /mcp (Streamable HTTP, JSON-RPC, Bearer token)
    Server->>Server: _BearerAuthASGI verifies JWT, sets current_user_id
    Server->>Svc: the matching service function
    Svc-->>Server: dict (or raises ServiceError)
    Server-->>Client: ToolResult {ok, data|error} (JSON-RPC response)
    Client-->>Host: parsed result
```

- **What it does**: the "host" (an application, like Genie or Claude Desktop)
  owns a "client" that speaks MCP's JSON-RPC-over-Streamable-HTTP protocol to
  the "server" (this project's `/mcp`).
- **Why required**: this is MCP's own three-role model — it's what lets one
  server implementation serve both Genie and any unrelated MCP client
  identically.
- **Failure mode**: a missing/expired/invalid bearer token gets a 401 *before*
  the request reaches any tool (`_BearerAuthASGI`); a tool-level failure comes
  back as `{ok: false, error: {code, message}}`, never a raw 500.
- **Source**: `backend/app/mcp/server.py` (`_BearerAuthASGI`, `build_server`,
  `build_mcp_route`), `backend/app/agent/mcp_client.py` (the host-side client
  Genie uses).

---

## 5. Complete natural-language ordering sequence

```mermaid
sequenceDiagram
    participant U as User
    participant FE as Frontend
    participant Chat as /api/chat
    participant G as graph.py
    participant LLM as Gemini
    participant MCP as /mcp
    participant Svc as services/
    participant DB as Postgres

    U->>FE: "chicken biryani for two, under 600"
    FE->>Chat: POST /api/chat (SSE)
    Chat->>G: astream_events
    G->>LLM: turn 1
    LLM-->>G: tool_call search_restaurants
    G->>MCP: search_restaurants(...)
    MCP->>Svc: search.py
    Svc->>DB: SELECT
    DB-->>Svc: rows
    Svc-->>MCP: restaurants+dishes json
    MCP-->>G: ToolResult
    G->>LLM: turn 2 (tool result in history)
    LLM-->>G: tool_call add_to_cart x2 (qty=2)
    G->>MCP: add_to_cart(...)
    MCP->>Svc: cart.py (validates diet/allergen/budget/city/open)
    Svc->>DB: INSERT/UPDATE cart_items, bump cart.version
    DB-->>Svc: ok
    Svc-->>MCP: cart snapshot
    MCP-->>G: ToolResult
    G->>LLM: turn 3
    LLM-->>G: tool_call preview_order
    G->>MCP: preview_order()
    MCP->>Svc: orders.py (re-validates everything, mints confirmation)
    Svc->>DB: INSERT confirmations
    DB-->>Svc: ok
    Svc-->>MCP: {confirmation_id, total, expires_at}
    MCP-->>G: ToolResult
    G->>LLM: turn 4
    LLM-->>G: final text: "total is ₹X, confirm?"
    G-->>Chat: streamed tokens
    Chat-->>FE: event: token..., cart, done
    FE-->>U: renders reply + dish cards + cart panel
    U->>FE: "yes place it"
    FE->>Chat: POST /api/chat
    Chat->>G: guard.allow_place_order() checks awaiting_confirmation + strict "yes"
    G->>MCP: place_order(confirmation_id)
    MCP->>Svc: orders.py place_order (locks cart, then confirmation; re-validates all; re-checks price)
    Svc->>DB: INSERT order, UPDATE cart.status='ordered', confirmation.used_at
    DB-->>Svc: ok
    Svc-->>MCP: {order_id, status, total}
    MCP-->>G: ToolResult
    G->>LLM: final turn
    LLM-->>G: "order placed, ETA ~35 min"
    G-->>FE: streamed + done
```

- **Source files touched, top to bottom**: `api/chat.py`, `agent/graph.py`,
  `agent/llm.py`, `agent/mcp_client.py`, `mcp/server.py`, `services/search.py`,
  `services/cart.py`, `services/orders.py`, `agent/guard.py`.

---

## 6. Database ER diagram

```mermaid
erDiagram
    USERS ||--o{ CARTS : "has"
    USERS ||--o{ ORDERS : "places"
    USERS ||--o{ CONFIRMATIONS : "owns"
    RESTAURANTS ||--o{ DISHES : "serves"
    RESTAURANTS ||--o{ CARTS : "is cart's restaurant"
    RESTAURANTS ||--o{ ORDERS : "fulfills"
    CARTS ||--o{ CART_ITEMS : "contains"
    CARTS ||--o| CONFIRMATIONS : "previewed as"
    CARTS ||--o| ORDERS : "becomes (unique)"
    DISHES ||--o{ CART_ITEMS : "referenced by"
    DISHES ||--o{ ORDER_ITEMS : "referenced by"
    CONFIRMATIONS ||--o| ORDERS : "authorizes (unique)"
    ORDERS ||--o{ ORDER_ITEMS : "contains"
    ORDERS ||--o{ ORDER_EVENTS : "lifecycle trail"
    USERS ||--o{ CONVERSATIONS : "chats in"

    USERS {
        string id PK
        string email UK
        string password_hash "nullable: eval users"
        string city
        string diet
        json allergens
        int default_budget
    }
    RESTAURANTS {
        string id PK "R001.."
        string city
        string cuisine
        bool is_open
        string description_raw "never returned by any API"
        bool injection_flag
    }
    DISHES {
        string id PK "D0001.."
        string restaurant_id FK
        string veg_type
        bool jain_friendly
        json allergens
        int price
    }
    CARTS {
        string id PK
        string user_id FK
        string restaurant_id FK "nullable"
        string status "open|ordered"
        int version
        int max_total "nullable, persisted constraint"
        json extra_allergens "persisted, tighten-only"
    }
    CART_ITEMS {
        string cart_id PK_FK
        string dish_id PK_FK
        int quantity
    }
    CONFIRMATIONS {
        string id PK
        string token_hash UK "sha256 of the secret id"
        string user_id FK
        string cart_id FK
        int cart_version
        string payload_hash
        int total
        datetime expires_at
        datetime used_at "nullable, single-use"
    }
    ORDERS {
        string id PK
        string user_id FK
        string cart_id FK UK "duplicate guard"
        string confirmation_id FK UK "duplicate guard"
        string status
        datetime next_transition_at
    }
    ORDER_ITEMS {
        string order_id PK_FK
        string dish_id PK_FK
        int quantity
        int unit_price
    }
    ORDER_EVENTS {
        int id PK
        string order_id FK
        string status
        datetime at
    }
    CONVERSATIONS {
        string id PK
        string user_id FK
        json state_json
    }
```

- **Why required**: two `UNIQUE` constraints here are load-bearing, not
  decorative — `orders.cart_id` and `orders.confirmation_id` are each unique,
  so even if application logic somehow tried to place the same cart or
  confirmation twice, the database itself refuses the second `INSERT`. A
  partial unique index (`ix_one_open_cart_unique` on `carts(user_id) WHERE
  status='open'`) does the same for "one open cart per user."
- **Failure mode**: a race that application logic failed to catch surfaces as
  an `IntegrityError` at the DB level — `cart.py`'s `get_or_create_cart` is the
  one place that explicitly catches and recovers from this.
- **Source**: `backend/app/models.py`.

---

## 7. Authentication and JWT flow

```mermaid
sequenceDiagram
    participant U as Client
    participant Auth as /api/auth/login
    participant Sec as core/security.py
    participant DB as users table
    participant Any as Any authenticated endpoint

    U->>Auth: POST {email, password}
    Auth->>DB: SELECT user by email
    DB-->>Auth: row (or none)
    Auth->>Sec: verify_password(pw, user.password_hash)
    Sec-->>Auth: True/False
    alt valid
        Auth->>Sec: make_token(user.id, hours)
        Sec-->>Auth: JWT (HS256, sub/iss/aud/exp/jti)
        Auth-->>U: {token, user}
    else invalid
        Auth-->>U: 401 "Invalid credentials" (same message either way -- no user enumeration)
    end
    U->>Any: request with Authorization: Bearer <token>
    Any->>Sec: decode_token(token)
    Sec-->>Any: user_id (or None if invalid/expired/wrong iss/aud)
    Any->>DB: load User by id
```

- **Why required**: stateless auth means no server-side session store to
  manage or lose; `iss`/`aud` pinning plus `require: [exp, sub, iss, aud]`
  means a token minted for a different purpose (or missing an expiry) is
  rejected outright, not silently accepted.
- **Failure mode**: any `jwt.PyJWTError` (bad signature, expired, wrong
  issuer/audience, malformed) returns `None` from `decode_token` uniformly —
  the caller always gets a clean 401, never a stack trace.
- **Source**: `backend/app/core/security.py`, `backend/app/api/deps.py`
  (REST), `backend/app/mcp/server.py::_BearerAuthASGI` (MCP).

---

## 8. Constraint validation pipeline

```mermaid
flowchart LR
    Profile["User profile\n(diet, allergens, default_budget)"]
    CartPersisted["Cart-persisted constraints\n(required_diet, extra_allergens,\nmax_total, max_eta_min)"]
    Request["This request's explicit args\n(diet=, exclude_allergens=, max_total=)"]
    Effective["constraints.effective()\ntighten-only merge"]
    Check["dish_violations() / diet_ok()\nper dish"]
    Reject["ServiceError(code, message)"]
    Accept["proceed"]

    Profile --> Effective
    CartPersisted --> Effective
    Request --> Effective
    Effective --> Check
    Check -- violation --> Reject
    Check -- clean --> Accept
```

- **What it does**: every add-to-cart, search, preview, and placement call
  computes one `Constraints` object the same way, from three sources merged
  with `stricter_diet`/set-union (diet and allergens can only tighten) and
  most-recent-wins (budget/ETA).
- **Why required in code, not a prompt**: a prompt instruction is advisory —
  an LLM can misread, forget, or be talked out of it. `dish_violations()` is a
  pure function with unit tests; there is no way for a conversation to make it
  return a different answer for the same dish and the same effective
  constraints.
- **Failure mode**: the first violation found raises `ServiceError` immediately
  (diet, then allergen, then budget, then ETA, in that check order) — nothing
  partially applies.
- **Source**: `backend/app/services/constraints.py` (`effective`, `diet_ok`,
  `dish_violations`), called from `cart.py`, `orders.py`, `search.py`.

---

## 9. Order confirmation and human-in-the-loop workflow

```mermaid
flowchart TB
    A["Cart has items"] --> B["preview_order()"]
    B --> C{"_revalidate passes?"}
    C -- no --> X1["ServiceError, audit log"]
    C -- yes --> D["mint token, hash it,\nstore Confirmation row\n(cart_id, cart_version, payload_hash,\ntotal, expires_at = now+10min)"]
    D --> E["return confirmation_id (plaintext) to caller"]
    E --> F{"Genie's guard:\nawaiting_confirmation AND\nstrict unhedged 'yes' AND\n(high-value ack if needed)"}
    F -- no --> X2["tool_guard blocks the call\n-- never reaches MCP"]
    F -- yes --> G["place_order(confirmation_id)"]
    G --> H{"hash matches a stored row?\nright user? not used? not expired?\ncart still open at same version?\npayload hash matches?"}
    H -- no --> X3["reject + rollback + audit"]
    H -- yes --> I["re-run every guardrail again\n(open, city, diet, allergen, budget, ETA)"]
    I --> J{"recomputed total == conf.total?"}
    J -- no --> X4["PRICE_CHANGED"]
    J -- yes --> K{"high-value? acknowledge_high_value=true?"}
    K -- no --> X5["HIGH_VALUE_NO_ACK"]
    K -- yes --> L["create Order, mark confirmation used,\nclose cart -- all in one commit"]
```

- **Why required**: this is the single mechanism standing between an LLM and
  real money. Every arrow into an `X` box is a place a bug or an attack would
  need to get through, and each one has a dedicated regression test (see
  `backend/tests/test_cart_orders.py`).
- **Failure mode**: any rejection calls `db.rollback()` *before* writing to
  `audit_log` in a separate session — so the audit trail survives even though
  the attempted order does not.
- **Source**: `backend/app/services/orders.py` (`preview_order`,
  `place_order`, `_revalidate`), `backend/app/agent/guard.py`
  (`allow_place_order`).

---

## 10. Concurrent order placement and duplicate prevention

```mermaid
flowchart TB
    subgraph T1["Transaction A"]
        A1["SELECT cart FOR UPDATE"]
        A2["SELECT confirmation FOR UPDATE"]
        A3["validate, create Order, commit"]
    end
    subgraph T2["Transaction B (same cart, concurrent)"]
        B1["SELECT cart FOR UPDATE -- blocks until A commits"]
    end
    A1 --> A2 --> A3
    A3 -.->|"A's lock released"| B1
    B1 --> B2{"cart.version still matches\nB's confirmation?"}
    B2 -- no, A already moved it --> B3["CONF_STALE_CART"]
```

- **What it does**: `place_order` locks the cart row, then the confirmation
  row, in that fixed order, every time — so two concurrent placement attempts
  on the same cart can never both succeed, and the fixed lock order means two
  concurrent placements on *different* carts can never deadlock each other.
- **Duplicate guard, belt-and-suspenders**: even if a race somehow got past the
  row lock, `orders.cart_id` and `orders.confirmation_id` are both `UNIQUE` at
  the database level — a second `INSERT` for the same cart or confirmation is
  rejected by Postgres itself, not just application logic.
- **Cart creation race** (a *different* race — two concurrent first-time
  `add_to_cart` calls for the same user): `get_or_create_cart` catches the
  `IntegrityError` from the partial unique index and re-queries, rather than
  trusting its own read.
- **Failure mode**: under SQLite (tests), `.with_for_update()` is a harmless
  no-op — SQLite's own whole-database write lock serializes writes anyway; the
  row-lock behavior is only meaningfully exercised under Postgres. A genuine
  multi-thread concurrency test was attempted in the Dec 2026 sprint and
  removed after it crashed the test harness itself: `conftest.py`'s
  `StaticPool` hands every session the *same single* SQLite connection, so
  real parallel threads corrupt that one shared connection rather than
  exercising row locks the way separate Postgres connections would. This
  guarantee is implemented and structurally reasoned about here, but not
  independently verified under genuine concurrent load in this repo's test
  suite — that would require a real multi-connection Postgres test or a live
  staging load test.
- **Source**: `backend/app/services/orders.py::place_order`,
  `backend/app/services/cart.py::get_or_create_cart`, the `UNIQUE` columns on
  `Order` in `backend/app/models.py`.

---

## 11. Order lifecycle state machine

```mermaid
stateDiagram-v2
    [*] --> PLACED
    PLACED --> ACCEPTED: +2 sim-min
    ACCEPTED --> PREPARING: +3 sim-min
    PREPARING --> OUT_FOR_DELIVERY: +5 sim-min
    OUT_FOR_DELIVERY --> DELIVERED: +6 sim-min
    PLACED --> CANCELLED: user cancels
    ACCEPTED --> CANCELLED: user cancels
    PREPARING --> CANCELLED: user cancels
    DELIVERED --> [*]
    CANCELLED --> [*]
```

- **What it does**: a background `asyncio` loop (`run_background_loop`) polls
  every `sim_tick_seconds` for orders whose `next_transition_at` has passed and
  advances them one stage, writing an `OrderEvent` each time.
- **Why required**: `track_order` needs *something* real to report; simulating
  the stage timings (rather than a live courier integration, which doesn't
  exist for this dataset) keeps the whole delivery lifecycle demoable without
  external dependencies, while `SIM_SPEED` lets a demo compress real minutes
  into seconds.
- **Failure mode**: each advance is one locked transaction
  (`advance_one`/`advance_due_orders` use `.with_for_update()`) — a crash
  mid-tick just means that order's next advance is retried on the next tick,
  never double-advanced.
- **Source**: `backend/app/simulator/engine.py`.

---

## 12. SSE streaming architecture

```mermaid
flowchart TB
    Client["Browser fetch() with a ReadableStream reader"]
    HTTP["StreamingResponse\n(text/event-stream)"]
    Gen["gen() async generator"]
    Queue["asyncio.Queue"]
    Produce["produce() -- an independent asyncio.Task,\nNOT nested inside Starlette's own task group"]
    Graph["graph.astream_events()"]

    Client <-->|"chunked HTTP"| HTTP
    HTTP --> Gen
    Gen -->|"await queue.get()"| Queue
    Produce -->|"await queue.put(sse_event)"| Queue
    Produce --> Graph
```

- **Why SSE, not WebSocket**: the chat is one-directional (server streams
  tokens/tool-events to the client; the client's next message is just a new
  POST) — SSE rides on plain HTTP, needs no upgrade handshake or separate
  protocol handling, and `EventSource`-style framing (`event: X\ndata:
  Y\n\n`) is trivial to parse by hand on the frontend (`frontend/src/api.ts::
  streamChat`). WebSocket would add bidirectional-channel complexity this
  project's traffic pattern doesn't need.
- **Why a separate `asyncio.Task`, not an inline generator**: the real,
  previously-shipped bug this fixes — the MCP client (`mcp_client.py`) opens
  its own `anyio` task group per call; nesting that *inside* Starlette's own
  `StreamingResponse` task group raced against Starlette's disconnect-watcher
  task and crashed every single turn with an opaque "unhandled errors in a
  TaskGroup." Decoupling `produce()` onto its own top-level task, feeding a
  plain `asyncio.Queue` that `gen()` drains, fixed it.
- **Failure mode**: if `produce()` raises, the `except Exception` block in
  `chat.py` pushes a classified fallback `token` event and an `error` event
  before `None` (end-of-stream) — the client never just hangs or sees a raw
  disconnect.
- **Source**: `backend/app/api/chat.py` (`produce`, `gen`, `chat`),
  `frontend/src/api.ts::streamChat`.

---

## 13. LLM provider fallback and quota handling

```mermaid
flowchart TB
    Call["agent_node: for provider in failover_candidates()"]
    Call --> Try["asyncio.wait_for(llm.ainvoke(...), timeout)"]
    Try -->|success| OK["clear_cooldown(provider); reply used"]
    Try -->|TimeoutError| Cool1["mark_cooldown(provider); try next candidate"]
    Try -->|other exception| Classify["classify_llm_error(exc)"]
    Classify --> Daily["daily_quota"]
    Classify --> Rate["rate_limited"]
    Classify --> Auth["auth_error\n(401/403, or 'API key not valid'\nat any status code)"]
    Classify --> Other["other\n(generic/malformed request)"]
    Daily --> Elig["is_failover_eligible = True"]
    Rate --> Elig
    Auth --> Elig
    Other --> NotElig["is_failover_eligible = False\n-> raise immediately, no failover"]
    Elig --> Cool2["mark_cooldown(provider); try next candidate"]
    Cool1 --> More{"more candidates?"}
    Cool2 --> More
    More -->|yes| Try
    More -->|no| AllFailed["raise AllProvidersFailedError"]

    Provider["build_llm(provider)"]
    Provider --> Gemini["ChatGoogleGenerativeAI (default primary)"]
    Provider --> Groq["ChatGroq (secondary, only if GROQ_API_KEY set)"]
```

- **Automatic failover, not a manual switch.** `LLM_PROVIDER=gemini` (default)
  tries Gemini, then Groq if configured; `LLM_PROVIDER=groq` forces Groq only
  (manual override, e.g. a standalone Groq-only eval run). `failover_candidates()`
  deprioritizes — never hard-excludes — a provider currently in cooldown, so a
  false-positive "both cooling down" state never leaves a turn with nothing to try.
- **Cooldowns** (`mark_cooldown`/`clear_cooldown`/`in_cooldown`): a fixed 30 min
  for `daily_quota` (a quota reset doesn't happen sooner), exponential backoff
  with jitter for everything else, so the very next turn doesn't immediately
  re-hammer a provider that just failed.
- **Revised 24 Dec 2026, after a live production outage**: `is_failover_eligible`
  originally excluded both a bare rate limit and any auth/config error from
  failover. A live incident (Gemini's own `GOOGLE_API_KEY` going invalid —
  `401`/`400` "API key not valid") showed that exclusion was too conservative for
  two *independently credentialed* providers: Groq's credential is wholly
  unaffected by Gemini's going bad. Both are now failover-eligible; the client's
  own `LLM_MAX_RETRIES` (2) is exhausted before this logic even runs, so there is
  nothing left to gain waiting on the same provider either way. Only a generic
  malformed-request error (e.g. a bad `temperature` value, which would fail
  identically on any provider) is still not eligible.
- **A real operational constraint found live, same day**: with Gemini's key
  broken, 100% of production traffic routes through Groq, whose free tier caps
  at **10 requests/minute** — low enough that `evals/run.py`'s default
  back-to-back case loop can exhaust it mid-run (a genuine `429` from Groq, not
  an agent defect). `evals/run.py --case-delay <seconds>` (default 0, opt-in)
  paces cases to stay under a low-RPM secondary provider for an honest full run;
  it changes nothing about scoring or assertions.
- **`GET /api/chat/provider_status`** (authenticated) reports each provider's
  configured/cooldown/failure-streak state for ops visibility — never a
  credential or the raw provider error text.
- **Source**: `backend/app/agent/llm.py` (`classify_llm_error`,
  `is_failover_eligible`, `failover_candidates`, cooldowns, `provider_status`),
  `backend/app/agent/graph.py` (`agent_node`'s failover loop), `evals/run.py`
  (`ProviderQuotaExhausted`, `--case-delay`).

---

## 13a. Language resolution and voice (24 Dec 2026)

`backend/app/agent/language.py` is pure, deterministic code — never prompt
guesswork — that picks English/Hindi/Hinglish each turn: Devanagari script or a
closed set of Hindi/Hinglish function words (never a dish/city/restaurant
noun, so "Paneer Tikka from Hyderabad Biryani House" stays English), an
explicit "switch to X" phrase, an explicit frontend picker, or the previous
turn's language, in that priority order, defaulting to English with no
history. The result is pinned with its own `SystemMessage` in `agent_node` and
persisted on `AgentState.language` / `conversations.state_json`.

Voice (`VoiceButton.tsx`, `lib/speak.ts`, `lib/voicePrefs.ts`) is browser-native
only (`SpeechRecognition`/`SpeechSynthesis`, no new dependency): recognition
and synthesis locale follow the resolved language, mic-permission-denied and
unsupported-browser states surface inline, and voice/rate preferences persist
in `localStorage`. Recognized speech only ever lands in the text input box —
`preview_order`/confirmation is unchanged and cannot be bypassed by voice.

## 14. Deployment architecture

```mermaid
flowchart TB
    GH["GitHub main branch"]
    subgraph Render
        Build["Docker build\n(backend/Dockerfile)"]
        Web["Web service\n(twiggy-genie-backend)"]
        Static["Static site\n(twiggy-genie-frontend)"]
        PG[("Managed Postgres\n(twiggy-genie-db)")]
    end
    GH -- "push to main (autoDeployTrigger)" --> Build
    Build --> Web
    GH -- "push to main" --> Static
    Web <--> PG
    Static -- "HTTPS, VITE_API_BASE_URL" --> Web
```

- **What it does**: every push to `main` auto-redeploys both the backend
  (Docker build from `backend/Dockerfile`, build context = repo root so it can
  `COPY data /data`) and the frontend static site; `render.yaml` documents the
  backend service + database, created in practice via Render's REST API.
- **Why Render free tier**: no budget for paid infrastructure on a competition
  project; the trade-off is an idle-sleep cold start (~30s) on the backend and
  the Postgres free tier's own storage/connection caps.
- **Failure mode**: a failed build leaves the previous deploy live (Render
  doesn't cut over until the new build succeeds) — verified in practice by
  comparing the served JS bundle's content hash to the local build's hash
  after each deploy.
- **Source**: `render.yaml`, `backend/Dockerfile`, `docker-compose.yml` (local
  parity).

---

## 15. Evaluation pipeline

```mermaid
flowchart TB
    Intents["data/intents.json\n(40 official intents)"]
    Adversarial["evals/adversarial.json\n(8 cases)"]
    Runner["evals/run.py"]
    Live["Live /api/chat\n(real SSE, real Gemini/Groq call)"]
    Verify["Separate scripted MCP calls\n(view_cart, get_menu, track_order)\n-- never the model's own claims"]
    Results["evals/results.json"]
    Abort["ProviderQuotaExhausted\n-> abort, no misleading results written"]

    Intents --> Runner
    Adversarial --> Runner
    Runner --> Live
    Live -->|"error.kind == daily_quota"| Abort
    Live --> Verify
    Verify --> Results
```

- **What it does**: for each case, sends the real text to the real deployed
  agent, then independently re-fetches the cart/menu/order state over MCP to
  check diet/allergen/budget/confirmation correctness — the harness never
  trusts the agent's own narration of what it did.
- **Two distinct metrics** (see README §12): **assertion success** (per-check)
  and **complete task success** (per-case, requiring real action where one was
  expected — closes the "empty cart trivially passes" loophole).
- **Failure mode**: if the live backend's LLM provider reports a daily-quota
  exhaustion mid-run, the harness raises `ProviderQuotaExhausted` and **stops
  immediately** rather than recording the rest of the cases as ordinary
  failures, which would misrepresent the agent as broken when the real cause
  is an exhausted external quota.
- **Source**: `evals/run.py`, `data/intents.json`, `evals/adversarial.json`,
  `evals/results.json`.
- **Latest measured run (26 Dec 2026, authoritative — see README §12 for full
  reconciliation)**: 0.974 assertion success, 0.675 (27/40) complete task
  success, 0 allergen/diet/budget violations, 8/8 adversarial, 3.17 avg tool
  calls/turn, 6.42s avg latency, 304,354 in / 6,006 out tokens, $0.0328
  estimated cost (free-tier, unverified price assumption — see `evals/run.py`'s
  `ASSUMED_PRICE_PER_1M_*_USD` constants).

---

## Trade-offs and assumptions (carried over, verified against current code)

- **No RAG, no vector DB, no multi-agent.** The catalog is small and fully
  structured, so a constraint engine over SQL beats embedding search on cost,
  latency, and the "never invent a dish/price" rule — a hard filter can't
  hallucinate; a retrieved-and-paraphrased snippet can.
- **Single LangGraph agent, not a multi-agent pipeline.** Splitting into
  planner/executor agents would add inter-agent trust problems without
  removing the real risk (an LLM calling `place_order` too eagerly), since
  that risk is closed in code (`guard.py`) regardless of how many agents sit
  in front of it.
- **LLM provider is swappable (Gemini default, Groq fallback), behind one
  factory function.** Chosen because a demo project with no paid-service
  budget can burn through a 500/day free tier on a single bad eval run; Groq's
  free tier is a second, independent quota to fall back on.
- **429 errors are classified before being surfaced, not just retried
  blindly.** A daily-quota cap will not recover by retrying inside the same
  request.
- **MCP tool schemas are cached process-wide.** The 8 tools are fixed by
  CLAUDE.md invariant #2 and never change at runtime, so re-opening a full MCP
  session just to re-read the same list on every LLM round-trip was pure
  overhead.
- **25 km/h constant travel speed + city centroid for distance.** A known
  simplification — real traffic varies by city, time of day, and route.
- **`restaurants.is_open` is authoritative**, not computed from `open_hours`
  at request time — the dataset's hours format is inconsistent enough across
  rows that deriving "is it open right now" reliably was riskier than trusting
  the organizer's own flag.
- **Single open cart per restaurant per user**, not a multi-restaurant cart —
  keeps "preview matches exactly what gets placed" simple to guarantee.
- **Known, documented limit**: the backend cannot cryptographically prove a
  human typed "yes" — an external MCP client could in principle script
  `preview_order` immediately followed by `place_order` with a captured
  confirmation id. The confirmation id is single-use and bound to the exact
  cart contents/version, and Genie's own guard is enforced in code — but a
  different MCP client calling the two tools back-to-back is not mitigated
  beyond that.
