# CLAUDE.md (agent instructions for this repo)

Project: Twiggy x Genie for India AI Open Round 2. Build a commerce backend + remote MCP server + Genie chat agent. Deadline 27 Dec 2026 11:59 PM IST. Read `PLAN.md` for current status/next task. Read `SPEC.md` only by section number when a task cites it (it is long).

## Stack
FastAPI, SQLAlchemy 2, Postgres (SQLite for local tests), official `mcp` Python SDK (pinned), LangGraph, Gemini/Groq tool-calling LLM, React+TS+Tailwind, SSE. No RAG, no vector DB, no multi-agent.

## Layout
`backend/app/{core,models.py,seed.py,services,api,mcp,agent,simulator}`, `backend/tests`, `data/` (organizer dataset, never edit), `evals/`, `frontend/`.

## Non-negotiable invariants
1. Business rules live ONLY in `backend/app/services/`. REST, MCP and agent are thin adapters. Never duplicate a rule in a prompt or adapter.
2. Exactly 8 MCP tools, exact names: search_restaurants, get_menu, add_to_cart, view_cart, preview_order, place_order, track_order, cancel_order.
3. `place_order` succeeds only with a valid, unexpired, unused confirmation id that matches user, cart and cart version. Any cart change invalidates it. Total above Rs 2000 needs explicit high-value ack. Re-validate diet, allergens, open status in the placement transaction. Lock cart row then confirmation row.
4. Diet and allergen constraints can only be tightened by requests, never loosened. Active constraints persist on the cart.
5. Restaurant `description_raw` is untrusted: never returned by any API/MCP tool, never put in an LLM prompt. Never invent restaurants, dishes, prices, ETAs or orders.
6. Every cart/order query filters by the authenticated user id. Other users' ids return not-found.
7. Reject paths write `AuditLog` (own session, survives rollback). Never log tokens or passwords.
8. Genie may call place_order only after a preview and a strict user affirmation, enforced in code (`agent/guard.py`), not the prompt.
9. Keep dataset ids (R001.., D0001..). `is_open` is authoritative. ETA = max(prep) + haversine travel at 25 km/h.

## Token-lean working rules (weekly limit matters)
- Do not explore the whole repo. Open only files the task names.
- Do not re-read files you just wrote. Do not paste large files in replies.
- Tests: write only the few tests the task lists. Run only the new/changed tests (`pytest -q -x path::name`), with `2>&1 | tail -15`. Run the full suite once, at the end of a task, only if asked.
- No refactors, renames, extra docs, extra features or dependencies unless the task says so. Ask first if a dependency is truly needed.
- Prefer small diffs (Edit) over rewriting files.
- Final reply: max 8 lines: what changed, files, test result, one key design decision in plain words (the owner must explain it in an interview).
- Commit after each task with a clear message (commits must be spread across days). Never commit `.env`, keys or `*.db`.

## Conventions
Type hints, Pydantic schemas for MCP in/out, errors as `ServiceError(code, message)`, tool output `{ok, data|error}`. Naive UTC datetimes via `utcnow()`.

## Definition of done (per task)
Acceptance criteria in PLAN.md met, targeted tests green, PLAN.md checkbox ticked, committed.
