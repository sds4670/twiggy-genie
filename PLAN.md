# PLAN.md

Today: 21 Dec. Submit by 27 Dec 11:59 PM IST, target done 26 Dec. Tick boxes as you finish.

## Done
- [x] Spec v0.2 (`SPEC.md`), dataset audit
- [x] Day 1 scaffold: models, seed (8 injections flagged), auth, `/api/eval/token`, constraints, search/menu (15 tests pass)

## Next (in order; each = one Claude Code session, see PROMPTS.md)
- [ ] T1 Cart + preview/place/track/cancel services, audit, concurrency-safe placement (SPEC 6, 16)
  - Accept: add/set/remove/swap; constraints persisted on cart; preview gives confirmation id; stale/expired/used/wrong-user ids rejected; one order per cart; cancel only before OUT_FOR_DELIVERY; >2000 needs ack.
- [ ] T2 Order simulator (persistent `next_transition_at`) (SPEC 11)
- [ ] T3 MCP server `/mcp` (8 tools, bearer auth, Pydantic schemas) + deploy minimal backend by 23 Dec; check in MCP Inspector (SPEC 7)
- [ ] T4 Genie agent: LangGraph, guard.py, persisted state, SSE chat (SPEC 8, 9)
- [ ] T5 Frontend: chat, tool-call trace, live cart panel, confirm button, order tracking
- [ ] T6 Evals: run 40 intents + small adversarial set, results table (SPEC 10, 15)
- [ ] T7 Bonus: Hinglish (prompt + affirmation words), live tracking in chat
- [ ] T8 Docs: README (setup, .env.example, test logins, feature status, eval results), ARCHITECTURE.md (diagram, data model, trade-offs), AI_USAGE.md
- [ ] T9 Final: public repo, secret scan of history, live link in incognito, rehearse walkthrough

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
