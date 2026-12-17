# -*- coding: utf-8 -*-
"""MJPEG 客户端（只做一件事：从 /stream 里取出一帧完整 JPEG）。

实测约束（见 archive/docs/BB8-摄像头连续视频可行性审查-2026-12-16.md）：
- 流在 81 端口，80 端口的 /stream 是 404。
- Content-Type: multipart/x-mixed-replace，chunked，边界串不固定。
- 摄像头只允许一个流客户端，所以本客户端不与 /capture、不与应用层并发共用。
- 结束块经常不发，所以按 JPEG 结构自己找帧边界，不依赖 multipart 分块。

D7：不能"找第一个 FFD9"就当帧尾。JPEG 的 APP1 段里可能内嵌 EXIF 缩略图，
缩略图本身是一个完整的小 JPEG（自带 FFD9）。盲搜会在缩略图尾截断。
这里改为按段长遍历 marker，SOS 之后的熵编码数据里跳过 FF00（转义）与
FFD0–FFD7（RST），只有真正的 EOI 才算结束。

D5：stall_timeout_s 真正生效：即使对端持续滴字节但永远不给出完整帧，
超过 stall 时限也判超时，而不是被 socket 的 read_timeout 无限续命。
"""
from __future__ import annotations

import socket
import time
from typing import Dict, Optional

SOI = b"\xff\xd8"
MAX_HEADER_BYTES = 16384
# 下限默认关闭（0）：按 JPEG 结构解析已能识别缩略图/截断帧，
# 固定 512B 会把合法小 JPEG（实测 8x8 灰阶 331B）误判为脏帧。
# 若某个部署明确知道自己的最小帧长，可在 config.camera.min_frame_bytes 里设置。
MIN_FRAME_BYTES = 0


class StreamError(RuntimeError):
    """流相关的所有可恢复错误基类。"""


class ConnectFailed(StreamError):
    pass


class HeaderFailed(StreamError):
    pass


class StreamStalled(StreamError):
    pass


class ProtocolError(StreamError):
    pass


class FrameTooLarge(StreamError):
    pass


def scan_jpeg_end(buf: bytes, start: int = 0) -> Optional[int]:
    """返回 JPEG 真正结束位置（EOI 之后的下标）。

    数据不够 → None（继续收）；结构非法 → -1（调用方重同步）。
    """
    n = len(buf)
    i = start + 2
    while True:
        if i + 1 >= n:
            return None
        if buf[i] != 0xFF:
            return -1
        marker = buf[i + 1]
        if marker == 0xD9:                 # EOI
            return i + 2
        if marker in (0xD8, 0x00):         # 嵌套 SOI / 非法 marker
            return -1
        if marker == 0x01 or 0xD0 <= marker <= 0xD7:   # 无长度的独立 marker
            i += 2
            continue
        if marker == 0xFF:                 # 填充字节
            i += 1
            continue
        if i + 4 > n:
            return None
        seglen = (buf[i + 2] << 8) | buf[i + 3]
        if seglen < 2:
            return -1
        if marker == 0xDA:                 # SOS：后面是熵编码数据
            j = i + 2 + seglen
            while True:
                if j + 1 >= n:
                    return None
                if buf[j] == 0xFF:
                    nxt = buf[j + 1]
                    if nxt == 0x00 or 0xD0 <= nxt <= 0xD7:   # 转义 / RST
                        j += 2
                        continue
                    if nxt == 0xFF:            # 填充
                        j += 1
                        continue
                    i = j                      # 下一个真正的 marker（EOI 或下一个 SOS）
                    break
                j += 1
        else:
            i += 2 + seglen
            if i > n:
                return None


class MjpegClient:
    def __init__(self, host: str, port: int, path: str,
                 connect_timeout_s: float, read_timeout_s: float,
                 max_frame_bytes: int, stall_timeout_s: float = 10.0,
                 min_frame_bytes: int = MIN_FRAME_BYTES) -> None:
        self.host = host
        self.port = int(port)
        self.path = path
        self.connect_timeout_s = float(connect_timeout_s)
        self.read_timeout_s = float(read_timeout_s)
        self.max_frame_bytes = int(max_frame_bytes)
        self.stall_timeout_s = float(stall_timeout_s)
        self.min_frame_bytes = int(min_frame_bytes)
        self._sock: Optional[socket.socket] = None
        self._buf = b""
        self.headers: Dict[str, str] = {}
        self.bytes_read = 0
        self.corrupt_resyncs = 0
        self._last_frame_mono = time.monotonic()

    # ---------- 生命周期 ----------
    def open(self) -> None:
        try:
            sock = socket.create_connection((self.host, self.port), timeout=self.connect_timeout_s)
        except OSError as exc:
            raise ConnectFailed("连接 %s:%d 失败：%s" % (self.host, self.port, exc)) from exc
        sock.settimeout(self.read_timeout_s)
        try:
            req = ("GET %s HTTP/1.1\r\nHost: %s:%d\r\nConnection: close\r\n\r\n"
                   % (self.path, self.host, self.port))
            sock.sendall(req.encode("ascii"))
            self._sock = sock
            self._last_frame_mono = time.monotonic()
            self._read_headers()
        except StreamError:
            self.close()
            raise
        except OSError as exc:
            self.close()
            raise ConnectFailed("发送请求失败：%s" % exc) from exc
        # 头部之后的残留字节已在 self._buf 里，read_frame 会先用它拼帧

    def close(self) -> None:
        sock, self._sock = self._sock, None
        if sock is None:
            return
        try:
            sock.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass
        try:
            sock.close()
        except OSError:
            pass

    @property
    def connected(self) -> bool:
        return self._sock is not None

    # ---------- 头部 ----------
    def _read_headers(self) -> None:
        assert self._sock is not None
        buf = b""
        while b"\r\n\r\n" not in buf:
            if len(buf) > MAX_HEADER_BYTES:
                raise HeaderFailed("响应头超过 %d 字节" % MAX_HEADER_BYTES)
            try:
                chunk = self._sock.recv(4096)
            except socket.timeout as exc:
                raise HeaderFailed("等响应头超时（%ss）" % self.read_timeout_s) from exc
            except OSError as exc:
                raise HeaderFailed("读响应头失败：%s" % exc) from exc
            if not chunk:
                raise HeaderFailed("连上后立刻被对端关闭")
            buf += chunk
            self.bytes_read += len(chunk)
        head, _, rest = buf.partition(b"\r\n\r\n")
        lines = head.decode("latin-1", "replace").split("\r\n")
        status = lines[0] if lines else ""
        if " 200" not in status:
            raise HeaderFailed("HTTP 状态不是 200：%r" % status)
        headers: Dict[str, str] = {}
        for line in lines[1:]:
            if ":" in line:
                k, _, v = line.partition(":")
                headers[k.strip().lower()] = v.strip()
        ctype = headers.get("content-type", "")
        if "multipart" not in ctype.lower():
            raise HeaderFailed("Content-Type 不是 multipart：%r" % ctype)
        self.headers = headers
        self._buf = rest

    # ---------- 取帧 ----------
    def read_frame(self) -> bytes:
        """读一帧 JPEG。

        超时 → StreamStalled；对端关闭 → ProtocolError；帧超大 → FrameTooLarge。
        stall_timeout 是"多久没有完整一帧"，比单次 recv 超时更严格。
        """
        if self._sock is None:
            raise ProtocolError("尚未连接")
        while True:
            frame = self._extract()
            if frame is not None:
                self._last_frame_mono = time.monotonic()
                return frame

            remaining = self.stall_timeout_s - (time.monotonic() - self._last_frame_mono)
            if remaining <= 0:
                raise StreamStalled("超过 stall_timeout %.1fs 没有完整帧（对端可能在滴字节）"
                                    % self.stall_timeout_s)
            try:
                self._sock.settimeout(max(0.05, min(self.read_timeout_s, remaining)))
                chunk = self._sock.recv(65536)
            except socket.timeout as exc:
                raise StreamStalled("读帧超时（%ss 没有新数据）" % self.read_timeout_s) from exc
            except OSError as exc:
                raise ProtocolError("读流失败：%s" % exc) from exc
            if not chunk:
                raise ProtocolError("流被对端关闭")
            self.bytes_read += len(chunk)
            self._buf += chunk

    def _extract(self) -> Optional[bytes]:
        buf = self._buf
        start = buf.find(SOI)
        if start < 0:
            # 没有 JPEG 头：只保留尾巴 1 字节（可能是被截断的 SOI 首字节）
            if len(buf) > 4096:
                self._buf = buf[-1:]
            return None
        if start > 0:
            buf = buf[start:]
            self._buf = buf

        end = scan_jpeg_end(buf, 0)
        if end is None:
            if len(buf) > self.max_frame_bytes:
                # 超长还没结束：丢掉这个头重新找，防缓冲无限涨
                self.corrupt_resyncs += 1
                self._buf = buf[2:]
                if len(self._buf) > self.max_frame_bytes:
                    raise FrameTooLarge("单帧超过 %d 字节仍未结束，判定为脏数据" % self.max_frame_bytes)
            return None
        if end < 0:
            # 结构非法：丢两个字节重同步
            self.corrupt_resyncs += 1
            self._buf = buf[2:]
            return None

        frame = buf[:end]
        self._buf = buf[end:]
        if len(frame) > self.max_frame_bytes:
            self.corrupt_resyncs += 1
            raise FrameTooLarge("单帧 %d 字节超过上限 %d" % (len(frame), self.max_frame_bytes))
        if len(frame) < self.min_frame_bytes:
            # 比下限还小：多半是 EXIF 缩略图被当成了帧
            self.corrupt_resyncs += 1
            raise FrameTooLarge("单帧只有 %d 字节，低于下限 %d，判为缩略图/脏数据"
                                % (len(frame), self.min_frame_bytes))
        return frame
