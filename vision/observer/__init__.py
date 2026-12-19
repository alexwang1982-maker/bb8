# -*- coding: utf-8 -*-
"""P1 只读视觉观察器 —— 包级说明。

边界（对应审查报告 §3 P1）：
- 只拉 MJPEG 流，不调 /capture（与 bridge 的单帧抓图互斥，不抢占）。
- 不调用任何视觉大模型（Qwen / SiliconFlow / VL）。
- 不触发语音、TTS、舵机、电机、任何设备工具。
- 不改 bridge，不读 bridge 的运行时状态。
"""
__all__ = ["config", "frames", "imaging", "mjpeg", "detector", "events",
           "instance", "supervisor", "observer", "replay", "latest_frame_io"]

OBSERVER_VERSION = "0.1.1-p1"
