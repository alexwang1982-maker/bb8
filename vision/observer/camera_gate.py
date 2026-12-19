# -*- coding: utf-8 -*-
"""P1 摄像头安全门禁（Stage 1）。

只在 P1 建立 :81/stream 连接的 L1 租约内持有 Local\\BB8CameraGate；
正常拉流期间不持锁。同线程获取/释放；UNKNOWN / ABANDONED 一律 fail-closed，
并在同一线程 finally 释放。CloseHandle 只回收句柄引用，不等于 ReleaseMutex；
WAIT_TIMEOUT 只表示本次未取得所有权，不代表持锁者已释放或故障已恢复。
"""
from __future__ import annotations

import ctypes
import json
import logging
import os
import threading
import time
from ctypes import wintypes
from typing import Optional

LOG = logging.getLogger("bb8vision")

DEFAULT_GATE_NAME = os.environ.get("BB8_CAMERA_GATE_NAME", "Local\\BB8CameraGate")
DEFAULT_MARKER_DIR = os.environ.get("BB8_CAMERA_MARKER_DIR", "G:/BB8/data/vision")
DEFAULT_TIMEOUT_MS = int(os.environ.get("BB8_CAMERA_GATE_TIMEOUT_MS", "2000"))

CLEAR = "CLEAR"
FAULT = "FAULT"
PENDING = "PENDING"
UNKNOWN = "UNKNOWN"

MUTEX_MODIFY_STATE = 0x0002
SYNCHRONIZE = 0x00100000
MUTEX_ACCESS = MUTEX_MODIFY_STATE | SYNCHRONIZE
WAIT_OBJECT_0 = 0x00000000
WAIT_ABANDONED = 0x00000080
WAIT_TIMEOUT = 0x00000102
WAIT_FAILED = 0xFFFFFFFF
PROC_ALIVE = "ALIVE"
PROC_DEAD = "DEAD"
PROC_UNKNOWN = "UNKNOWN"
ERROR_ACCESS_DENIED = 5
ERROR_INVALID_PARAMETER = 87
ERROR_NOT_FOUND = 1168


class GateError(RuntimeError):
    """门禁基础设施错误（API 不可用、无法建立句柄）。"""


class GateDenied(RuntimeError):
    """门禁拒绝：WAIT_TIMEOUT / WAIT_FAILED / FAULT / PENDING / UNKNOWN / ABANDONED。"""


class MutexOwnerError(RuntimeError):
    """跨线程释放尝试。"""


def _k32():
    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    k32.OpenMutexW.restype = wintypes.HANDLE
    k32.OpenMutexW.argtypes = (wintypes.DWORD, wintypes.BOOL, wintypes.LPCWSTR)
    k32.CreateMutexW.restype = wintypes.HANDLE
    k32.CreateMutexW.argtypes = (wintypes.LPVOID, wintypes.BOOL, wintypes.LPCWSTR)
    k32.WaitForSingleObject.restype = wintypes.DWORD
    k32.WaitForSingleObject.argtypes = (wintypes.HANDLE, wintypes.DWORD)
    k32.ReleaseMutex.restype = wintypes.BOOL
    k32.ReleaseMutex.argtypes = (wintypes.HANDLE,)
    k32.CloseHandle.restype = wintypes.BOOL
    k32.CloseHandle.argtypes = (wintypes.HANDLE,)
    k32.GetCurrentThreadId.restype = wintypes.DWORD
    k32.GetCurrentThreadId.argtypes = ()
    k32.ProcessIdToSessionId.restype = wintypes.BOOL
    k32.ProcessIdToSessionId.argtypes = (wintypes.DWORD, ctypes.POINTER(wintypes.DWORD))
    return k32


_K32: Optional[object] = None


def _kernel32():
    global _K32
    if _K32 is None:
        if os.name != "nt":
            raise GateError("CameraGate 仅支持 Windows")
        _K32 = _k32()
    return _K32


def _session_id() -> Optional[int]:
    try:
        k32 = _kernel32()
        sid = wintypes.DWORD()
        if k32.ProcessIdToSessionId(os.getpid(), ctypes.byref(sid)):
            return int(sid.value)
    except Exception:
        pass
    return None


def _acquire_handle(name: str):
    k32 = _kernel32()
    handle = k32.OpenMutexW(MUTEX_ACCESS, False, name)
    if not handle:
        handle = k32.CreateMutexW(None, False, name)
        if not handle:
            raise GateError("OpenMutexW/CreateMutexW 失败 err=%s" % ctypes.get_last_error())
    return handle


def _stat_state(path: str) -> str:
    """exists / missing / unknown（unknown 必须按 UNKNOWN 处理，不能当不存在）。"""
    try:
        os.stat(path)
        return "exists"
    except FileNotFoundError:
        return "missing"
    except OSError:
        return "unknown"


def read_fault_state(marker_dir: str = DEFAULT_MARKER_DIR) -> str:
    try:
        os.stat(marker_dir)
        if not os.path.isdir(marker_dir):
            return UNKNOWN
    except OSError:
        return UNKNOWN
    pending = _stat_state(os.path.join(marker_dir, "CAMERA_RECOVERY_PENDING"))
    if pending == "unknown":
        return UNKNOWN
    if pending == "exists":
        return PENDING
    fault = _stat_state(os.path.join(marker_dir, "CAMERA_FAULT"))
    if fault == "unknown":
        return UNKNOWN
    if fault == "exists":
        return FAULT
    return CLEAR


def persist_fault(marker_dir: str, gate_name: str, detail: str = "") -> bool:
    """O_CREAT|O_EXCL 创建 CAMERA_FAULT。文件存在即 FAULT，内容仅诊断。

    返回 True 仅表示“故障标记已确认存在”，不表示故障已恢复。
    """
    path = os.path.join(marker_dir, "CAMERA_FAULT")
    diag = {
        "v": 1,
        "fault": "camera_gate_abandoned",
        "detected_by": "p1_gate",
        "detected_at_wall": time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime()),
        "pid": os.getpid(),
        "tid": threading.get_ident(),
        "session_id": _session_id(),
        "gate_name": gate_name,
        "detail": str(detail),
    }
    try:
        fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    except FileExistsError:
        return _stat_state(path) == "exists"
    except OSError:
        return False
    try:
        os.write(fd, json.dumps(diag, ensure_ascii=False).encode("utf-8"))
        os.fsync(fd)
        return True
    except OSError:
        # 文件已存在即 FAULT；内容写失败只记录，不改变故障语义。
        return True
    finally:
        try:
            os.close(fd)
        except OSError:
            pass


def _raw_acquire(name: str, timeout_ms: int = 0):
    """恢复专用：只取 mutex 所有权，不做故障检查。

    WAIT_ABANDONED 也表示当前线程已取得所有权，必须把 handle 返回给调用方
    以便 ReleaseMutex；绝不能只 CloseHandle 而遗留持锁状态。
    """
    handle = _acquire_handle(name)
    wait = _kernel32().WaitForSingleObject(handle, int(timeout_ms))
    if wait in (WAIT_TIMEOUT, WAIT_FAILED):
        _kernel32().CloseHandle(handle)
        return None, wait
    return handle, wait


def _raw_release(handle) -> bool:
    """恢复专用：同线程释放并关闭句柄。"""
    if not handle:
        return False
    k32 = _kernel32()
    ok = bool(k32.ReleaseMutex(handle))
    try:
        k32.CloseHandle(handle)
    except Exception:
        pass
    return ok


def _session_of_pid(pid: int) -> int:
    """查询进程真实 Session；失败返回 0（UNKNOWN，不可当作匹配）。"""
    if os.name != "nt" or int(pid or 0) <= 0:
        return 0
    try:
        sid = wintypes.DWORD()
        if _kernel32().ProcessIdToSessionId(int(pid), ctypes.byref(sid)):
            return int(sid.value)
    except Exception:
        pass
    return 0


def _atomic_write_text(path: str, text: str) -> None:
    """原子写文本：临时文件 + fsync + os.replace；失败清理临时文件。"""
    tmp = "%s.tmp.%d.%d" % (path, os.getpid(), time.time_ns())
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_TRUNC | getattr(os, "O_BINARY", 0)
    fd = None
    try:
        fd = os.open(tmp, flags, 0o600)
        os.write(fd, text.encode("utf-8"))
        os.fsync(fd)
        os.close(fd)
        fd = None
        os.replace(tmp, path)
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


def _process_state(pid: int, start_filetime: int) -> str:
    """ALIVE / DEAD / UNKNOWN 三态；只有确证退出才返回 DEAD。"""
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
            return PROC_UNKNOWN  # PID 复用 / 身份不匹配
        return state
    finally:
        try:
            k32.CloseHandle(h)
        except Exception:
            pass


def begin_recovery(marker_dir: str, gate_name: str,
                   operator_pid: Optional[int] = None,
                   p1_pid: Optional[int] = None,
                   p1_start_filetime: int = 0) -> bool:
    """受控恢复第一步：仅在 FAULT 存在时原子创建 PENDING。

    Operator/P1 的 Session 均由真实 PID 查询，不接受命令行传入的匹配数字。
    PENDING 写入失败时清理临时文件，CAMERA_FAULT 始终保留。
    """
    if read_fault_state(marker_dir) != FAULT:
        return False
    op_pid = int(operator_pid or os.getpid())
    op_session = _session_of_pid(op_pid)
    if op_pid <= 0 or op_session <= 0:
        return False
    p1 = int(p1_pid or 0)
    ft = int(p1_start_filetime or 0)
    if p1 <= 0 or ft <= 0:
        return False
    p1_session = _session_of_pid(p1)
    if p1_session <= 0:
        return False
    diag = {
        "v": 2,
        "gate_name": gate_name,
        "operator_pid": op_pid,
        "operator_session_id": op_session,
        "p1_pid": p1,
        "p1_start_filetime": ft,
        "p1_session_id": p1_session,
        "requested_at_wall": time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime()),
    }
    path = os.path.join(marker_dir, "CAMERA_RECOVERY_PENDING")
    if os.path.exists(path):
        return False
    try:
        _atomic_write_text(path, json.dumps(diag, ensure_ascii=False))
    except OSError:
        return False
    return read_fault_state(marker_dir) == PENDING


def recover_camera_fault(marker_dir: str, gate_name: str,
                         expected_operator_session_id: int,
                         expected_p1_pid: int,
                         expected_p1_start_filetime: int = 0,
                         timeout_ms: int = 0) -> bool:
    """受控恢复第二步：核验 PENDING 身份 / P1 已确证退出 / gate 空闲后才清故障。"""
    if read_fault_state(marker_dir) != PENDING:
        return False
    pending_path = os.path.join(marker_dir, "CAMERA_RECOVERY_PENDING")
    fault_path = os.path.join(marker_dir, "CAMERA_FAULT")
    try:
        with open(pending_path, "r", encoding="utf-8") as fh:
            diag = json.load(fh)
    except (OSError, ValueError):
        return False
    if str(diag.get("gate_name") or "") != gate_name:
        return False
    op_pid = int(diag.get("operator_pid") or 0)
    op_sid = int(diag.get("operator_session_id") or 0)
    if op_pid <= 0 or op_sid <= 0 or _session_of_pid(op_pid) != op_sid:
        return False
    if op_sid != int(expected_operator_session_id):
        return False
    p1 = int(diag.get("p1_pid") or 0)
    ft = int(diag.get("p1_start_filetime") or 0)
    p1_sid = int(diag.get("p1_session_id") or 0)
    if p1 <= 0 or ft <= 0 or p1_sid <= 0:
        return False
    if p1 != int(expected_p1_pid) or ft != int(expected_p1_start_filetime):
        return False
    if _process_state(p1, ft) != PROC_DEAD:
        return False
    handle, wait = _raw_acquire(gate_name, timeout_ms)
    if handle is None:
        LOG.warning("recovery refused: gate wait=0x%x" % wait)
        return False
    if wait == WAIT_ABANDONED:
        # 当前线程已取得所有权：必须释放后再拒绝，不能遗留持锁。
        _raw_release(handle)
        LOG.warning("recovery refused: WAIT_ABANDONED，所有权已释放")
        return False
    try:
        if read_fault_state(marker_dir) != PENDING:
            return False
        os.unlink(fault_path)
        os.unlink(pending_path)
        LOG.warning("camera fault recovered by operator session=%s p1_pid=%s" %
                    (op_sid, p1))
        return True
    except OSError:
        return False
    finally:
        _raw_release(handle)


class GateLease:
    """一次 mutex 所有权；必须由获取它的同一线程释放。"""

    def __init__(self, gate, handle, owner_tid: int, lease_type: str) -> None:
        self._gate = gate
        self._handle = handle
        self.owner_thread_id = owner_tid
        self.lease_type = lease_type
        self.fault_state: Optional[str] = None
        self.acquired_at = time.monotonic()
        self.release_ok: Optional[bool] = None
        self.release_error: Optional[str] = None
        self._release_attempted = False

    def __enter__(self) -> "GateLease":
        return self

    def __exit__(self, exc_type, exc, tb) -> bool:
        self.release()
        return False

    @property
    def released(self) -> bool:
        """release() 是否已在所有者线程执行（含 ReleaseMutex 失败的情况）。"""
        return self._release_attempted

    def release(self) -> bool:
        tid = threading.get_ident()
        if tid != self.owner_thread_id:
            raise MutexOwnerError(
                "跨线程释放被拒绝：owner_tid=%d current_tid=%d" % (self.owner_thread_id, tid))
        if self._release_attempted:
            return bool(self.release_ok)
        k32 = _kernel32()
        ok = False
        err = None
        try:
            ok = bool(k32.ReleaseMutex(self._handle))
            if not ok:
                err = str(ctypes.get_last_error())
        except Exception as exc:  # pragma: no cover - 防御
            err = repr(exc)
        finally:
            # CloseHandle 只减少句柄引用；不得被解释为“锁已释放”。
            try:
                k32.CloseHandle(self._handle)
            except Exception:
                pass
            self._handle = None
            self._release_attempted = True
        self.release_ok = ok
        self.release_error = err
        if not ok:
            self._gate._set_terminal("ReleaseMutex 失败 err=%s（不宣称锁已释放）" % err)
            LOG.warning("gate_release_failed lease=%s owner_tid=%d err=%s；不宣称锁已释放或故障恢复",
                        self.lease_type, self.owner_thread_id, err)
        return ok


class CameraGate:
    def __init__(self, name: str = DEFAULT_GATE_NAME,
                 marker_dir: str = DEFAULT_MARKER_DIR,
                 timeout_ms: int = DEFAULT_TIMEOUT_MS) -> None:
        self.name = name
        self.marker_dir = marker_dir
        self.timeout_ms = int(timeout_ms)
        self._terminal = False
        self._terminal_reason = ""
        self._lock = threading.Lock()

    @property
    def terminal(self) -> bool:
        with self._lock:
            return self._terminal

    def _set_terminal(self, reason: str) -> None:
        with self._lock:
            if not self._terminal:
                self._terminal = True
                self._terminal_reason = reason
        LOG.warning("camera_gate terminal: %s", reason)

    def acquire(self, lease_type: str = "L1", timeout_ms: Optional[int] = None) -> GateLease:
        if self.terminal:
            raise GateDenied("gate terminal: %s（不建 socket）" % self._terminal_reason)
        handle = _acquire_handle(self.name)
        wait_ms = int(self.timeout_ms if timeout_ms is None else timeout_ms)
        k32 = _kernel32()
        wait = k32.WaitForSingleObject(handle, wait_ms)
        if wait in (WAIT_TIMEOUT, WAIT_FAILED):
            # 本次从未取得所有权；CloseHandle 只关闭调用方句柄副本。
            k32.CloseHandle(handle)
            err = ctypes.get_last_error() if wait == WAIT_FAILED else None
            raise GateDenied("WAIT_TIMEOUT/WAIT_FAILED err=%s；未取得所有权，不宣称锁已释放" % err)
        if wait not in (WAIT_OBJECT_0, WAIT_ABANDONED):
            k32.CloseHandle(handle)
            raise GateDenied("WaitForSingleObject 返回未知状态 0x%x" % wait)

        lease = GateLease(self, handle, threading.get_ident(), lease_type)
        try:
            if wait == WAIT_ABANDONED:
                detail = "WAIT_ABANDONED：前一持有者线程终止且未释放"
                ok = persist_fault(self.marker_dir, self.name, detail)
                if not ok:
                    self._set_terminal("WAIT_ABANDONED 故障标记持久化失败")
                raise GateDenied("WAIT_ABANDONED: fault_persist_ok=%s" % ok)
            state = read_fault_state(self.marker_dir)
            lease.fault_state = state
            if state != CLEAR:
                if state == UNKNOWN:
                    self._set_terminal("fault state UNKNOWN（fail-closed）")
                raise GateDenied("fault_state=%s（不建 socket）" % state)
            return lease
        except Exception:
            # 取得所有权后的所有失败路径：同一线程 finally 释放。
            lease.release()
            raise


_SINGLETON: Optional[CameraGate] = None
_SINGLETON_LOCK = threading.Lock()


def get_camera_gate() -> CameraGate:
    global _SINGLETON
    with _SINGLETON_LOCK:
        if _SINGLETON is None:
            _SINGLETON = CameraGate()
        return _SINGLETON


def configure_camera_gate(name: Optional[str] = None, marker_dir: Optional[str] = None,
                          timeout_ms: Optional[int] = None) -> CameraGate:
    """仅供测试/后续阶段配置；生产默认使用 get_camera_gate()。"""
    global _SINGLETON
    with _SINGLETON_LOCK:
        _SINGLETON = CameraGate(
            name or DEFAULT_GATE_NAME,
            marker_dir or DEFAULT_MARKER_DIR,
            int(timeout_ms) if timeout_ms is not None else DEFAULT_TIMEOUT_MS)
        return _SINGLETON


if __name__ == "__main__":
    import argparse

    ap = argparse.ArgumentParser(description="BB8 CameraGate 受控人工恢复")
    sub = ap.add_subparsers(dest="cmd", required=True)
    b = sub.add_parser("begin", help="仅在 FAULT 存在时原子创建恢复 PENDING")
    b.add_argument("--marker-dir", default=DEFAULT_MARKER_DIR)
    b.add_argument("--gate-name", default=DEFAULT_GATE_NAME)
    b.add_argument("--p1-pid", type=int, required=True)
    b.add_argument("--p1-start-filetime", type=int, required=True)
    r = sub.add_parser("recover", help="验证条件后清除 CAMERA_FAULT")
    r.add_argument("--marker-dir", default=DEFAULT_MARKER_DIR)
    r.add_argument("--gate-name", default=DEFAULT_GATE_NAME)
    r.add_argument("--session-id", type=int, required=True)
    r.add_argument("--p1-pid", type=int, required=True)
    r.add_argument("--p1-start-filetime", type=int, required=True)
    r.add_argument("--timeout-ms", type=int, default=0)
    a = ap.parse_args()
    if a.cmd == "begin":
        ok = begin_recovery(a.marker_dir, a.gate_name,
                            p1_pid=a.p1_pid, p1_start_filetime=a.p1_start_filetime)
    else:
        ok = recover_camera_fault(a.marker_dir, a.gate_name, a.session_id,
                                  a.p1_pid, a.p1_start_filetime, a.timeout_ms)
    print("OK" if ok else "REFUSED")
    raise SystemExit(0 if ok else 2)
