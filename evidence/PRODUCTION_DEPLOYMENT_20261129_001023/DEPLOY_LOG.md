# Production deployment / rollback record — autonomous planning loop

## Scope
Target: real production bridge on `http://127.0.0.1:8900` → OpenMuse `8890`,
real AGNES/DeepSeek Brain, real Task Engine SQLite DB
`G:\openmuse\xiaozhi-server\bridge\tasks.db`, real Hermes CLI.

Backed-up files were verified against the pre-existing manifest before any change:

| File | Pre-deploy SHA-256 |
|---|---|
| bridge.py | `7FD373FDB1A02BF347ABF95065F9C5B7BC67976FB63B8FBDAF5D1C812499143A` |
| task_engine.py | `EC36DF2622EC8EA46CFC7A1A682D1A20236CF71A53A402E12F12BF00C080096F` |
| semantic_router.py | `F1A1A50F6C4E10308165CAD6A8F882A790CFA2986323B01A32EDA14A5F5BFCC9` |
| start_bridge.ps1 | `42C3F443882D0485A75AFB45D19072E61DC3002119F56B5E83374677DCF1BB37` |
| bb8_memory.py | `1F1066BDB6FF42B31219BDE4D546EBBC9E3D7033FA74541E16776B8E7B731ADF` |

Backup location: `G:\openmuse\BB8_PLANNING_BACKUP_20261128_225400\`
(manifest: `BACKUP_MANIFEST.csv`). `semantic_router.py`, `bb8_memory.py` and
`start_bridge.ps1` were NOT modified by this deployment.

## Actions
1. 2026-11-29 00:10:23 — copied `bridge.py`, `task_engine.py`, new `planner.py`
   into `G:\openmuse\xiaozhi-server\bridge\`. First-pass hashes recorded in
   `DEPLOY_HASHES.csv`.
2. First restart failed with `sqlite3.OperationalError: no such column: step_id`:
   `idx_tasks_step` was created before the legacy-column migration. Fixed in
   `task_engine.py` by moving index creation after `ALTER TABLE`, added the
   regression test `tests/task_engine_migration_test.py`, re-copied the file.
3. Stopped old 8900 listener PID `18996`, started production bridge via the
   original `start_bridge.ps1` with these additional process-scoped env vars
   (no permanent script change):
   - `BB8_DUMP_DIR=<this evidence dir>\dumps`
   - `OPENMUSE_TASK_RESULT_RECEIVER=http://127.0.0.1:8900/tasks/result/receiver`
   - `BB8_TASK_RESTRICTED=1`, `BB8_TASK_WAIT_TIMEOUT=300`
   - `OPENMUSE_TASK_TIMEOUT=240`, `OPENMUSE_TASK_HERMES_MODEL=agnes/agnes-3.0-flash`
4. New 8900 listener PID: `13116`. Health checks:
   - `/health` → `{"ok":true,"target":"http://127.0.0.1:8890"}`
   - `/tasks/health` → `{"ok":true,"db":"...\\bridge\\tasks.db","workers":2,
     "receiver":"http://127.0.0.1:8900/tasks/result/receiver","recovered_last_init":0}`

## Final deployed hashes
See `FINAL_DEPLOY_HASHES.csv`. Verified on disk after the migration fix:

| File | Final SHA-256 |
|---|---|
| bridge.py | `C9774587767466FC67B9862466969165844E43A2228B25075F41CFCA4CBF019F` |
| task_engine.py | `EDD873B45E268E40C131E17E25B2C51CE2EF5E33D0471789B6D9262F16CB3B5A` |
| planner.py | `EB3F18789F3F05BFF58C0329F22509A7E0285B1C692C153ED0241A69F0AFF717` |

## Rollback (verified command sequence)
```powershell
$bk = 'G:\openmuse\BB8_PLANNING_BACKUP_20261128_225400'
Copy-Item "$bk\bridge.py"        G:\openmuse\xiaozhi-server\bridge\bridge.py -Force
Copy-Item "$bk\task_engine.py"   G:\openmuse\xiaozhi-server\bridge\task_engine.py -Force
Remove-Item G:\openmuse\xiaozhi-server\bridge\planner.py -Force -ErrorAction SilentlyContinue
Stop-Process -Id (Get-NetTCPConnection -LocalPort 8900 -State Listen).OwningProcess -Force
& G:\openmuse\xiaozhi-server\bridge\start_bridge.ps1
```
The `step_id` column and `idx_tasks_step` index are additive and do not break the
old code, so the old files can read the migrated DB safely. The added outbox
deliveries are separate rows keyed by `task_id:gN`.

## Evidence produced after deployment
- `prod_live_raw_output.txt` — raw stdout of `tests/planning_loop_cases.py --live --tag prod_r1`: **6/6 passed**.
- `bridge_prod.log`, `bridge_prod.err.log` — production bridge log showing real
  `submit_goal_plan`, `review_goal_progress`, outbox `task result received`,
  `dependency check ... verified=True`, fabricated-finish rejection and accepted finish.
- `dumps/agnes-request-*.json` — real Brain request payloads containing the
  planning tool schemas, assistant tool_calls and tool results with real task IDs.
- `..\autonomous-planning-prod_r1\` — per-case task rows, `/tasks/verify`,
  outbox, events and review tool results.
