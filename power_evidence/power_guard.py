# -*- coding: utf-8 -*-
"""
BB8 供电分路探针  power_guard.py
================================

目的：判断"哪一路线"在出问题，且探针本身不干扰被测对象。

两路负载挂在同一条升压 5V 轨上，而且都能自己说话：
  1) 主控 ESP32-S3 —— 用 ICMP ping 探活（被动）；复位原因只偶尔读一次 18083
  2) 摄像头 ESP32  —— 自己一个 IP（192.168.1.8），直接 HTTP 探活

注意：18083 的 /bb8/r7/status 不是只读的！它内部会向设备发一次 MCP 的
self.status 工具调用。高频轮询会自己制造工具风暴，所以默认每 60 秒才读一次。

看"两路是不是同时掉"来定位：
  主控重启时 摄像头也掉   -> 共享段（升压板 / VOUT 主干 / 输入侧）
  只有主控掉、摄像头还在   -> 主控那一路线，或根本不是供电
  只有摄像头掉、主控还在   -> 摄像头那一路线
  两个都在、只是 WebSocket 断 -> 网络/服务端

用法：
  python power_guard.py --minutes 10
  python power_guard.py --minutes 10 --capture-load 3     # 压摄像头支路
  python power_guard.py --minutes 10 --audio-load 15      # 压音频/喇叭支路

输出：屏幕每 5 秒一行；CSV 逐条采样；结束时汇总表。
"""

import argparse
import csv
import json
import os
import re
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
from datetime import datetime

DEVICE_IP = "192.168.1.7"
DEVICE_STATUS_URL = "http://127.0.0.1:18083/bb8/r7/status"
TOKEN_PATH = (
    r"G:\openmuse\xiaozhi-server\src\xiaozhi-esp32-server-main\main\xiaozhi-server"
    r"\data\bb8-r7-safe-test\post.token"
)
CAMERA_STATUS_URL = "http://192.168.1.8/status"
CAMERA_CAPTURE_URL = "http://192.168.1.8/capture"
AUDIO_SPEAK_URL = "http://127.0.0.1:18083/bb8/r8/speak"
AUDIO_TEXT = "供电自检，一二三四五六七八九十。"
SERVER_LOG = (
    r"G:\openmuse\xiaozhi-server\src\xiaozhi-esp32-server-main\main\xiaozhi-server"
    r"\tmp\server.log"
)

LOG_PATTERNS = (
    ("OTA", re.compile(r"OTA请求设备ID")),
    ("HELLO", re.compile(r"收到hello消息")),
    ("DISCONNECT", re.compile(r"客户端断开连接")),
    ("TOOL", re.compile(r"执行工具:\s*(\S+)")),
)

LOCK = threading.Lock()
EVENTS = []
SAMPLES = []
STOP = threading.Event()


def record(kind, note=""):
    with LOCK:
        EVENTS.append((time.time(), kind, note))


def sample(source, ok, ms, note=""):
    with LOCK:
        SAMPLES.append((time.time(), source, ok, ms, note))


def log(msg):
    print("[%s] %s" % (datetime.now().strftime("%H:%M:%S"), msg), flush=True)


def _token():
    try:
        with open(TOKEN_PATH, "r", encoding="utf-8") as f:
            return f.read().strip()
    except OSError:
        return ""


# ---------------------------------------------------------------- 主控：ping + 偶尔读状态

def device_worker(interval, status_every):
    token = _token()
    last_ok = None
    up_since = None
    prev_count = None
    next_status = time.time()
    ping_cmd = ["ping", "-n", "1", "-w", "2000", DEVICE_IP]
    flags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0

    while not STOP.is_set():
        t0 = time.time()
        ok = False
        note = ""
        try:
            p = subprocess.run(ping_cmd, stdout=subprocess.PIPE,
                               stderr=subprocess.PIPE, creationflags=flags, timeout=5)
            ok = p.returncode == 0
            txt = (p.stdout or b"").decode("utf-8", "replace") + (p.stderr or b"").decode("utf-8", "replace")
            m = re.search(r"(\d+)\s*ms", txt)
            note = m.group(1) + "ms" if m else ""
        except Exception as e:
            note = type(e).__name__
        ms = int((time.time() - t0) * 1000)
        sample("device-ping", ok, ms, note)

        if ok and last_ok is False:
            record("DEV_BACK", "主控恢复 ping 应答")
        if (not ok) and last_ok is True:
            dur = int(time.time() - up_since) if up_since else -1
            record("DEV_DOWN", "主控失去 ping 应答（此前连续应答 %ss）" % dur)
            up_since = None
        last_ok = ok
        if ok:
            up_since = up_since or time.time()

        # 偶尔读一次 18083 状态：这是唯一会给设备发 MCP 工具调用的动作
        if time.time() >= next_status:
            t1 = time.time()
            s_ok = False
            s_note = ""
            try:
                req = urllib.request.Request(DEVICE_STATUS_URL,
                                             headers={"X-BB8-R7-Token": token})
                with urllib.request.urlopen(req, timeout=8) as r:
                    obj = json.loads(r.read().decode("utf-8", "replace"))
                if obj.get("ok"):
                    st = obj.get("status") or {}
                    cnt = st.get("reset_count")
                    last = st.get("last_state") or {}
                    s_note = "reason=%s count=%s up=%sms seq=%s" % (
                        st.get("reset_reason"), cnt, last.get("uptime_ms"), last.get("seq"))
                    s_ok = True
                    if prev_count is not None and cnt is not None and cnt != prev_count:
                        record("RESET", "count +%s  %s" % (cnt - prev_count, s_note))
                    prev_count = cnt if cnt is not None else prev_count
                else:
                    s_note = str(obj.get("code") or "not_ok")
            except Exception as e:
                s_note = type(e).__name__
            sample("device-status", s_ok, int((time.time() - t1) * 1000), s_note)
            # 设备离线时快点重试，在线时按设定间隔
            next_status = time.time() + (5 if not s_ok else status_every)

        STOP.wait(interval)


# ---------------------------------------------------------------- 摄像头

def camera_worker(interval, capture_every):
    last_ok = None
    tick = 0
    while not STOP.is_set():
        t0 = time.time()
        ok = False
        note = ""
        try:
            req = urllib.request.Request(CAMERA_STATUS_URL, headers={"User-Agent": "bb8-probe"})
            with urllib.request.urlopen(req, timeout=3) as r:
                r.read(256)
            ok = True
        except Exception as e:
            note = type(e).__name__
        sample("camera", ok, int((time.time() - t0) * 1000), note)

        if ok and last_ok is False:
            record("CAM_BACK", "摄像头恢复")
        if (not ok) and last_ok is True:
            record("CAM_DOWN", "摄像头失联 %s" % note)
        last_ok = ok

        if capture_every and tick % max(1, int(capture_every / interval)) == 0:
            t1 = time.time()
            try:
                req = urllib.request.Request(CAMERA_CAPTURE_URL,
                                             headers={"User-Agent": "bb8-probe"})
                with urllib.request.urlopen(req, timeout=5) as r:
                    n = len(r.read())
                sample("capture", True, int((time.time() - t1) * 1000), "%s bytes" % n)
            except Exception as e:
                sample("capture", False, int((time.time() - t1) * 1000), type(e).__name__)
        tick += 1
        STOP.wait(interval)


# ---------------------------------------------------------------- 音频

def audio_worker(every, token):
    while not STOP.is_set():
        t0 = time.time()
        ok = False
        note = ""
        try:
            body = json.dumps({"text": AUDIO_TEXT}, ensure_ascii=False).encode("utf-8")
            req = urllib.request.Request(AUDIO_SPEAK_URL, data=body, method="POST")
            req.add_header("Content-Type", "application/json")
            req.add_header("X-BB8-R7-Token", token)
            with urllib.request.urlopen(req, timeout=15) as r:
                r.read()
            ok = True
            note = "播放中"
        except urllib.error.HTTPError as e:
            note = "HTTP %s" % e.code
        except Exception as e:
            note = type(e).__name__
        sample("audio", ok, int((time.time() - t0) * 1000), note)
        STOP.wait(every)


# ---------------------------------------------------------------- 日志

def log_worker():
    pos = 0
    try:
        pos = os.path.getsize(SERVER_LOG)
    except OSError:
        log("!! 找不到 server.log")
    buf = ""
    while not STOP.is_set():
        try:
            size = os.path.getsize(SERVER_LOG)
            if size < pos:
                pos, buf = 0, ""
            if size > pos:
                with open(SERVER_LOG, "rb") as f:
                    f.seek(pos)
                    chunk = f.read().decode("utf-8", "replace")
                    pos = f.tell()
                buf += chunk
                *lines, buf = buf.split("\n")
                for line in lines:
                    for kind, pat in LOG_PATTERNS:
                        m = pat.search(line)
                        if m:
                            if kind == "OTA":
                                record("OTA", "固件请求=芯片复位重启")
                            elif kind == "HELLO":
                                record("HELLO", "WebSocket 连上")
                            elif kind == "DISCONNECT":
                                record("DISCONNECT", "服务端看到断开")
                            elif kind == "TOOL":
                                record("TOOL", m.group(1))
                            break
        except OSError:
            pass
        STOP.wait(0.5)


# ---------------------------------------------------------------- 汇总

def summarize(minutes):
    t_end = time.time()
    t_start = t_end - minutes * 60
    with LOCK:
        ev = [e for e in EVENTS if e[0] >= t_start]
        sp = [s for s in SAMPLES if s[0] >= t_start]

    def pct(src):
        rows = [s for s in sp if s[1] == src]
        if not rows:
            return "无数据"
        ok = sum(1 for s in rows if s[2])
        lats = sorted(s[3] for s in rows if s[2])
        return "%d/%d (%.0f%%)  中位 %dms  最长 %dms" % (
            ok, len(rows), 100.0 * ok / len(rows),
            lats[len(lats) // 2] if lats else 0, lats[-1] if lats else 0)

    resets = [e for e in ev if e[1] == "RESET"]
    otas = [e for e in ev if e[1] == "OTA"]
    hellos = [e for e in ev if e[1] == "HELLO"]
    cam_downs = [e for e in ev if e[1] == "CAM_DOWN"]
    dev_downs = [e for e in ev if e[1] == "DEV_DOWN"]

    print("")
    print("=" * 78)
    print("汇总（%.1f 分钟）" % ((t_end - t_start) / 60.0))
    print("=" * 78)
    print("主控 ping       : %s" % pct("device-ping"))
    print("主控 状态读取   : %s" % pct("device-status"))
    print("摄像头 探活     : %s" % pct("camera"))
    if any(s[1] == "capture" for s in sp):
        print("摄像头 抓图     : %s" % pct("capture"))
    if any(s[1] == "audio" for s in sp):
        rows = [s for s in sp if s[1] == "audio"]
        ok = sum(1 for s in rows if s[2])
        print("音频 播报       : %d/%d 成功（失败多为 user_active，属正常拒绝）" % (ok, len(rows)))
    print("")
    print("主控复位      : %d 次    其中 OTA 重启: %d 次" % (len(resets), len(otas)))
    print("WebSocket 连上: %d 次    主控 ping 丢失: %d 次    摄像头失联: %d 次"
          % (len(hellos), len(dev_downs), len(cam_downs)))
    print("")
    print("每个重启时刻，摄像头在同一 5 秒内是否也掉线：")
    marks = sorted(set(round(e[0]) for e in (resets + otas)))
    if not marks:
        print("  （这段时间里一次都没重启）")
    for m in marks:
        near_cam = [e for e in cam_downs if abs(e[0] - m) <= 5]
        near_dev = [e for e in dev_downs if abs(e[0] - m) <= 8]
        print("  %s  主控重启  %s%s" % (
            datetime.fromtimestamp(m).strftime("%H:%M:%S"),
            "摄像头同时掉" if near_cam else "摄像头还在",
            "  （主控也先丢 ping）" if near_dev else ""))
    print("")
    print("判读：都'同时掉'→共享段；都'还在'→主控那一路或非供电；摄像头掉得更多→摄像头那一路")
    print("=" * 78)


# ---------------------------------------------------------------- 主流程

def main():
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

    ap = argparse.ArgumentParser()
    ap.add_argument("--minutes", type=float, default=10.0)
    ap.add_argument("--interval", type=float, default=1.5)
    ap.add_argument("--status-every", type=float, default=60.0,
                    help="多少秒读一次 18083 状态（会给设备发 MCP 调用）")
    ap.add_argument("--capture-load", type=float, default=0.0)
    ap.add_argument("--audio-load", type=float, default=0.0)
    ap.add_argument("--out", default=r"D:\Temp\opencode\power_guard.csv")
    args = ap.parse_args()

    log("开始 %.0f 分钟：ping 每 %.1fs / 状态每 %.0fs%s%s" % (
        args.minutes, args.interval, args.status_every,
        "，抓图每 %.0fs" % args.capture_load if args.capture_load else "",
        "，播报每 %.0fs" % args.audio_load if args.audio_load else ""))

    threads = [
        threading.Thread(target=device_worker, args=(args.interval, args.status_every), daemon=True),
        threading.Thread(target=camera_worker, args=(args.interval, args.capture_load), daemon=True),
        threading.Thread(target=log_worker, daemon=True),
    ]
    if args.audio_load > 0:
        threads.append(threading.Thread(target=audio_worker,
                                        args=(args.audio_load, _token()), daemon=True))
    for t in threads:
        t.start()

    deadline = time.time() + args.minutes * 60
    try:
        while time.time() < deadline:
            time.sleep(min(5.0, max(1.0, deadline - time.time())))
            with LOCK:
                def last(src):
                    r = [s for s in SAMPLES if s[1] == src]
                    return r[-1] if r else (0, "", None, 0, "")
                d, c = last("device-ping"), last("camera")
                recent = EVENTS[-3:]
            log("主控 %s %sms | 摄像头 %s %sms | %s" % (
                "OK " if d[2] else "DOWN", d[3],
                "OK " if c[2] else "DOWN", c[3],
                " ; ".join("%s %s" % (e[1], e[2]) for e in recent)))
    except KeyboardInterrupt:
        log("手动停止")
    finally:
        STOP.set()
        for t in threads:
            t.join(timeout=3)

    with LOCK:
        rows = list(SAMPLES)
    try:
        with open(args.out, "w", newline="", encoding="utf-8-sig") as f:
            w = csv.writer(f)
            w.writerow(["时间", "来源", "成功", "耗时ms", "说明"])
            for ts, src, ok, ms, note in rows:
                w.writerow([datetime.fromtimestamp(ts).strftime("%Y-%m-%d %H:%M:%S.%f")[:-3],
                            src, 1 if ok else 0, ms, note])
        log("CSV 已写入 %s（%d 行）" % (args.out, len(rows)))
    except OSError as e:
        log("写 CSV 失败: %s" % e)

    summarize(args.minutes)


if __name__ == "__main__":
    main()
