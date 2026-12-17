"""BB-8 本地上下文接口（context_providers 用）。

只提供本机立刻能拿到的事实，不做任何慢操作：
不联网、不读磁盘大文件、不等待外部服务，保证不拖慢第一句话。

返回格式符合官方 context_providers 规范：
  {"code": 0, "msg": "ok", "data": {...}}
"""
from __future__ import annotations

import json
import os
import subprocess
import time
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

HOST = "127.0.0.1"
PORT = int(os.environ.get("BB8_CONTEXT_PORT", "8905"))

# 上下文数据缓存：短时间内重复唤醒不重复探测，避免拖慢响应。
_CACHE = {"data": None, "ts": 0.0}
CACHE_TTL = 20.0


def _camera_online():
    """摄像头是否在线：只做一次 0.3 秒的轻量探测。"""
    try:
        req = urllib.request.Request("http://192.168.1.8/status")
        with urllib.request.urlopen(req, timeout=0.3) as r:
            r.read(64)
        return "在线"
    except Exception:
        return "离线"


def _bridge_alive():
    try:
        req = urllib.request.Request("http://127.0.0.1:8900/health")
        with urllib.request.urlopen(req, timeout=0.3) as r:
            r.read(64)
        return "正常"
    except Exception:
        return "异常"


def _device_online():
    """BB-8 是否连接着服务：查本机监听 8000 的连接。"""
    try:
        out = subprocess.run(
            ["netstat", "-ano"],
            capture_output=True, text=True, timeout=0.4,
        ).stdout
        return "已连接" if "192.168.1.5:8000" in out or ":8000 " in out else "未连接"
    except Exception:
        return "未知"


def _power_state():
    """电池/充电状态：能从系统读到就报，读不到就说不确定。"""
    try:
        path = "/sys/class/power_supply"
        if os.path.isdir(path):
            for name in sorted(os.listdir(path)):
                status = os.path.join(path, name, "status")
                if os.path.exists(status):
                    with open(status, "r", encoding="utf-8") as fh:
                        return "%s:%s" % (name, fh.read().strip())
    except Exception:
        pass
    return "未知"


def build_context():
    now = time.time()
    if _CACHE["data"] is not None and now - _CACHE["ts"] < CACHE_TTL:
        return _CACHE["data"]
    data = {
        "BB-8状态": _device_online(),
        "电脑助手": _bridge_alive(),
        "摄像头": _camera_online(),
        "电源": _power_state(),
    }
    _CACHE["data"] = data
    _CACHE["ts"] = now
    return data


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):  # noqa: N802
        if self.path.startswith("/context"):
            try:
                body = json.dumps(
                    {"code": 0, "msg": "ok", "data": build_context()},
                    ensure_ascii=True,
                ).encode("ascii")
            except Exception as exc:
                body = json.dumps(
                    {"code": 1, "msg": str(exc)[:120], "data": {}},
                    ensure_ascii=True,
                ).encode("ascii")
            self.send_response(200)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        self.send_response(404)
        self.end_headers()

    def log_message(self, *args):
        pass


def main():
    server = ThreadingHTTPServer((HOST, PORT), Handler)
    server.daemon_threads = True
    print("[bb8-context] listening on http://%s:%d/context" % (HOST, PORT), flush=True)
    server.serve_forever()


if __name__ == "__main__":
    main()
