# -*- coding: utf-8 -*-
"""Regression: step_id migration must work on a legacy Task Engine DB.

The production DB was created before step_id existed.  The idx_tasks_step index
depends on that column, so creating the index before ALTER TABLE fails on a
real legacy DB.  This test reproduces that exact startup path in a temp DB.

Usage:
  python tests/task_engine_migration_test.py
"""
import gc
import importlib
import os
import sqlite3
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "bridge"))

with tempfile.TemporaryDirectory() as td:
    db = Path(td) / "legacy_tasks.db"
    c = sqlite3.connect(str(db))
    c.executescript("""
    CREATE TABLE tasks (
        id TEXT PRIMARY KEY, idempotency_key TEXT NOT NULL UNIQUE, kind TEXT NOT NULL,
        payload_json TEXT NOT NULL, status TEXT NOT NULL, attempt INTEGER NOT NULL DEFAULT 0,
        max_attempts INTEGER NOT NULL, priority INTEGER NOT NULL DEFAULT 0,
        owner_pid INTEGER, lease_until REAL, cancel_requested INTEGER NOT NULL DEFAULT 0,
        next_run_at REAL NOT NULL, created_at REAL NOT NULL, updated_at REAL NOT NULL,
        started_at REAL, finished_at REAL, result_json TEXT, error TEXT
    );
    CREATE TABLE task_events (
        id INTEGER PRIMARY KEY AUTOINCREMENT, task_id TEXT NOT NULL, type TEXT NOT NULL,
        ts REAL NOT NULL, detail_json TEXT
    );
    CREATE TABLE result_outbox (
        task_id TEXT PRIMARY KEY, device_id TEXT, payload_json TEXT NOT NULL,
        delivered INTEGER NOT NULL DEFAULT 0, attempts INTEGER NOT NULL DEFAULT 0,
        created_at REAL NOT NULL, delivered_at REAL
    );
    """)
    c.close()
    os.environ["OPENMUSE_TASK_DB"] = str(db)
    te = importlib.import_module("task_engine")
    te.init_schema()
    probe = sqlite3.connect(str(db))
    cols = {r[1] for r in probe.execute("PRAGMA table_info(tasks)")}
    indexes = {r[1] for r in probe.execute("PRAGMA index_list(tasks)")}
    probe.close()
    assert "step_id" in cols, "step_id column was not migrated"
    assert "idx_tasks_step" in indexes, "idx_tasks_step was not created after migration"
    gc.collect()  # task_engine.init_schema() keeps sqlite connections open on Windows
    print("legacy DB migration OK: step_id column + idx_tasks_step index present")
