# -*- coding: utf-8 -*-
"""BB-8 P2 最新视频帧源（纯标准库，可运行于 bridge 的 Python 3.11 venv2）。

设计要点：
- 单后台线程持有唯一一条 :81/stream 连接，持续解 MJPEG，写入线程安全的 FrameStore。
- 与 P1 观察器共享 Windows 命名互斥体契约 Local\\BB8VisionObserverP1：
  拿不到互斥体就不建立第二条视频连接，状态置 mutex_busy，调用方回退现有 vision_look。
- 帧时间戳用 time.monotonic()（算帧龄）与 time.time()（日志），收到完整帧时打点。
- 过期帧直接拒绝（get(max_age_ms)），断流/超时有界重连，超过上限停止并回退。
- 本模块不修改 P1 任何文件；只复用 OS 互斥体名字这一契约。
"""
import os
import socket
import threading
import time

MUTEX_NAME = "Local\\BB8VisionObserverP1"
_ERROR_ALREADY_EXISTS = 183
SOI = b"\xff\xd8"
EOI = b"\xff\xd9"
MAX_HEADER_BYTES = 16384


class MutexBusy(RuntimeError):
    pass


class StreamError(RuntimeError):
    pass


class _Mutex:
    def __init__(self, name):
        self.name = name
        self._handle = None

    def acquire(self):
        if os.name != "nt":
            return
        import ctypes
        from ctypes import wintypes
        k32 = ctypes.WinDLL("kernel32", use_last_error=True)
        k32.CreateMutexW.restype = wintypes.HANDLE
        k32.CreateMutexW.argtypes = (wintypes.LPVOID, wintypes.BOOL, wintypes.LPCWSTR)
        k32.CloseHandle.argtypes = (wintypes.HANDLE,)
        h = k32.CreateMutexW(None, True, self.name)
        err = ctypes.get_last_error()
        if not h:
            raise RuntimeError("CreateMutexW 失败 err=%d，拒绝在无互斥保护下拉流" % err)
        if err == _ERROR_ALREADY_EXISTS:
            k32.CloseHandle(h)
            raise MutexBusy("命名互斥体已被占用（P1 观察器或另一个 P2 正在拉流）")
        self._handle = h

    def release(self):
        if self._handle is None:
            return
        try:
            import ctypes
            from ctypes import wintypes
            k32 = ctypes.WinDLL("kernel32", use_last_error=True)
            k32.ReleaseMutex.argtypes = (wintypes.HANDLE,)
            k32.CloseHandle.argtypes = (wintypes.HANDLE,)
            try:
                k32.ReleaseMutex(self._handle)
            except Exception:
                pass
            k32.CloseHandle(self._handle)
        except Exception:
            pass
        self._handle = None


def scan_jpeg_end(buf, start=0):
    """按 JPEG marker 段长找真 EOI。数据不足→None；结构非法→-1。"""
    n = len(buf)
    i = start + 2
    while True:
        if i + 1 >= n:
            return None
        if buf[i] != 0xFF:
            return -1
        m = buf[i + 1]
        if m == 0xD9:
            return i + 2
        if m in (0xD8, 0x00):
            return -1
        if m == 0x01 or 0xD0 <= m <= 0xD7:
            i += 2
            continue
        if m == 0xFF:
            i += 1
            continue
        if i + 4 > n:
            return None
        seglen = (buf[i + 2] << 8) | buf[i + 3]
        if seglen < 2:
            return -1
        if m == 0xDA:                       # SOS：熵编码数据
            j = i + 2 + seglen
            while True:
                if j + 1 >= n:
                    return None
                if buf[j] == 0xFF:
                    nx = buf[j + 1]
                    if nx == 0x00 or 0xD0 <= nx <= 0xD7:
                        j += 2
                        continue
                    if nx == 0xFF:
                        j += 1
                        continue
                    i = j
                    break
                j += 1
        else:
            i += 2 + seglen
            if i > n:
                return None


class SourceConfig:
    def __init__(self, host=None, port=81, path="/stream", connect_timeout=2.0,
                 read_timeout=1.0, stall_timeout=3.0, max_frame_bytes=262144,
                 max_age_ms=800, max_attempts=5, backoff_s=0.2,
                 mutex_name=MUTEX_NAME):
        if not host:
            host = os.environ.get("BB8_P2_CAM_HOST") or "192.168.1.8"
            cam_url = os.environ.get("BB8_CAM_URL", "")
            if cam_url:
                try:
                    from urllib.parse import urlsplit
                    host = urlsplit(cam_url).hostname or host
                except Exception:
                    pass
        self.host = str(host)
        self.port = int(port)
        self.path = str(path)
        self.connect_timeout = float(connect_timeout)
        self.read_timeout = float(read_timeout)
        self.stall_timeout = float(stall_timeout)
        self.max_frame_bytes = int(max_frame_bytes)
        self.max_age_ms = float(max_age_ms)
        self.max_attempts = int(max_attempts)
        self.backoff_s = float(backoff_s)
        self.mutex_name = str(mutex_name)


class FrameStore:
    """线程安全的最新帧缓存。get() 返回 (jpeg, age_ms, seq) 或 None。"""

    def __init__(self):
        self._lock = threading.Lock()
        self._jpeg = None
        self._mono = None
        self._wall = None
        self._seq = 0

    def put(self, jpeg):
        now = time.monotonic()
        with self._lock:
            self._jpeg = bytes(jpeg)
            self._mono = now
            self._wall = time.time()
            self._seq += 1
            return self._seq

    def get(self, max_age_ms):
        with self._lock:
            if self._jpeg is None:
                return None
            age_ms = (time.monotonic() - self._mono) * 1000.0
            if age_ms > float(max_age_ms) or age_ms < 0:
                return None
            return self._jpeg, age_ms, self._seq

    def stats(self):
        with self._lock:
            return {"has_frame": self._jpeg is not None, "seq": self._seq,
                    "wall_ts": self._wall}


class _Client:
    """极简 MJPEG 客户端：一次连接，持续取帧。"""

    def __init__(self, cfg):
        self.cfg = cfg
        self.sock = None
        self.buf = b""
        self.last_frame_mono = time.monotonic()
        self.corrupt_resyncs = 0

    def open(self):
        s = socket.create_connection((self.cfg.host, self.cfg.port),
                                     timeout=self.cfg.connect_timeout)
        s.settimeout(self.cfg.read_timeout)
        req = ("GET %s HTTP/1.1\r\nHost: %s:%d\r\nConnection: close\r\n\r\n"
               % (self.cfg.path, self.cfg.host, self.cfg.port))
        s.sendall(req.encode("ascii"))
        self.sock = s
        self._read_headers()
        self.last_frame_mono = time.monotonic()

    def close(self):
        s, self.sock = self.sock, None
        if s is None:
            return
        try:
            s.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass
        try:
            s.close()
        except OSError:
            pass

    def _read_headers(self):
        buf = b""
        while b"\r\n\r\n" not in buf:
            if len(buf) > MAX_HEADER_BYTES:
                raise StreamError("响应头超过 %d 字节" % MAX_HEADER_BYTES)
            chunk = self.sock.recv(4096)
            if not chunk:
                raise StreamError("连上后被关闭（无响应头）")
            buf += chunk
        head, _, rest = buf.partition(b"\r\n\r\n")
        if " 200" not in head.decode("latin-1", "replace").split("\r\n")[0]:
            raise StreamError("HTTP 状态不是 200")
        ctype = ""
        for line in head.decode("latin-1", "replace").split("\r\n")[1:]:
            if line.lower().startswith("content-type:"):
                ctype = line.split(":", 1)[1].strip()
        if "multipart" not in ctype.lower():
            raise StreamError("Content-Type 不是 multipart：%r" % ctype)
        self.buf = rest

    def read_frame(self):
        while True:
            frame = self._extract()
            if frame is not None:
                self.last_frame_mono = time.monotonic()
                return frame
            remaining = self.cfg.stall_timeout - (time.monotonic() - self.last_frame_mono)
            if remaining <= 0:
                raise StreamError("stall_timeout %.1fs 内没有完整帧" % self.cfg.stall_timeout)
            try:
                self.sock.settimeout(max(0.05, min(self.cfg.read_timeout, remaining)))
                chunk = self.sock.recv(65536)
            except socket.timeout:
                raise StreamError("recv 超时 %.1fs" % self.cfg.read_timeout)
            if not chunk:
                raise StreamError("流被对端关闭")
            self.buf += chunk

    def _extract(self):
        buf = self.buf
        start = buf.find(SOI)
        if start < 0:
            if len(buf) > 4096:
                self.buf = buf[-1:]
            return None
        if start > 0:
            buf = buf[start:]
            self.buf = buf
        end = scan_jpeg_end(buf, 0)
        if end is None:
            if len(buf) > self.cfg.max_frame_bytes:
                self.corrupt_resyncs += 1
                self.buf = buf[2:]
            return None
        if end < 0:
            self.corrupt_resyncs += 1
            self.buf = buf[2:]
            return None
        frame = buf[:end]
        self.buf = buf[end:]
        if len(frame) > self.cfg.max_frame_bytes or len(frame) < 64:
            self.corrupt_resyncs += 1
            raise StreamError("帧长异常 %d 字节" % len(frame))
        return frame


class FrameSource:
    """后台单连接帧源。start() 失败（互斥体被占）时不建连接。"""

    def __init__(self, cfg=None):
        self.cfg = cfg or SourceConfig()
        self.store = FrameStore()
        self._mutex = _Mutex(self.cfg.mutex_name)
        self._stop = threading.Event()
        self._thread = None
        self._lock = threading.Lock()
        self.status = "new"
        self.attempts = 0
        self.frames_total = 0
        self.last_error = ""

    def ensure_started(self):
        with self._lock:
            if self._thread is not None:
                return True
            try:
                self._mutex.acquire()
            except MutexBusy as exc:
                self.status = "mutex_busy"
                self.last_error = str(exc)
                return False
            except Exception as exc:
                self.status = "mutex_error"
                self.last_error = str(exc)
                try:
                    self._mutex.release()
                except Exception:
                    pass
                return False
            self.status = "starting"
            self._stop.clear()
            self._thread = threading.Thread(target=self._run, name="bb8-p2-frame-reader",
                                            daemon=True)
            self._thread.start()
            return True

    def _run(self):
        client = None
        while not self._stop.is_set():
            try:
                if client is None:
                    client = _Client(self.cfg)
                    client.open()
                    self.attempts = 0
                    self.status = "streaming"
                jpeg = client.read_frame()
                self.store.put(jpeg)
                self.frames_total += 1
            except Exception as exc:
                self.last_error = str(exc)
                if client is not None:
                    client.close()
                    client = None
                if self.attempts >= self.cfg.max_attempts:
                    self.status = "failed"
                    break
                self.attempts += 1
                delay = min(self.cfg.backoff_s * (2 ** (self.attempts - 1)), 5.0)
                self._stop.wait(delay)
        if client is not None:
            client.close()
        self._mutex.release()
        if self.status not in ("failed",):
            self.status = "stopped"

    def get(self, max_age_ms=None):
        """返回 (jpeg, age_ms, seq)；无帧/过期/未启动均返回 None，调用方必须回退。"""
        if not self.ensure_started():
            return None
        return self.store.get(self.cfg.max_age_ms if max_age_ms is None else max_age_ms)

    def stats(self):
        with self._lock:
            return {"status": self.status, "attempts": self.attempts,
                    "frames_total": self.frames_total, "last_error": self.last_error,
                    "store": self.store.stats()}

    def stop(self):
        self._stop.set()
        t, self._thread = self._thread, None
        if t is not None:
            t.join(timeout=3.0)


_global = None
_global_lock = threading.Lock()


def configure(cfg=None, **kwargs):
    """重置全局帧源（测试用）；生产只在首次 get_global() 时按环境构造。"""
    global _global
    with _global_lock:
        if _global is not None:
            _global.stop()
        _global = cfg or SourceConfig(**kwargs)
    return _global


def get_global():
    global _global
    with _global_lock:
        if _global is None:
            _global = FrameSource(SourceConfig())
        return _global
