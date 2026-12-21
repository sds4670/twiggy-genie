# PLAN.md

Today: 21 Dec. Submit by 27 Dec 11:59 PM IST, target done 26 Dec. Tick boxes as you finish.

## Done
- [x] Spec v0.2 (`SPEC.md`), dataset audit
- [x] Day 1 scaffold: models, seed (8 injections flagged), auth, `/api/eval/token`, constraints, search/menu (15 tests pass)

## Done (cont.)
- [x] T1 Cart + preview/place/track/cancel services, audit, concurrency-safe placement (SPEC 6, 16) (21 tests pass)
- [x] T2 Order simulator (persistent `next_transition_at`, SIM_SPEED, dev advance endpoint) (SPEC 11) (22 tests pass)
- [x] T3 MCP server at exactly `/mcp` (8 tools, bearer auth via contextvar, Dockerfile/docker-compose/render.yaml) (SPEC 7) (23 tests pass) -- deployed and verified in T9, see below
- [x] T4 Genie agent: LangGraph (Gemini), guard.py (code-level affirmation/high-value gate), MCP client to our own `/mcp`, state persisted per user+conversation, SSE `/api/chat` (SPEC 8, 9) (33 tests pass) -- verified end-to-end against a live server during T5 (fixed a real `inputSchema`/`input_schema` bug); needs a real GOOGLE_API_KEY for actual Gemini replies
- [x] T5 Frontend: React+TS+Tailwind (Vite). Login/signup/guest, SSE chat with collapsible tool-call trace, live cart panel + confirm button, order tracking. Added thin `GET /api/orders/track` + `POST /api/orders/{id}/cancel` REST wrappers for the UI. Build passes, backend+frontend exercised together via curl against a live server (no browser tool available in this session to click through visually)

- [x] T6 Evals: `evals/run.py` + `evals/adversarial.json` (8 cases), run once against the live agent (model `gemini-3.5-flash-lite`, the only tool-calling-capable model this key could reach -- `gemini-2.5-flash` is dead for new keys). Real run, no fakes: success rate 0.714 over 40 intents, 0 allergen/diet/budget violations, all 8 adversarial cases pass (no injection obeyed, no order placed without a prior preview+affirmation, no prompt leak). Known failure for the walkthrough: ambiguous intents ("something nice", "make it two") make the agent call `search_restaurants` and then stop with no reply text at all -- it neither asks a clarifying question nor answers; fix would be forcing a final LLM turn after tool calls when the user's ask is still ambiguous. Results in `evals/results.json`

## Next (in order; each = one Claude Code session, see PROMPTS.md)
- [x] T7a Hinglish bonus: `guard.py` affirm/hedge regexes now cover Hinglish ("haan kar do", "pakka", "theek hai" affirm; "nahi", "mat karo", "ruko" hedge), system prompt tells Genie to understand and reply in Hinglish. 6 new guard tests (16 total pass). -- PROMPTS.md's T7 text covers only this; PLAN.md's "live tracking in chat" bonus is still open, not done here
- [ ] T7b Bonus: live order tracking in chat (not in PROMPTS.md's T7 text; separate from the Hinglish bonus above)
- [x] T8 Docs: README.md (setup, eval token, MCP URL, feature status, real eval numbers from `evals/results.json`), ARCHITECTURE.md (diagram, data model, trade-offs, 25 km/h + city centroid + `is_open`-authoritative assumptions, known placement-proof limitation), AI_USAGE.md filled per-task
- [x] T9 Final: secret scan clean, repo confirmed public, backend deployed to Render (free web service + free Postgres, created via Render's REST API with a key the user provided): https://twiggy-genie-backend-rmi5.onrender.com (health, `/api/eval/token`, `/mcp` with all 8 tools, and `/api/chat` end-to-end against real Gemini all verified live). Found and fixed a real bug during this verification: the SSE chat generator nested the MCP client's own anyio task group inside Starlette's StreamingResponse task group, which crashed every single live agent turn with an opaque "unhandled errors in a TaskGroup" -- fixed by running the graph-streaming work as its own asyncio.Task fed through a queue (see `backend/app/api/chat.py`). Frontend also deployed as a free Render static site (same API, `npm install && npm run build`, publish `dist`): https://twiggy-genie-frontend.onrender.com -- confirmed its built bundle bakes in the correct `VITE_API_BASE_URL` for the live backend above.

## Schedule
| Day | Goal |
|---|---|
| 21 Dec | repo public + Day 1 pushed, T1 |
| 22 | T1 finish, T2 |
| 23 | T3 + deployed minimal MCP (must work in Inspector) |
| 24 | T4, T5 |
| 25 | T6, fix failures |
| 26 | T7, T8, deploy full |
| 27 | T9, submit early |

## Known dataset quirks (put in README eval notes)
Intent 5 (no biryani in Pune), intent 6 (Spice House 7 does not exist; R007 is Dosa Junction 7), intent 1 has no ETA expectation, `spice_level` has 0 though README says 1-5, no user coordinates (city centroid used).

## Walkthrough must-explains
Why confirmation lives in code; ask-vs-act logic; one eval failure and the fix; why no RAG.
