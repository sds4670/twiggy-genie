# Architecture

## Diagram

```
                    Genie UI (React+TS, SSE client)
                              |
                         SSE  v
FastAPI /api/*  <----------------------------  /api/chat (LangGraph agent, Gemini)
  auth, profile,                                       |
  eval/token,                                    MCP client (httpx + mcp SDK)
  orders/track,                                         |
  orders/cancel,                                        v
  dev/advance                              FastAPI /mcp (bearer auth, 8 tools)
        |                                                    |
        +---------------------> services/ <------------------+
                            (cart, orders, constraints,
                             confirmations, search)
                                     |
                                Postgres (SQLite in tests)
                                     ^
                         simulator/engine.py (asyncio background
                         loop, advances order status on a timer)

An external MCP client (Claude Desktop, Cursor, MCP Inspector) can also
point straight at /mcp with a bearer token -- it goes through the exact
same services/ code Genie and the REST API use.
```

Rule, enforced by code layout, not convention: `services/` is the only place a business
rule is written. `api/` (REST) and `mcp/server.py` are both thin — they parse input,
resolve the authenticated user, call a service function, and shape the output as
`{ok, data|error}`. `agent/graph.py` never talks to the database directly; it only calls
MCP tools over a real MCP client session, so the agent is provably using the same code
path as any other MCP client.

## Data model (Postgres; see `backend/app/models.py` for the exact columns)

- `users` — profile + diet/allergens/budget; `password_hash` is null for eval users.
- `restaurants` / `dishes` — seeded from the organizer dataset, ids kept (`R001..`,
  `D0001..`). `description_raw` is stored for audit only and never leaves `services/` —
  no API, MCP tool, or LLM prompt ever sees it. `injection_flag` marks the 8 rows whose
  description contains an obvious prompt-injection payload (flagged at seed time).
- `carts` / `cart_items` — one open cart per user (unique index on `user_id, status`).
  `extra_allergens` / `required_diet` / `max_total` / `max_eta_min` live **on the cart**,
  not just in the current message, so a constraint the user stated two turns ago still
  applies — and these fields can only be tightened (union of allergens, narrower diet),
  never loosened, by a later request. `version` increments on every mutation.
- `confirmations` — one row per `preview_order` call: hashed token, bound to
  `user_id, cart_id, cart_version, total, payload_hash`, 10-minute TTL, single-use
  (`used_at`). `place_order` re-validates every one of those fields inside the placement
  transaction, in a fixed lock order (cart row, then confirmation row) to avoid
  deadlocking against a concurrent cart edit.
- `orders` / `order_items` / `order_events` — `orders.confirmation_id` is `UNIQUE`, the
  last-line guard against a confirmation somehow being used twice. `order_events` is the
  lifecycle trail the simulator writes to and `track_order` reads back.
- `audit_log` — written in its own DB session so a reject that rolls back its own
  transaction still leaves an audit trail; never logs tokens or passwords.
- `conversations` — one row per Genie chat thread; `state_json` serializes the LangGraph
  message history plus the confirmation/high-value flags `guard.py` reads, so a
  conversation survives a server restart.

## Trade-offs and assumptions

- **No RAG, no vector DB, no multi-agent.** The catalog is small and fully structured
  (restaurants/dishes as rows with typed fields), so a constraint engine over SQL beats
  embedding search on cost, latency and — critically — on the project's "never invent a
  dish/price" rule: a hard filter can't hallucinate, a retrieved-and-paraphrased snippet
  can.
- **Single LangGraph agent, not a multi-agent pipeline.** The task is one conversation
  with one tool budget and one confirmation gate; splitting it into planner/executor
  agents would add inter-agent trust problems without removing any of the real risk
  (an LLM calling `place_order` too eagerly), since that risk is closed in code
  (`guard.py`) regardless of how many agents sit in front of it.
- **Confirmation is enforced in code, not the prompt** (`agent/guard.py`,
  `allow_place_order`). The guard only allows `place_order` when: a preview exists for
  the *current* cart (`awaiting_confirmation`, reset by the tools node on every cart
  mutation, so a stale preview can never be reused), the latest user message is a strict
  affirmation with no hedge/edit/question anywhere in it (regex-based, including Hinglish
  "haan kar do" / "theek hai" vs. "nahi" / "mat karo"), and a high-value ack if the total
  is over Rs 2,000. None of this can be talked around by prompt text in a menu
  description or by the model "deciding" the user meant yes — it is a pure function with
  its own unit tests, called from code that drops the tool call if it says no.
- **25 km/h constant travel speed + city centroid for distance.** The dataset gives
  restaurant and (where present) rough area coordinates but not live traffic or a real
  user address geocode, so ETA = `max(dish.prep_minutes in cart) + haversine(user, rest)
  / 25 km/h`. This is a known simplification — real traffic varies by city, time of day
  and route — called out here rather than hidden behind a more "precise"-looking formula
  that would really just be the same guess with more decimal places.
- **`restaurants.is_open` is authoritative**, not computed from `open_hours` at request
  time. The dataset's open-hours format is inconsistent enough across rows that deriving
  "is it open right now" from it reliably was riskier than trusting the organizer's own
  flag; `open_hours` is kept only for display.
- **Single open cart per restaurant per user**, not a multi-restaurant cart. Adding from a
  second restaurant returns a structured `CART_RESTAURANT_MISMATCH` rather than silently
  starting a second cart or merging orders — keeps "preview matches exactly what gets
  placed" simple to guarantee.
- **`mcp` Python SDK v2.x on the server; the agent's own MCP client is hand-rolled**
  against the same SDK, instead of using `langchain-mcp-adapters`, because that package
  pins `mcp<2.0.0` and would force the whole project onto the older MCP API just for the
  agent side. Keeping one `mcp` version everywhere was judged more valuable than reusing
  a LangChain integration package.
- **Order simulator runs as one asyncio background task in the app's own process**
  (`simulator/run_background_loop`), not a separate worker/queue. At this scale (demo
  traffic, one process) a separate job runner would be infrastructure the project doesn't
  need yet; `SIM_SPEED`/`SIM_TICK_SECONDS` exist specifically so a demo doesn't have to
  wait through real delivery times.
- **LLM provider is swappable (Gemini default, Groq fallback), behind one factory
  function** (`agent/llm.py: build_llm()`). `graph.py` only ever calls
  `bind_tools()`/`ainvoke()` on whatever `build_llm()` returns, so neither the graph nor
  `guard.py` know or care which provider is live. Chosen because Gemini's free tier caps
  at 500 requests/day — on a demo project with no paid-service budget, a single bad eval
  run (or a live demo on a busy day) can burn through that; Groq's own free tier is a
  second, independent quota to fall back on via `LLM_PROVIDER=groq` + `GROQ_API_KEY`,
  not because either provider is better on quality.
- **429 errors are classified before being surfaced**, not just retried blindly
  (`agent/llm.py: classify_llm_error`). A daily-quota cap (the free tier's
  "requests-per-day" limit) will not recover by retrying inside the same request — it
  only recovers when the day's quota window rolls over — so it gets a distinct,
  honest message and `LLM_MAX_RETRIES` is kept low (2, not the SDK's default of 6) so a
  doomed call fails fast instead of eating latency on retries that cannot succeed. A
  transient per-minute rate limit gets a different, "try again shortly" message, since
  that one genuinely might succeed moments later.
- **MCP tool schemas are cached process-wide** (`agent/mcp_client.py`), not re-fetched
  on every agent turn. The 8 tool names and schemas are fixed by CLAUDE.md invariant #2
  and never change at runtime, so re-opening a full MCP session (HTTP connect +
  streamable-http handshake + `initialize`) just to re-read the same list on every single
  LLM round-trip was pure overhead; one process-wide cache, filled on first use, removes
  it without risking staleness (there is nothing for it to go stale against).
- **Known, documented limit**: the backend cannot cryptographically prove a human typed
  "yes" — an external MCP client could in principle script `preview_order` immediately
  followed by `place_order` with a captured confirmation id. The mitigations actually in
  place: the confirmation id is single-use and bound to the exact cart contents/version
  (so a stale or edited cart can't be placed), and Genie's own guard is enforced in code,
  not prompt, so Genie itself cannot be talked into skipping confirmation — but a
  different MCP client calling the two tools back-to-back is still possible, and is not
  mitigated beyond that. Said here instead of glossed over.
