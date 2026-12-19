# -*- coding: utf-8 -*-
"""P1 跨进程共享最新帧（单槽、原子替换、只读校验）。

设计要点：
- 只有 P1 写入（LatestFramePublisher 单后台线程）；消费者只读文件。
- 每次发布写同目录临时文件 → flush+fsync → os.replace 覆盖固定路径；
  固定路径永远只保留最新一帧，不形成队列。
- 读端校验 magic/version/长度/sha256/JPEG 边界，并检查 tick 新鲜度、
  boot_id 与生产者进程存活（pid + 进程创建 FILETIME）。
- 生产者异常退出后文件可能残留，但读者会因进程死亡 / tick 过期拒绝，
  不把旧帧当新鲜帧。
- 本模块仅标准库；不连接摄像头、不涉及 CameraGate。
"""
from __future__ import annotations

import ctypes
import hashlib
import os
import struct
import threading
import time
import uuid
from ctypes import wintypes
from dataclasses import dataclass
from typing import Optional

MAGIC = b"BB8FRM01"
VERSION = 1
FORMAT_JPEG = 1
FORMAT_NAME = "jpeg"
MAX_FRAME_BYTES = 4 * 1024 * 1024
MAX_FILE_BYTES = MAX_FRAME_BYTES + 4096

# magic, version, header_len, seq, tick_ms, ts_wall_ms, boot_id,
# width, height, format, data_len, sha256, pid, start_filetime, session_id
HEADER = struct.Struct("<8sIIQQQqIIII32sIQI")
assert HEADER.size == 112

PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
SYNCHRONIZE = 0x00100000
WAIT_OBJECT_0 = 0x00000000
WAIT_TIMEOUT = 0x00000102


class FrameFormatError(ValueError):
    """共享帧数据格式非法。"""


class FrameUnavailable(RuntimeError):
    """共享帧不可用。reason: missing/io_error/malformed/stale/producer_dead/timeout。"""

    def __init__(self, reason: str, detail: str = "") -> None:
        self.reason = reason
        self.detail = detail
        super().__init__("%s%s" % (reason, (": " + detail) if detail else ""))


@dataclass(frozen=True)
class SharedFrame:
    seq: int
    tick_ms: int
    ts_wall: float
    boot_id: int
    width: int
    height: int
    format: str
    jpeg: bytes
    sha256: str
    publisher_pid: int
    publisher_start_filetime: int
    session_id: int
    age_ms: Optional[float] = None


_K32 = None
_OWNER_LOCK = threading.Lock()
_ACTIVE_OWNERS = {}  # abs_path -> token（仅本进程；跨进程用 .owner 文件）
PROC_ALIVE = "ALIVE"
PROC_DEAD = "DEAD"
PROC_UNKNOWN = "UNKNOWN"
ERROR_ACCESS_DENIED = 5
ERROR_INVALID_PARAMETER = 87
ERROR_NOT_FOUND = 1168


def _owner_path(path: str) -> str:
    return os.path.abspath(path) + ".owner"


def _read_owner_state(path: str):
    """返回 (state, data)：OK / MISSING / CORRUPT / UNREADABLE。

    不预先用 os.path.exists 判断缺失：只有 open 明确抛 FileNotFoundError
    才是 MISSING；权限/其他 I/O 错误一律 UNREADABLE，禁止接管。
    """
    p = _owner_path(path)
    try:
        fh = open(p, "r", encoding="utf-8")
    except FileNotFoundError:
        return "MISSING", None
    except PermissionError:
        return "UNREADABLE", None
    except OSError:
        return "UNREADABLE", None
    try:
        with fh:
            d = __import__("json").load(fh)
    except ValueError:
        return "CORRUPT", None
    except OSError:
        return "UNREADABLE", None
    if not isinstance(d, dict):
        return "CORRUPT", d
    token = d.get("token")
    pid = d.get("pid")
    ft = d.get("start_filetime")
    if not isinstance(token, str) or not token:
        return "CORRUPT", d
    if not isinstance(pid, int) or isinstance(pid, bool) or pid <= 0:
        return "CORRUPT", d
    if not isinstance(ft, int) or isinstance(ft, bool) or ft <= 0:
        return "CORRUPT", d
    return "OK", d


def _read_owner(path: str):
    state, data = _read_owner_state(path)
    return data if state == "OK" else None


def _pid_state(pid: int, start_filetime: int) -> str:
    """进程三态；只有确证退出返回 DEAD，权限/API/身份异常一律 UNKNOWN。"""
    if os.name != "nt" or int(pid or 0) <= 0 or int(start_filetime or 0) <= 0:
        return PROC_UNKNOWN
    k32 = _kernel32()
    h = k32.OpenProcess(0x1000 | 0x00100000, False, int(pid))
    if not h:
        err = ctypes.get_last_error()
        if err in (ERROR_INVALID_PARAMETER, ERROR_NOT_FOUND):
            return PROC_DEAD
        return PROC_UNKNOWN
    try:
        wait = k32.WaitForSingleObject(h, 0)
        if wait == WAIT_OBJECT_0:
            state = PROC_DEAD
        elif wait == WAIT_TIMEOUT:
            state = PROC_ALIVE
        else:
            return PROC_UNKNOWN
        c, e, k, u = (wintypes.FILETIME() for _ in range(4))
        if not k32.GetProcessTimes(h, ctypes.byref(c), ctypes.byref(e),
                                   ctypes.byref(k), ctypes.byref(u)):
            return PROC_UNKNOWN
        ft = (int(c.dwHighDateTime) << 32) | int(c.dwLowDateTime)
        if ft != int(start_filetime):
            return PROC_UNKNOWN
        return state
    finally:
        try:
            k32.CloseHandle(h)
        except Exception:
            pass


def _write_owner(path: str, token: str) -> None:
    p = _owner_path(path)
    tmp = "%s.tmp.%d.%d" % (p, os.getpid(), time.time_ns())
    d = {"token": token, "pid": os.getpid(), "start_filetime": 0}
    ft, _sid = get_process_identity(os.getpid())
    d["start_filetime"] = ft
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC | getattr(os, "O_BINARY", 0), 0o600)
    try:
        os.write(fd, __import__("json").dumps(d).encode("utf-8"))
        os.fsync(fd)
    finally:
        os.close(fd)
    os.replace(tmp, p)


def _kernel32():
    global _K32
    if _K32 is None:
        k32 = ctypes.WinDLL("kernel32", use_last_error=True)
        k32.GetTickCount64.restype = ctypes.c_ulonglong
        k32.GetTickCount64.argtypes = ()
        k32.OpenProcess.restype = wintypes.HANDLE
        k32.OpenProcess.argtypes = (wintypes.DWORD, wintypes.BOOL, wintypes.DWORD)
        k32.CloseHandle.restype = wintypes.BOOL
        k32.CloseHandle.argtypes = (wintypes.HANDLE,)
        k32.GetProcessTimes.restype = wintypes.BOOL
        k32.GetProcessTimes.argtypes = (
            wintypes.HANDLE,
            ctypes.POINTER(wintypes.FILETIME),
            ctypes.POINTER(wintypes.FILETIME),
            ctypes.POINTER(wintypes.FILETIME),
            ctypes.POINTER(wintypes.FILETIME),
        )
        k32.WaitForSingleObject.restype = wintypes.DWORD
        k32.WaitForSingleObject.argtypes = (wintypes.HANDLE, wintypes.DWORD)
        k32.ProcessIdToSessionId.restype = wintypes.BOOL
        k32.ProcessIdToSessionId.argtypes = (wintypes.DWORD, ctypes.POINTER(wintypes.DWORD))
        k32.CreateFileW.restype = wintypes.HANDLE
        k32.CreateFileW.argtypes = (wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD,
                                    wintypes.LPVOID, wintypes.DWORD, wintypes.DWORD,
                                    wintypes.HANDLE)
        k32.ReadFile.restype = wintypes.BOOL
        k32.ReadFile.argtypes = (wintypes.HANDLE, wintypes.LPVOID, wintypes.DWORD,
                                 ctypes.POINTER(wintypes.DWORD), wintypes.LPVOID)
        _K32 = k32
    return _K32


def _io_lock_path(path: str) -> str:
    return os.path.abspath(path) + ".lock"


def _acquire_io_lock(path: str, timeout_ms: int):
    """跨 Session 锁：对 <path>.lock 做独占打开，不依赖 Local\\ 命名空间。"""
    k32 = _kernel32()
    lock_path = _io_lock_path(path)
    try:
        os.makedirs(os.path.dirname(lock_path), exist_ok=True)
    except OSError:
        pass
    generic_read = 0x80000000
    generic_write = 0x40000000
    open_always = 4
    attr_normal = 0x80
    invalid = ctypes.c_void_p(-1).value
    deadline = time.monotonic() + max(0, int(timeout_ms)) / 1000.0
    while True:
        h = k32.CreateFileW(lock_path, generic_read | generic_write, 0, None,
                            open_always, attr_normal, None)
        if h and h != invalid and h != -1:
            return h
        err = ctypes.get_last_error()
        if err == 5:  # ERROR_ACCESS_DENIED：权限/ACL/拒绝访问，不是锁竞争
            raise OSError(err, "CreateFileW lock failed: access denied")
        if err != 32:  # 仅 ERROR_SHARING_VIOLATION 可重试；33 等其他错误立即失败
            raise OSError(err, "CreateFileW lock failed")
        if time.monotonic() >= deadline:
            return None
        time.sleep(0.002)


def _release_io_lock(handle) -> None:
    if not handle:
        return
    _kernel32().CloseHandle(handle)


def _read_file_shared(path: str, max_bytes: int) -> bytes:
    """读取共享帧文件；Windows 下允许并发删除/替换（FILE_SHARE_DELETE）。"""
    if os.name != "nt":
        with open(path, "rb") as fh:
            return fh.read(max_bytes + 1)
    k32 = _kernel32()
    generic_read = 0x80000000
    share_read_write_delete = 0x1 | 0x2 | 0x4
    open_existing = 3
    attr_normal = 0x80
    h = k32.CreateFileW(path, generic_read, share_read_write_delete, None,
                        open_existing, attr_normal, None)
    invalid = ctypes.c_void_p(-1).value
    if not h or h == invalid or h == -1:
        err = ctypes.get_last_error()
        if err in (2, 3):
            raise FileNotFoundError(path)
        raise OSError(err, "CreateFileW failed")
    try:
        chunks = []
        total = 0
        buf = ctypes.create_string_buffer(65536)
        n = wintypes.DWORD()
        while total <= max_bytes:
            if not k32.ReadFile(h, buf, len(buf), ctypes.byref(n), None):
                err = ctypes.get_last_error()
                raise OSError(err, "ReadFile failed")
            if n.value == 0:
                break
            chunks.append(buf.raw[:n.value])
            total += n.value
        return b"".join(chunks)
    finally:
        k32.CloseHandle(h)


def now_tick_ms() -> int:
    """系统级单调 tick（毫秒，跨进程可比；Windows 为 GetTickCount64）。"""
    if os.name == "nt":
        return int(_kernel32().GetTickCount64())
    return time.monotonic_ns() // 1_000_000


def current_boot_id(tick_ms: Optional[int] = None) -> int:
    """启动标识：wall_ms - tick_ms（跨进程一致；重启后显著变化）。"""
    tick = now_tick_ms() if tick_ms is None else int(tick_ms)
    return int(time.time() * 1000) - tick


def _filetime_to_int(ft) -> int:
    return (int(ft.dwHighDateTime) << 32) | int(ft.dwLowDateTime)


def get_process_identity(pid: int) -> tuple:
    """返回 (start_filetime, session_id)；失败返回 (0, 0)。"""
    if os.name != "nt":
        return (0, 0)
    k32 = _kernel32()
    h = k32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, int(pid))
    if not h:
        return (0, 0)
    try:
        c = wintypes.FILETIME()
        e = wintypes.FILETIME()
        k = wintypes.FILETIME()
        u = wintypes.FILETIME()
        if not k32.GetProcessTimes(h, ctypes.byref(c), ctypes.byref(e),
                                   ctypes.byref(k), ctypes.byref(u)):
            return (0, 0)
        ft = _filetime_to_int(c)
        sid = wintypes.DWORD()
        if not k32.ProcessIdToSessionId(int(pid), ctypes.byref(sid)):
            sid_val = 0
        else:
            sid_val = int(sid.value)
        return (ft, sid_val)
    finally:
        k32.CloseHandle(h)


def is_process_alive(pid: int, start_filetime: int = 0) -> bool:
    """进程存活且创建时间匹配（防 PID 复用）。"""
    if pid <= 0:
        return False
    if os.name != "nt":
        try:
            os.kill(pid, 0)
            return True
        except OSError:
            return False
    k32 = _kernel32()
    h = k32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION | SYNCHRONIZE, False, int(pid))
    if not h:
        return False
    try:
        r = k32.WaitForSingleObject(h, 0)
        if r != WAIT_TIMEOUT:
            return False
        if start_filetime:
            c = wintypes.FILETIME()
            e = wintypes.FILETIME()
            k = wintypes.FILETIME()
            u = wintypes.FILETIME()
            if not k32.GetProcessTimes(h, ctypes.byref(c), ctypes.byref(e),
                                       ctypes.byref(k), ctypes.byref(u)):
                return False
            if _filetime_to_int(c) != int(start_filetime):
                return False
        return True
    finally:
        k32.CloseHandle(h)


def pack_frame(*, seq: int, jpeg: bytes, ts_wall: float, width: int, height: int,
               tick_ms: Optional[int] = None, boot_id: Optional[int] = None,
               pid: Optional[int] = None, start_filetime: Optional[int] = None,
               session_id: Optional[int] = None) -> bytes:
    if not isinstance(jpeg, (bytes, bytearray)) or not jpeg:
        raise ValueError("jpeg 必须是非空 bytes")
    data = bytes(jpeg)
    if len(data) > MAX_FRAME_BYTES:
        raise ValueError("帧数据超过上限")
    if int(width) <= 0 or int(height) <= 0:
        raise ValueError("宽高必须为正整数")
    tick = now_tick_ms() if tick_ms is None else int(tick_ms)
    bid = current_boot_id(tick) if boot_id is None else int(boot_id)
    if pid is None or start_filetime is None or session_id is None:
        ft, sid = get_process_identity(os.getpid())
        pid = os.getpid() if pid is None else pid
        start_filetime = ft if start_filetime is None else start_filetime
        session_id = sid if session_id is None else session_id
    digest = hashlib.sha256(data).digest()
    header = HEADER.pack(
        MAGIC, VERSION, HEADER.size, int(seq), tick, int(round(float(ts_wall) * 1000)),
        bid, int(width), int(height), FORMAT_JPEG, len(data), digest,
        int(pid), int(start_filetime), int(session_id))
    return header + data


def unpack_frame(raw: bytes) -> SharedFrame:
    if not isinstance(raw, (bytes, bytearray)):
        raise FrameFormatError("not_bytes")
    if len(raw) < HEADER.size:
        raise FrameFormatError("too_short")
    fields = HEADER.unpack_from(raw, 0)
    (magic, version, header_len, seq, tick_ms, ts_wall_ms, boot_id,
     width, height, fmt, data_len, digest, pid, ft, sid) = fields
    if magic != MAGIC:
        raise FrameFormatError("bad_magic")
    if version != VERSION:
        raise FrameFormatError("bad_version")
    if header_len != HEADER.size:
        raise FrameFormatError("bad_header_len")
    if data_len != len(raw) - HEADER.size:
        raise FrameFormatError("bad_data_len")
    if fmt != FORMAT_JPEG:
        raise FrameFormatError("bad_format")
    if width <= 0 or height <= 0:
        raise FrameFormatError("bad_dimensions")
    payload = bytes(raw[HEADER.size:])
    if hashlib.sha256(payload).digest() != digest:
        raise FrameFormatError("bad_sha256")
    if not payload.startswith(b"\xff\xd8") or not payload.endswith(b"\xff\xd9"):
        raise FrameFormatError("not_jpeg")
    return SharedFrame(
        seq=int(seq), tick_ms=int(tick_ms), ts_wall=ts_wall_ms / 1000.0,
        boot_id=int(boot_id), width=int(width), height=int(height),
        format=FORMAT_NAME, jpeg=payload, sha256=digest.hex(),
        publisher_pid=int(pid), publisher_start_filetime=int(ft), session_id=int(sid))


def atomic_write_bytes(path: str, data: bytes, retries: int = 50, delay_s: float = 0.002) -> None:
    directory = os.path.dirname(os.path.abspath(path))
    os.makedirs(directory, exist_ok=True)
    tmp = "%s.tmp.%d.%d.%d" % (path, os.getpid(), threading.get_ident(), time.time_ns())
    flags = os.O_WRONLY | os.O_CREAT | os.O_TRUNC | getattr(os, "O_BINARY", 0)
    fd = None
    try:
        fd = os.open(tmp, flags, 0o600)
        view = memoryview(data)
        while view:
            n = os.write(fd, view)
            if n <= 0:
                raise OSError("short write")
            view = view[n:]
        os.fsync(fd)
        os.close(fd)
        fd = None
        lock = None
        locked = (os.name == "nt")
        if locked:
            lock = _acquire_io_lock(path, 1000)
            if lock is None:
                raise OSError("latest frame io lock busy")
        try:
            last_exc = None
            for _ in range(max(1, int(retries))):
                try:
                    os.replace(tmp, path)
                    return
                except OSError as exc:
                    last_exc = exc
                    time.sleep(delay_s)
            raise last_exc if last_exc is not None else OSError("replace failed")
        finally:
            if locked and lock is not None:
                _release_io_lock(lock)
    finally:
        if fd is not None:
            try:
                os.close(fd)
            except OSError:
                pass
        try:
            if os.path.exists(tmp):
                os.unlink(tmp)
        except OSError:
            pass


def write_latest_frame(path: str, *, seq: int, jpeg: bytes, ts_wall: float,
                       width: int, height: int, **kwargs) -> None:
    atomic_write_bytes(path, pack_frame(seq=seq, jpeg=jpeg, ts_wall=ts_wall,
                                        width=width, height=height, **kwargs))


def read_latest_frame(path: str, max_age_ms: float = 800.0, *,
                      timeout_ms: float = 0.0, require_alive: bool = True,
                      now_tick: Optional[int] = None,
                      now_boot_id: Optional[int] = None) -> SharedFrame:
    """读取并校验最新帧；失败抛 FrameUnavailable（含明确 reason）。"""
    deadline = time.monotonic() + max(0.0, float(timeout_ms)) / 1000.0
    last_reason = "missing"
    while True:
        raw = None
        read_failed = None
        if os.name == "nt":
            lock = _acquire_io_lock(path, 500)
            if lock is None:
                read_failed = "io_error"
            else:
                try:
                    raw = _read_file_shared(path, MAX_FILE_BYTES)
                except FileNotFoundError:
                    read_failed = "missing"
                except OSError:
                    read_failed = "io_error"
                finally:
                    _release_io_lock(lock)
        else:
            try:
                raw = _read_file_shared(path, MAX_FILE_BYTES)
            except FileNotFoundError:
                read_failed = "missing"
            except OSError:
                read_failed = "io_error"
        if read_failed is not None:
            last_reason = read_failed
        else:
            if len(raw) > MAX_FILE_BYTES:
                raise FrameUnavailable("malformed", "file_too_large")
            try:
                frame = unpack_frame(raw)
            except FrameFormatError as exc:
                raise FrameUnavailable("malformed", str(exc))
            cur_tick = now_tick_ms() if now_tick is None else int(now_tick)
            cur_boot = current_boot_id(cur_tick) if now_boot_id is None else int(now_boot_id)
            age = cur_tick - frame.tick_ms
            if age < -500 or age > float(max_age_ms):
                last_reason = "stale"
            elif abs(cur_boot - frame.boot_id) > 300000:
                last_reason = "stale"
            elif require_alive and not is_process_alive(
                    frame.publisher_pid, frame.publisher_start_filetime):
                raise FrameUnavailable("producer_dead", "pid=%d" % frame.publisher_pid)
            else:
                object.__setattr__(frame, "age_ms", float(max(0, age)))
                return frame
        if float(timeout_ms) <= 0 or time.monotonic() >= deadline:
            if float(timeout_ms) > 0 and last_reason in ("missing", "stale", "io_error"):
                raise FrameUnavailable("timeout", "last=%s" % last_reason)
            raise FrameUnavailable(last_reason, "path=%s" % path)
        time.sleep(0.01)


class LatestFramePublisher:
    """P1 独占写入者：单槽保存最新待发布帧，后台线程原子写文件。

    publish() 只做锁内替换单槽，不执行 I/O，不阻塞采集线程；
    新帧覆盖旧帧，不排队。
    """

    def __init__(self, path: str, logger=None) -> None:
        self.path = path
        self._log = logger
        self._cond = threading.Condition()
        self._pending = None
        self._stop = False
        self._closed = False
        self._thread: Optional[threading.Thread] = None
        self.close_complete: Optional[bool] = None
        self.close_timed_out: bool = False
        self._abs_path = os.path.abspath(path)
        self._token: Optional[str] = None

    @property
    def thread_alive(self) -> bool:
        t = self._thread
        return bool(t is not None and t.is_alive())

    def _owns_path(self) -> bool:
        """代次/所有权核验：磁盘 token 与自身 token 必须一致。"""
        if not self._token:
            return False
        with _OWNER_LOCK:
            if _ACTIVE_OWNERS.get(self._abs_path) != self._token:
                return False
            state, owner = _read_owner_state(self.path)
            return state == "OK" and owner.get("token") == self._token

    def _retire_owner(self) -> None:
        """删除 owner 前再次核验磁盘 token；无法确认所有权则不动文件。"""
        if not self._token:
            return
        with _OWNER_LOCK:
            if _ACTIVE_OWNERS.get(self._abs_path) != self._token:
                return
            state, owner = _read_owner_state(self.path)
            if state != "OK" or owner.get("token") != self._token:
                self._ACTIVE_OWNERS.pop(self._abs_path, None)
                self._token = None
                return
            _ACTIVE_OWNERS.pop(self._abs_path, None)
            try:
                os.unlink(_owner_path(self.path))
            except OSError:
                pass
            self._token = None

    def start(self) -> None:
        if self._thread is not None:
            return
        try:
            os.makedirs(os.path.dirname(os.path.abspath(self.path)), exist_ok=True)
        except OSError:
            pass
        # 跨进程原子认领：在独占 .lock 内完成“读 owner + 判定 + 写 owner”。
        claim_lock = _acquire_io_lock(self.path, 500)
        if claim_lock is None:
            raise RuntimeError("owner claim lock busy，拒绝启动 publisher")
        try:
            with _OWNER_LOCK:
                if _ACTIVE_OWNERS.get(self._abs_path) is not None:
                    raise RuntimeError("同进程已有活动 publisher，拒绝重复启动")
                state, owner = _read_owner_state(self.path)
                frame_exists = os.path.exists(self.path)
                if state in ("CORRUPT", "UNREADABLE"):
                    raise RuntimeError("owner 文件 %s，无法确认所有权，拒绝接管" % state)
                if state == "OK":
                    ps = _pid_state(int(owner.get("pid") or 0),
                                    int(owner.get("start_filetime") or 0))
                    if ps != PROC_DEAD:
                        raise RuntimeError("旧 publisher 状态 %s，拒绝接管" % ps)
                elif state == "MISSING" and frame_exists:
                    raise RuntimeError("帧文件存在但 owner 缺失，拒绝接管")
                self._token = uuid.uuid4().hex
                try:
                    _write_owner(self.path, self._token)
                except OSError as exc:
                    self._token = None
                    raise RuntimeError("owner 标记写入失败：%s" % exc)
                _ACTIVE_OWNERS[self._abs_path] = self._token
        finally:
            _release_io_lock(claim_lock)
        try:
            self._thread = threading.Thread(target=self._run, name="bb8-latest-frame-publisher",
                                            daemon=True)
            self._thread.start()
        except Exception:
            self._retire_owner()
            raise

    def publish(self, *, seq: int, jpeg: bytes, ts_wall: float,
                width: int, height: int) -> bool:
        item = (int(seq), jpeg, float(ts_wall), int(width), int(height))
        with self._cond:
            if self._closed:
                return False
            self._pending = item
            self._cond.notify()
        return True

    def _run(self) -> None:
        try:
            while True:
                with self._cond:
                    while not self._stop and self._pending is None:
                        self._cond.wait(0.2)
                    if self._stop:
                        return
                    item = self._pending
                    self._pending = None
                if item is None:
                    continue
                seq, jpeg, ts_wall, width, height = item
                if not self._owns_path():
                    if self._log is not None:
                        try:
                            self._log.warning("共享帧代次失效，丢弃 seq=%s（不写帧）" % seq)
                        except Exception:
                            pass
                    continue
                try:
                    write_latest_frame(self.path, seq=seq, jpeg=jpeg, ts_wall=ts_wall,
                                       width=width, height=height)
                except Exception as exc:
                    if self._log is not None:
                        try:
                            self._log.warning("共享帧发布失败（seq=%s）：%s", seq, exc)
                        except Exception:
                            pass
        finally:
            if self._stop and self._owns_path():
                # 只有当前代次 owner 可删除；旧线程延迟退出不得删新帧。
                try:
                    os.unlink(self.path)
                except OSError:
                    pass
                self._retire_owner()

    def close(self, timeout: float = 1.0) -> bool:
        """返回 True 表示后台线程已退出且关闭完成；False 表示超时后线程仍存活。"""
        with self._cond:
            self._closed = True
            self._stop = True
            self._pending = None
            self._cond.notify_all()
        t = self._thread
        if t is not None:
            t.join(max(0.0, float(timeout)))
        alive = bool(t is not None and t.is_alive())
        self.close_timed_out = alive
        self.close_complete = not alive
        if alive:
            if self._log is not None:
                try:
                    self._log.warning("共享帧发布线程在 close(%.2fs) 后仍存活；关闭未完成", timeout)
                except Exception:
                    pass
            return False
        self._thread = None
        if self._owns_path():
            try:
                os.unlink(self.path)
            except OSError:
                pass
            self._retire_owner()
        return True
