# -*- coding: utf-8 -*-
"""BB8 新接线摄像头压力探针：直连抓图 + 端到端视觉问答 + 主控复位/网络采样。"""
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
BRIDGE_CHAT = "http://127.0.0.1:8900/v1/chat/completions"
CAM_STATUS = "http://192.168.1.8/status"
CAM_CAPTURE = "http://192.168.1.8/capture"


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
    }


def http_get(url, timeout=10):
    t0 = time.time()
    req = urllib.request.Request(url, headers={"User-Agent": "bb8-cam-probe"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        data = r.read()
    return len(data), int((time.time() - t0) * 1000)


def vision_chat(text):
    body = json.dumps({
        "model": "openmuse", "stream": False, "user": "bb8-power-test",
        "tools": [], "messages": [{"role": "user", "content": text}],
    }, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(BRIDGE_CHAT, data=body, method="POST",
                                 headers={"Content-Type": "application/json"})
    t0 = time.time()
    with urllib.request.urlopen(req, timeout=120) as r:
        obj = json.loads(r.read().decode("utf-8", "replace"))
    reply = (((obj.get("choices") or [{}])[0].get("message") or {}).get("content") or "")
    return int((time.time() - t0) * 1000), reply[:120]


def ping(ip):
    p = subprocess.run(
        ["ping", "-n", "1", "-w", "1000", ip],
        stdout=subprocess.PIPE, stderr=subprocess.PIPE,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0), timeout=5,
    )
    return p.returncode == 0


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--minutes", type=float, default=15)
    ap.add_argument("--cam-every", type=float, default=15)
    ap.add_argument("--vision-every", type=float, default=45)
    ap.add_argument("--status-every", type=float, default=15)
    ap.add_argument("--out", default=r"G:\BB8\archive\logs\camera_stress_probe.csv")
    args = ap.parse_args()

    tok = token()
    rows = []
    prev_count = None
    next_cam = time.time()
    next_vision = time.time() + 5
    next_status = time.time()
    end = time.time() + args.minutes * 60

    def log_row(kind, ok, detail):
        rows.append([datetime.now().strftime("%Y-%m-%d %H:%M:%S.%f")[:-3],
                     kind, 1 if ok else 0, detail])
        print("[%s] %-14s %s %s" % (now(), kind, "OK" if ok else "FAIL", detail), flush=True)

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
                            prev_count, cnt, st["reset_reason"],
                            json.dumps(st["last_state"], ensure_ascii=False)))
                    prev_count = cnt
                    log_row("status", True, "reason=%s count=%s heap=%s last=%s" % (
                        st["reset_reason"], cnt, st["heap_int_kb"],
                        json.dumps(st["last_state"], ensure_ascii=False)))
                except Exception as e:
                    log_row("status", False, type(e).__name__ + ": " + str(e))
                log_row("ping", ping("192.168.1.7"),
                        "main=%s cam=%s" % (ping("192.168.1.7"), ping("192.168.1.8")))
            if t >= next_cam:
                next_cam = t + args.cam_every
                for name, url in (("cam-status", CAM_STATUS), ("cam-capture", CAM_CAPTURE)):
                    try:
                        n, ms = http_get(url)
                        log_row(name, True, "bytes=%d %dms" % (n, ms))
                    except Exception as e:
                        log_row(name, False, type(e).__name__ + ": " + str(e))
            if t >= next_vision:
                next_vision = t + args.vision_every
                try:
                    ms, reply = vision_chat("你看到了什么")
                    log_row("vision-chat", True, "%dms %s" % (ms, reply))
                except Exception as e:
                    log_row("vision-chat", False, type(e).__name__ + ": " + str(e))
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
