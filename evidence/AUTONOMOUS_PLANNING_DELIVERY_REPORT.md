# BB-8 autonomous planning loop — delivery report

## 1. Branch / baseline / provenance
- Baseline: `feat/memory-retrieval` @ `bb67cd4d92e07c74a0cfdbc27c521882e2c500ba`
  (`fix(memory): single writer and clean explicit memory extraction`, 2026-11-28 22:29:18 +0800).
- New independent branch/worktree: `feat/autonomous-planning-loop` at
  `G:\bb8-autonomous-planning`, created from that baseline only.
- `main` and the pre-existing `feat/bb8-privacy-task-closure` work were never
  checked out, merged, cherry-picked or overwritten in this worktree.
- Commit / push SHA: see `git log -1` on `feat/autonomous-planning-loop` after commit.

## 2. What was added (only the missing planning layer)
| File | Change |
|---|---|
| `bridge/planner.py` (new) | Pure validation/grounding layer: `submit_goal_plan` / `review_goal_progress` schemas, plan normalization + dependency ordering, scope-safe step IDs, evidence grounding against **real** task stdout, strict finish gate. Holds no queue, no retry loop, no task state. |
| `bridge/bridge.py` | Ports the already-accepted Task Engine closure onto the baseline while keeping `semantic_router` + `bb8_memory` intact: `submit_task` / `check_task`, step dependency waits, verified-step skip, outbox receiver + `<task_engine_result>` injection, text tool_call promotion, `agnes-request-*.json` / `task-result-*.json` dumps. Registers all four tools in `prepare_agnes_tools()` so they reach the production Brain. Main tool loop now requires `review_goal_progress` when real results were injected. |
| `bridge/task_engine.py` | Ports the accepted closure: `step_id` column, `expected_marker` four-way verification (`status=succeeded` + empty current error + `exit_code=0` + marker in real stdout), `find_step` / `find_step_success` / `verified_status`, `/tasks/verify`, `/tasks/find-step`, stricter `/tasks/submit`, restricted Hermes run budget/model. **Fix during production deploy:** `idx_tasks_step` is now created *after* the legacy-column migration. |
| `tests/planning_loop_cases.py` (new) | 8 unit cases + 6 real end-to-end cases. |
| `tests/task_engine_migration_test.py` (new) | Legacy-DB startup regression for the migration fix. |
| `tools/restart_isolated.ps1` (new) | Isolated 8910 harness using the same real AGNES/Hermes/OpenMuse, separate DB; production 8900 untouched. |

Explicitly **not** changed: `semantic_router.py`, `bb8_memory.py`, `start_bridge.ps1`,
ESP32-S3, voice/visual pipelines, long-term memory storage policy.

## 3. Control loop actually implemented
1. User complex goal → existing semantic router → Brain (LLM) with all planning
   tools present in the real tool table.
2. LLM emits `submit_goal_plan` → planner validates goal/criteria/steps and
   dependency order → `bridge._submit_step` calls the **existing**
   `task_engine.submit` with scoped `step_id`, `expected_marker` and safe skill
   whitelist → Hermes CLI executes for real.
3. Dependencies are submitted only after `task_engine.verified_status` proves
   the predecessor reached a verified terminal state; already-verified steps
   are skipped, never replayed.
4. Task Engine outbox POSTs to `/tasks/result/receiver`; bridge drains it into
   `<task_engine_result>` on the next turn as an external-fact block.
5. LLM emits `review_goal_progress` with `observed[].task_id` + literal stdout
   `fact`. `planner.ground_evidence` checks every fact against the real task
   row (`result_json.stdout` **or** `error.stdout` for failures) and
   `verified_status`. `finish` is accepted only if all facts are grounded, all
   cited tasks are verified, `goal_status=completed`, and *every* planned step
   has a verified task. Otherwise the tool rejects it and the loop continues
   (`continue` / `adjust`), submitting new scoped revisions via the same
   Task Engine API.
6. The assistant never gets to declare success from its own narrative.

## 4. Test results (all raw output committed under `evidence/`)
| Suite | Command | Result |
|---|---|---|
| Planner/tool-table unit | `python tests/planning_loop_cases.py` | **8/8 OK** |
| Legacy DB migration | `python tests/task_engine_migration_test.py` | **1/1 OK** |
| Isolated real-env (AGNES + real Hermes + real OpenMuse, port 8910) | `--live --tag plan_iso_r4` | **6/6 passed** |
| Production real-env (port 8900, unchanged `start_bridge.ps1`) | `--live --tag prod_r1` | **6/6 passed** |

Six production scenarios and their external-fact evidence
(`evidence/autonomous-planning-prod_r1/` + deployment evidence dir):

| Case | Real evidence |
|---|---|
| L1 simple goal | `submit_goal_plan` dump → task row → `/tasks/verify` verified → outbox delivered |
| L2 complex dependency | two real tasks; production log line `dependency check tsk_10f797... -> status=succeeded verified=True` before the second submission |
| L3 successful-step skip | re-submission produced no duplicate verified step |
| L4 intermediate failure → adjustment | first task `failed` with `result_marker_missing:NEVER-APPEARS-PROD_R1`; real delivered stdout grounded; `review_goal_progress decision=adjust ok=True`; replacement task with good marker verified |
| L5 fabricated finish | `finish` rejected with `fact_not_in_real_stdout` for `FABRICATED-FACT-NOT-IN-REAL-STDOUT` |
| L6 success determination | `finish` accepted only after both real stdout markers (`BB8PLAN-PROD-R1-A-OK`, `BB8PLAN-PROD-R1-B-OK`) were grounded and both steps verified |

Correlation chain for any decision: `agnes-request-*.json` (tool schema +
assistant `tool_calls` + tool result with real `task_id`) → `bridge_prod.log`
(`submit_goal_plan` / `review_goal_progress` / `task result received` /
`dependency check`) → `/tasks/verify` + `/tasks/events` + outbox in the case
JSON → final decision in `REPORT.json`/`reviews`.

## 5. Deployment / rollback
Full record: `evidence/PRODUCTION_DEPLOYMENT_20261129_001023/DEPLOY_LOG.md`,
`DEPLOY_HASHES.csv`, `FINAL_DEPLOY_HASHES.csv`, `prod_live_raw_output.txt`,
`bridge_prod.log` / `bridge_prod.err.log`, `dumps/`.
Pre-deploy backup: `G:\openmuse\BB8_PLANNING_BACKUP_20261128_225400\`.
Rollback command sequence is in `DEPLOY_LOG.md`; additive schema changes are
compatible with the old files.

## 6. Limitations / not finished
- No `main` merge, no PR and no cross-branch reuse were performed, per instruction.
- The LLM can still propose a fact that is not in real stdout; that is by design:
  the tool rejects it (proved by L5). It cannot force a false `finish`.
- `review_goal_progress` currently requires at least one `observed` item even
  for `continue`/`adjust`; a turn with no delivered result can therefore need a
  nudge round. This is conservative, not a correctness hole.
- Test tasks created in production `tasks.db` are terminal and intentionally
  left in place as audit evidence; they are non-physical safe-skill tasks only.
- Production launch used the existing `start_bridge.ps1` LLM switch (`deepseek`);
  the isolated suite used AGNES. Both paths passed. Extra env vars were
  process-scoped only, so no permanent production config file was changed.
- The production bridge is currently running the new code. Rollback is manual
  via the recorded commands; no automatic rollback daemon was added.

## 7. Reviewer hand-off
After this report is committed and pushed, work stops for independent ChatGPT
review. No further merges or production changes should happen before that review.
