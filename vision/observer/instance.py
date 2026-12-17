# -*- coding: utf-8 -*-
"""单实例保护（D3）。

Windows 上"锁文件"有一个结构性漏洞：别的程序把文件删掉，本进程手里的句柄仍然
有效，但新进程会创建一个同名的新文件、锁的是另一个内核对象，于是两个实例同时跑。
摄像头只允许 1 个流客户端，双实例会互相踢流。

所以这里用两层：

1. **命名互斥体**（`Local\\BB8VisionObserverP1`）——内核对象，删不掉、改名不掉，
   进程无论怎么死（包括 Stop-Process -Force）都由 OS 释放。这是真正的互斥保证。
2. **锁文件**——只负责"把 pid / 启动时间写给人和脚本看"，以及在不支持命名互斥体
   的平台上兜底（fcntl）。

获取顺序：先锁文件（这样冲突时能读出 owner 信息），再抢互斥体；互斥体拿不到就
释放文件锁并报 InstanceBusy。互斥体创建本身失败（异常）时**失败关闭**，不允许
"降级成只靠文件锁"继续跑，否则 D3 会悄悄复发。
"""
from __future__ import annotations

import json
import os
import time
from typing import Any, Dict, Optional

MUTEX_NAME = "Local\\BB8VisionObserverP1"
_ERROR_ALREADY_EXISTS = 183


class InstanceBusy(RuntimeError):
    def __init__(self, path: str, owner: Optional[Dict[str, Any]] = None) -> None:
        self.path = path
        self.owner = owner or {}
        msg = "已有观察器实例在运行（%s" % path
        if self.owner.get("pid"):
            msg += "，pid=%s，since=%s" % (self.owner.get("pid"), self.owner.get("started_at"))
        elif self.owner.get("reason"):
            msg += "，原因=%s" % self.owner["reason"]
        super().__init__(msg + "）")


class InstanceMutexError(RuntimeError):
    """命名互斥体不可用。必须失败关闭，不允许静默降级。"""


class _NamedMutex:
    """Windows 命名互斥体；非 Windows 平台为空实现（由 fcntl 文件锁保证）。"""

    def __init__(self, name: str = MUTEX_NAME) -> None:
        self.name = name
        self._handle: Optional[int] = None

    @property
    def supported(self) -> bool:
        return os.name == "nt"

    def _k32(self):
        import ctypes
        k32 = ctypes.WinDLL("kernel32", use_last_error=True)
        from ctypes import wintypes
        k32.CreateMutexW.restype = wintypes.HANDLE
        k32.CreateMutexW.argtypes = (wintypes.LPVOID, wintypes.BOOL, wintypes.LPCWSTR)
        k32.CloseHandle.restype = wintypes.BOOL
        k32.CloseHandle.argtypes = (wintypes.HANDLE,)
        k32.ReleaseMutex.restype = wintypes.BOOL
        k32.ReleaseMutex.argtypes = (wintypes.HANDLE,)
        return ctypes, k32

    def acquire(self) -> None:
        if not self.supported:
            return
        ctypes, k32 = self._k32()
        handle = k32.CreateMutexW(None, True, self.name)
        err = ctypes.get_last_error()
        if not handle:
            raise InstanceMutexError("CreateMutexW 失败（err=%d），拒绝在无互斥保护下启动" % err)
        if err == _ERROR_ALREADY_EXISTS:
            k32.CloseHandle(handle)
            raise InstanceBusy("mutex:" + self.name, {"reason": "命名互斥体已被占用"})
        self._handle = int(handle)

    def release(self) -> None:
        handle, self._handle = self._handle, None
        if not handle or not self.supported:
            return
        try:
            _, k32 = self._k32()
            try:
                k32.ReleaseMutex(handle)
            except Exception:
                pass
            k32.CloseHandle(handle)
        except Exception:
            pass


class InstanceLock:
    """锁文件布局：第 0 字节只用于加锁（永不写入），JSON 从第 1 字节开始。

    Windows 的 msvcrt 锁是强制的：被锁的字节其他进程连读都读不到。
    所以 owner 信息必须放在锁字节之外，否则报错信息里永远看不到是谁占着。
    """

    _META_OFFSET = 1

    def __init__(self, path: str, mutex_name: str = MUTEX_NAME) -> None:
        self.path = path
        self._fd: Optional[int] = None
        self._mutex = _NamedMutex(mutex_name)

    # ---------- 获取 ----------
    def acquire(self, meta: Optional[Dict[str, Any]] = None, write_owner: bool = True) -> None:
        os.makedirs(os.path.dirname(self.path), exist_ok=True)
        fd = os.open(self.path, os.O_RDWR | os.O_CREAT, 0o644)
        try:
            self._lock_fd(fd)
        except OSError:
            owner = self._read_owner()
            os.close(fd)
            raise InstanceBusy(self.path, owner)
        try:
            self._mutex.acquire()
        except InstanceBusy:
            self._unlock_and_close(fd)
            owner = self._read_owner()
            owner.setdefault("reason", "命名互斥体已被占用（锁文件可能被删除过）")
            raise InstanceBusy(self.path, owner)
        except InstanceMutexError:
            self._unlock_and_close(fd)
            raise
        self._fd = fd
        if not write_owner:
            return
        info = {"pid": os.getpid(), "started_at": time.strftime("%Y-%m-%dT%H:%M:%S")}
        if meta:
            info.update(meta)
        self._write_owner(info)

    def release(self) -> None:
        fd, self._fd = self._fd, None
        if fd is not None:
            self._unlock_and_close(fd)
        self._mutex.release()

    # ---------- 状态 ----------
    def owner(self) -> Dict[str, Any]:
        return self._read_owner()

    def __enter__(self) -> "InstanceLock":
        self.acquire()
        return self

    def __exit__(self, *exc) -> None:
        self.release()

    # ---------- 平台差异 ----------
    def _lock_fd(self, fd: int) -> None:
        if os.name == "nt":
            import msvcrt
            os.lseek(fd, 0, os.SEEK_SET)
            msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)

    def _unlock_fd(self, fd: int) -> None:
        if os.name == "nt":
            import msvcrt
            msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)
        else:
            import fcntl
            fcntl.flock(fd, fcntl.LOCK_UN)

    def _unlock_and_close(self, fd: int) -> None:
        try:
            os.lseek(fd, 0, os.SEEK_SET)
            self._unlock_fd(fd)
        except OSError:
            pass
        try:
            os.close(fd)
        except OSError:
            pass

    def _write_owner(self, info: Dict[str, Any]) -> None:
        if self._fd is None:
            return
        payload = (json.dumps(info, ensure_ascii=False) + "\n").encode("utf-8")
        os.lseek(self._fd, self._META_OFFSET, os.SEEK_SET)
        os.ftruncate(self._fd, self._META_OFFSET)
        os.write(self._fd, payload)
        os.fsync(self._fd)

    def _read_owner(self) -> Dict[str, Any]:
        try:
            with open(self.path, "rb") as f:
                # 只读锁字节之后的内容：Windows 上锁字节对其他句柄连读都不允许
                f.seek(self._META_OFFSET)
                data = f.read()
        except OSError:
            return {}
        raw = data.lstrip(b"\x00").decode("utf-8", "replace").strip()
        try:
            parsed = json.loads(raw) if raw else {}
        except json.JSONDecodeError:
            return {}
        return parsed if isinstance(parsed, dict) else {}


def probe_lock(path: str) -> Dict[str, Any]:
    """只探测锁是否被占用，不留下任何副作用。"""
    lock = InstanceLock(path)
    try:
        # 只探测，不覆盖锁文件里上一次的 owner 信息
        lock.acquire(write_owner=False)
        lock.release()
        return {"held": False}
    except InstanceBusy as exc:
        return {"held": True, "owner": exc.owner}
