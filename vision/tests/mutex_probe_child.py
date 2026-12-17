# -*- coding: utf-8 -*-
"""真实 Windows 跨进程互斥体探针（子进程用）。

用法：python mutex_probe_child.py <mutex_name>
输出：OK <state> 或 BUSY <reason>；不连接摄像头、不启动观察器。
"""
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from p2_frame_source import MutexBusy, _Mutex  # noqa: E402

if __name__ == "__main__":
    m = _Mutex(sys.argv[1])
    try:
        state = m.acquire_in_current_thread(200)
        m.release_owned()
        print("OK %s" % state)
    except MutexBusy as exc:
        print("BUSY %s" % exc)
    except Exception as exc:  # noqa: BLE001
        print("ERROR %s: %s" % (type(exc).__name__, exc))
