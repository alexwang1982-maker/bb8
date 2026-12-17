# -*- coding: utf-8 -*-
"""BB8 新接线压力探针：定时转头 + 状态/复位/网络采样，不驱动轮子。"""
import argparse
import csv
import json
import subprocess
import time
import urllib.request
from datetime import datetime

TOKEN_PATH = (
    r"G:\openmuse\xiaozhi-server\src\xiaozhi-esp32-server-main\main\xiaozhi-server"
    r"\data\bb8-r7-safe-test\post.token"
)
STATUS_URL = "http://127.0.0.1:18083/bb8/r7/status"
HEAD_URL = "http://127.0.0.1:18083/bb8/r8/head-scan"
SERVER_LOG = (
    r"G:\openmuse\xiaozhi-server\src\xiaozhi-esp32-server-main\main\xiaozhi-server"
    r"\tmp\server.log"
)


def now():
    return datetime.now().strftime("%H:%M:%S")


def token():
    with open(TOKEN_PATH, "r", encoding="utf-8") as f:
        return f.read().strip()


def get_status(tok):
    req = urllib.request.Request(STATUS_URL, headers={"X-BB8-R7-Token": tok})
    with urllib.request.urlopen(req, timeout=8) as r:
        obj = json.loads(r.read().decode("utf-8", "replace"))
    p = (obj.get("status") or {}).get("parsed") or {}
    return {
        "reset_reason": p.get("reset_reason"),
        "reset_count": p.get("reset_count"),
        "last_state": p.get("last_state"),
        "heap_int_kb": p.get("heap_int_kb"),
        "assets_ok": p.get("assets_ok"),
    }


def head_scan(tok, direction):
    body = json.dumps({"direction": direction, "duration_ms": 400}).encode("utf-8")
    req = urllib.request.Request(
        HEAD_URL, data=body, method="POST",
        headers={"X-BB8-R7-Token": tok, "Content-Type": "application/json"},
    )
    with urllib.request.urlopen(req, timeout=20) as r:
        obj = json.loads(r.read().decode("utf-8", "replace"))
    return obj.get("ok"), obj.get("code"), obj.get("message")


def ping(ip):
    p = subprocess.run(
        ["ping", "-n", "1", "-w", "1000", ip],
        stdout=subprocess.PIPE, stderr=subprocess.PIPE,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        timeout=5,
    )
    return p.returncode == 0


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--minutes", type=float, default=20)
    ap.add_argument("--head-every", type=float, default=20)
    ap.add_argument("--status-every", type=float, default=15)
    ap.add_argument("--out", default=r"G:\BB8\archive\logs\head_stress_probe.csv")
    args = ap.parse_args()

    tok = token()
    rows = []
    prev_count = None
    next_head = time.time()
    next_status = time.time()
    direction = "left"
    start = time.time()
    end = start + args.minutes * 60

    def log_row(kind, ok, detail):
        rows.append([datetime.now().strftime("%Y-%m-%d %H:%M:%S.%f")[:-3], kind, 1 if ok else 0, detail])
        print("[%s] %-12s %s %s" % (now(), kind, "OK" if ok else "FAIL", detail), flush=True)

    try:
        while time.time() < end:
            t = time.time()
            if t >= next_status:
                next_status = t + args.status_every
                try:
                    st = get_status(tok)
                    cnt = st["reset_count"]
                    if prev_count is not None and cnt != prev_count:
                        log_row("RESET", True, "count %s->%s reason=%s last=%s" % (
                            prev_count, cnt, st["reset_reason"], json.dumps(st["last_state"], ensure_ascii=False)))
                    prev_count = cnt
                    log_row("status", True, "reason=%s count=%s heap=%s last=%s" % (
                        st["reset_reason"], cnt, st["heap_int_kb"],
                        json.dumps(st["last_state"], ensure_ascii=False)))
                except Exception as e:
                    log_row("status", False, type(e).__name__ + ": " + str(e))
                log_row("ping", ping("192.168.1.7"), "main=192.168.1.7 cam=%s" % ping("192.168.1.8"))
            if t >= next_head:
                next_head = t + args.head_every
                try:
                    ok, code, msg = head_scan(tok, direction)
                    log_row("head-" + direction, bool(ok), "%s %s" % (code, msg))
                except Exception as e:
                    log_row("head-" + direction, False, type(e).__name__ + ": " + str(e))
                direction = "right" if direction == "left" else "left"
            time.sleep(0.5)
    except KeyboardInterrupt:
        print("interrupted")
    finally:
        with open(args.out, "w", newline="", encoding="utf-8-sig") as f:
            w = csv.writer(f)
            w.writerow(["time", "kind", "ok", "detail"])
            w.writerows(rows)
        print("CSV ->", args.out, len(rows), "rows")


if __name__ == "__main__":
    main()
