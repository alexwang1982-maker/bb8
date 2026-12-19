# -*- coding: utf-8 -*-
"""BB-8 P2 最新帧只读适配器：只读 P1 发布的共享最新帧。

边界：
- P1 是唯一摄像头采集者；本模块不建立任何网络连接、不创建后台采集线程、
  不创建或等待任何 P1 命名互斥体。
- 从固定的 P1 文件路径独立加载 latest_frame_io，调用其 read_latest_frame()
  读取共享文件；不修改全局 sys.path，不占用 observer/tests 等通用顶层模块名。
- 有界等待，失败返回 None 并记录 last_reason。
"""
import importlib.util
import os
import sys
import threading

_VISION_OBSERVER_DIR = os.path.join(
    os.path.dirname(os.path.abspath(__file__)), "vision", "observer")
_LATEST_FRAME_IO_PATH = os.path.join(_VISION_OBSERVER_DIR, "latest_frame_io.py")
_P2_IO_MODULE_NAME = "_bb8_p2_latest_frame_io"


def _load_latest_frame_io():
    """从固定 P1 文件路径独立加载 latest_frame_io 模块。

    不使用 sys.path.insert，因此不会把 vision 目录注入 Bridge 全局 sys.path；
    以私有模块名注册，因此不占用 observer/tests 命名空间，也不受 sys.modules
    中同名 observer 冲突影响。latest_frame_io 全为绝对标准库导入、无包内相对
    导入，因此可以脱离 observer 包安全加载。
    """
    path = _LATEST_FRAME_IO_PATH
    spec = importlib.util.spec_from_file_location(_P2_IO_MODULE_NAME, path)
    if spec is None or spec.loader is None:
        raise ImportError("p2: 无法从 %s 构建 latest_frame_io 加载器" % path)
    module = importlib.util.module_from_spec(spec)
    prev = sys.modules.get(_P2_IO_MODULE_NAME)
    sys.modules[_P2_IO_MODULE_NAME] = module
    try:
        spec.loader.exec_module(module)
    except BaseException:
        if prev is None:
            sys.modules.pop(_P2_IO_MODULE_NAME, None)
        else:
            sys.modules[_P2_IO_MODULE_NAME] = prev
        raise
    return module


_io = _load_latest_frame_io()
FrameUnavailable = _io.FrameUnavailable
read_latest_frame = _io.read_latest_frame

DEFAULT_SHARED_FRAME = r"G:\BB8\data\vision\latest_frame.bin"
SHARED_FRAME_ENV = "BB8_P1_SHARED_FRAME"
WAIT_MS_ENV = "BB8_P2_FRAME_WAIT_MS"
DEFAULT_MAX_AGE_MS = 800.0
MAX_WAIT_MS = 2000.0


class LatestFrameReader:
    """P1 共享最新帧只读适配器。get() 返回 (jpeg, age_ms, seq) 或 None。"""

    def __init__(self, path=None, max_age_ms=DEFAULT_MAX_AGE_MS, wait_ms=None,
                 require_alive=True):
        self.path = str(path or os.environ.get(SHARED_FRAME_ENV) or DEFAULT_SHARED_FRAME)
        self.max_age_ms = float(max_age_ms)
        if wait_ms is None:
            try:
                wait_ms = float(os.environ.get(WAIT_MS_ENV, "0"))
            except (TypeError, ValueError):
                wait_ms = 0.0
        # 有界等待：禁止无界阻塞
        self.wait_ms = min(max(0.0, float(wait_ms)), MAX_WAIT_MS)
        self.require_alive = bool(require_alive)
        self._lock = threading.Lock()
        self.last_reason = ""
        self.last_error = ""
        self.last_age_ms = None
        self.last_seq = None

    @property
    def status(self):
        return self.last_reason or "ok"

    def _record(self, reason, error=""):
        with self._lock:
            self.last_reason = str(reason)
            self.last_error = str(error)

    def get(self, max_age_ms=None):
        """返回 (jpeg, age_ms, seq) 或 None；失败原因写入 last_reason。"""
        limit = self.max_age_ms if max_age_ms is None else float(max_age_ms)
        try:
            fr = read_latest_frame(
                self.path, max_age_ms=limit, timeout_ms=self.wait_ms,
                require_alive=self.require_alive)
        except FrameUnavailable as exc:
            self._record(exc.reason, exc.detail)
            return None
        except Exception as exc:
            self._record("exception", repr(exc))
            return None
        with self._lock:
            self.last_reason = ""
            self.last_error = ""
            self.last_age_ms = fr.age_ms
            self.last_seq = fr.seq
        return (fr.jpeg, fr.age_ms, fr.seq)

    def stats(self):
        with self._lock:
            return {
                "path": self.path,
                "last_reason": self.last_reason,
                "last_error": self.last_error,
                "last_age_ms": self.last_age_ms,
                "last_seq": self.last_seq,
                "max_age_ms": self.max_age_ms,
                "wait_ms": self.wait_ms,
            }


_global = None
_global_lock = threading.Lock()


def configure(reader=None, **kwargs):
    """测试/部署注入：替换全局 Reader（不启动任何线程）。"""
    global _global
    with _global_lock:
        _global = reader if reader is not None else LatestFrameReader(**kwargs)
    return _global


def get_global():
    global _global
    with _global_lock:
        if _global is None:
            _global = LatestFrameReader()
        return _global
