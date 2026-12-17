# -*- coding: utf-8 -*-
"""JPEG 解码与降采样。

依赖策略（实测环境）：
- 系统 Python 3.12：cv2 5.0.0 + numpy 2.5.1 + Pillow 12.3.0 都在，优先 cv2。
- 生产 venv2（python311）：numpy 1.26.4 有，cv2/Pillow 都没有 → 会明确报错，
  不会静默降级成"看不清也照样跑"。要跑观察器请用系统 Python，或给 venv2 装 Pillow。
"""
from __future__ import annotations

from typing import Optional, Tuple

import numpy as np

_CV2 = None
_PIL = None
_BACKEND: Optional[str] = None


class ImagingError(RuntimeError):
    pass


def _load_backend():
    global _CV2, _PIL, _BACKEND
    if _BACKEND is not None:
        return
    try:
        import cv2  # type: ignore
        _CV2 = cv2
        _BACKEND = "cv2"
        return
    except Exception:
        _CV2 = None
    try:
        from PIL import Image  # type: ignore
        _PIL = Image
        _BACKEND = "PIL"
        return
    except Exception:
        _PIL = None
    raise ImagingError(
        "没有可用的 JPEG 解码器。请用带 cv2 的 Python 运行（本机："
        "C:\\Users\\[REDACTED_USER]\\AppData\\Local\\Programs\\Python\\Python312\\python.exe），"
        "或给当前解释器安装 pillow。")


def backend() -> str:
    _load_backend()
    return str(_BACKEND)


def decode_gray(jpeg: bytes) -> np.ndarray:
    """解码成灰度 uint8 (H, W)。失败抛 ImagingError。"""
    _load_backend()
    if not jpeg:
        raise ImagingError("空帧")
    if _CV2 is not None:
        arr = np.frombuffer(jpeg, dtype=np.uint8)
        img = _CV2.imdecode(arr, _CV2.IMREAD_GRAYSCALE)
        if img is None:
            raise ImagingError("cv2 解码失败（可能不是 JPEG）")
        return img
    import io
    try:
        img = _PIL.open(io.BytesIO(jpeg)).convert("L")
    except Exception as exc:
        raise ImagingError("PIL 解码失败：%s" % exc) from exc
    return np.asarray(img, dtype=np.uint8)


def to_grid(gray: np.ndarray, grid_w: int, grid_h: int) -> np.ndarray:
    """把灰度图缩到 grid_w×grid_h 的块均值（float32, 0-255）。"""
    if gray.ndim != 2:
        raise ImagingError("灰度图维度不对：%r" % (gray.shape,))
    _load_backend()
    if _CV2 is not None:
        small = _CV2.resize(gray, (int(grid_w), int(grid_h)), interpolation=_CV2.INTER_AREA)
        return small.astype(np.float32)
    from PIL import Image  # type: ignore
    img = _PIL.fromarray(gray).resize((int(grid_w), int(grid_h)), resample=_PIL.BOX)
    return np.asarray(img, dtype=np.float32)


def decode_to_grid(jpeg: bytes, grid_w: int, grid_h: int) -> Tuple[np.ndarray, np.ndarray]:
    """返回 (gray, grid)。gray 只用于调试，日常不保存。"""
    gray = decode_gray(jpeg)
    return gray, to_grid(gray, grid_w, grid_h)
