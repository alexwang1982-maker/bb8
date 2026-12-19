# -*- coding: utf-8 -*-
"""配置加载与校验。

设计原则：
- 独立配置文件（JSON，标准库即可解析），不碰 xiaozhi-server 的 .config.yaml。
- 默认 enabled=false：P1 阶段任何启动方式都不能悄悄连摄像头。
- 所有数值都做范围校验，越界直接报错退出，不"自动纠正"。
"""
from __future__ import annotations

import json
import os
from dataclasses import dataclass, field, asdict
from typing import Any, Dict, Optional

CONFIG_ENV = "BB8VISION_CONFIG"

DEFAULT_CONFIG_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "config.json")

# 允许出现在文件里但不参与逻辑的键
_META_KEYS = {"_comment", "_note", "_version"}


class ConfigError(ValueError):
    """配置非法。启动时必须直接失败，不允许带病运行。"""


def _require(cond: bool, msg: str) -> None:
    if not cond:
        raise ConfigError(msg)


def _num(value: Any, name: str, lo: float, hi: float, *, integer: bool = False) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ConfigError("%s 必须是数字，实际 %r" % (name, value))
    if integer and int(value) != value:
        raise ConfigError("%s 必须是整数，实际 %r" % (name, value))
    _require(lo <= value <= hi, "%s 超出范围 [%s, %s]，实际 %r" % (name, lo, hi, value))
    return int(value) if integer else float(value)


def _bool(value: Any, name: str) -> bool:
    if not isinstance(value, bool):
        raise ConfigError("%s 必须是 true/false，实际 %r" % (name, value))
    return value


def _str(value: Any, name: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ConfigError("%s 必须是非空字符串，实际 %r" % (name, value))
    return value.strip()


@dataclass
class CameraCfg:
    host: str = "192.168.1.8"
    port: int = 81
    path: str = "/stream"
    connect_timeout_s: float = 5.0
    read_timeout_s: float = 8.0
    stall_timeout_s: float = 10.0
    max_frame_bytes: int = 262144
    # 0 = 不设下限。按 JPEG 结构解析已经能挡住缩略图/截断帧，
    # 固定下限会把合法的小 JPEG（如 8x8 灰阶图实测 331B）误判为脏帧。
    min_frame_bytes: int = 0

    @classmethod
    def from_dict(cls, d: Dict[str, Any]) -> "CameraCfg":
        _require(isinstance(d, dict), "camera 必须是对象")
        host = _str(d.get("host", "192.168.1.8"), "camera.host")
        _require(":" not in host and "/" not in host, "camera.host 只能是主机名或 IP")
        return cls(
            host=host,
            port=int(_num(d.get("port", 81), "camera.port", 1, 65535, integer=True)),
            path=_str(d.get("path", "/stream"), "camera.path"),
            connect_timeout_s=_num(d.get("connect_timeout_s", 5.0), "camera.connect_timeout_s", 0.5, 30.0),
            read_timeout_s=_num(d.get("read_timeout_s", 8.0), "camera.read_timeout_s", 0.5, 60.0),
            stall_timeout_s=_num(d.get("stall_timeout_s", 10.0), "camera.stall_timeout_s", 1.0, 120.0),
            max_frame_bytes=int(_num(d.get("max_frame_bytes", 262144), "camera.max_frame_bytes", 4096, 4194304, integer=True)),
            min_frame_bytes=int(_num(d.get("min_frame_bytes", 0), "camera.min_frame_bytes", 0, 65536, integer=True)),
        )

    @property
    def url(self) -> str:
        return "http://%s:%d%s" % (self.host, self.port, self.path)


@dataclass
class BufferCfg:
    max_frames: int = 8
    max_bytes: int = 4194304

    @classmethod
    def from_dict(cls, d: Dict[str, Any]) -> "BufferCfg":
        _require(isinstance(d, dict), "buffer 必须是对象")
        return cls(
            max_frames=int(_num(d.get("max_frames", 8), "buffer.max_frames", 1, 64, integer=True)),
            max_bytes=int(_num(d.get("max_bytes", 4194304), "buffer.max_bytes", 65536, 67108864, integer=True)),
        )


@dataclass
class DetectorCfg:
    enabled: bool = True
    grid_w: int = 32
    grid_h: int = 24
    pixel_diff_threshold: int = 25
    frame_change_ratio: float = 0.02
    min_consecutive: int = 2
    quiet_frames: int = 2
    reference_decay: float = 0.05
    warmup_frames: int = 5
    max_above_frames: int = 30
    rebase_decay: float = 0.25

    @classmethod
    def from_dict(cls, d: Dict[str, Any]) -> "DetectorCfg":
        _require(isinstance(d, dict), "detector 必须是对象")
        return cls(
            enabled=_bool(d.get("enabled", True), "detector.enabled"),
            grid_w=int(_num(d.get("grid_w", 32), "detector.grid_w", 8, 160, integer=True)),
            grid_h=int(_num(d.get("grid_h", 24), "detector.grid_h", 6, 120, integer=True)),
            pixel_diff_threshold=int(_num(d.get("pixel_diff_threshold", 25), "detector.pixel_diff_threshold", 1, 255, integer=True)),
            frame_change_ratio=_num(d.get("frame_change_ratio", 0.02), "detector.frame_change_ratio", 0.001, 1.0),
            min_consecutive=int(_num(d.get("min_consecutive", 2), "detector.min_consecutive", 1, 20, integer=True)),
            quiet_frames=int(_num(d.get("quiet_frames", 2), "detector.quiet_frames", 0, 30, integer=True)),
            reference_decay=_num(d.get("reference_decay", 0.05), "detector.reference_decay", 0.0, 0.5),
            warmup_frames=int(_num(d.get("warmup_frames", 5), "detector.warmup_frames", 0, 100, integer=True)),
            max_above_frames=int(_num(d.get("max_above_frames", 30), "detector.max_above_frames", 2, 100000, integer=True)),
            rebase_decay=_num(d.get("rebase_decay", 0.25), "detector.rebase_decay", 0.01, 1.0),
        )


@dataclass
class EventsCfg:
    dir: str = "G:/BB8/data/vision"
    max_total: int = 100
    min_interval_s: float = 3.0
    dedupe_window_s: float = 10.0
    dedupe_iou: float = 0.5
    max_per_minute: int = 12
    evidence: bool = True
    evidence_subdir: str = "evidence"
    evidence_max_files: int = 120
    evidence_max_mb: int = 60

    @classmethod
    def from_dict(cls, d: Dict[str, Any]) -> "EventsCfg":
        _require(isinstance(d, dict), "events 必须是对象")
        e = cls(
            dir=_str(d.get("dir", "G:/BB8/data/vision"), "events.dir").replace("\\", "/"),
            max_total=int(_num(d.get("max_total", 100), "events.max_total", 1, 10000, integer=True)),
            min_interval_s=_num(d.get("min_interval_s", 3.0), "events.min_interval_s", 0.0, 600.0),
            dedupe_window_s=_num(d.get("dedupe_window_s", 10.0), "events.dedupe_window_s", 0.0, 3600.0),
            dedupe_iou=_num(d.get("dedupe_iou", 0.5), "events.dedupe_iou", 0.0, 1.0),
            max_per_minute=int(_num(d.get("max_per_minute", 12), "events.max_per_minute", 1, 600, integer=True)),
            evidence=_bool(d.get("evidence", True), "events.evidence"),
            evidence_subdir=_str(d.get("evidence_subdir", "evidence"), "events.evidence_subdir"),
            evidence_max_files=int(_num(d.get("evidence_max_files", 120), "events.evidence_max_files", 1, 100000, integer=True)),
            evidence_max_mb=int(_num(d.get("evidence_max_mb", 60), "events.evidence_max_mb", 1, 10240, integer=True)),
        )
        _require(".." not in e.evidence_subdir and "/" not in e.evidence_subdir,
                 "events.evidence_subdir 只能是单层目录名")
        return e


@dataclass
class ReconnectCfg:
    max_attempts: int = 20
    backoff_initial_s: float = 1.0
    backoff_max_s: float = 30.0
    backoff_jitter: float = 0.2
    max_consecutive_stalls: int = 5

    @classmethod
    def from_dict(cls, d: Dict[str, Any]) -> "ReconnectCfg":
        _require(isinstance(d, dict), "reconnect 必须是对象")
        return cls(
            max_attempts=int(_num(d.get("max_attempts", 20), "reconnect.max_attempts", 1, 1000, integer=True)),
            backoff_initial_s=_num(d.get("backoff_initial_s", 1.0), "reconnect.backoff_initial_s", 0.1, 60.0),
            backoff_max_s=_num(d.get("backoff_max_s", 30.0), "reconnect.backoff_max_s", 0.1, 300.0),
            backoff_jitter=_num(d.get("backoff_jitter", 0.2), "reconnect.backoff_jitter", 0.0, 1.0),
            max_consecutive_stalls=int(_num(d.get("max_consecutive_stalls", 5), "reconnect.max_consecutive_stalls", 1, 100, integer=True)),
        )


@dataclass
class RuntimeCfg:
    max_seconds: float = 0.0
    status_interval_s: float = 30.0
    status_file: str = "G:/BB8/data/vision/status.json"
    stop_file: str = "G:/BB8/data/vision/observer.stop"

    @classmethod
    def from_dict(cls, d: Dict[str, Any]) -> "RuntimeCfg":
        _require(isinstance(d, dict), "runtime 必须是对象")
        return cls(
            max_seconds=_num(d.get("max_seconds", 0.0), "runtime.max_seconds", 0.0, 86400.0),
            status_interval_s=_num(d.get("status_interval_s", 30.0), "runtime.status_interval_s", 1.0, 3600.0),
            status_file=_str(d.get("status_file", "G:/BB8/data/vision/status.json"), "runtime.status_file").replace("\\", "/"),
            stop_file=_str(d.get("stop_file", "G:/BB8/data/vision/observer.stop"), "runtime.stop_file").replace("\\", "/"),
        )


@dataclass
class ShareCfg:
    enabled: bool = False
    file: str = "G:/BB8/data/vision/latest_frame.bin"

    @classmethod
    def from_dict(cls, d: Dict[str, Any]) -> "ShareCfg":
        _require(isinstance(d, dict), "share 必须是对象")
        return cls(
            enabled=_bool(d.get("enabled", False), "share.enabled"),
            file=_str(d.get("file", "G:/BB8/data/vision/latest_frame.bin"),
                      "share.file").replace("\\", "/"),
        )


@dataclass
class LogCfg:
    file: str = "G:/BB8/data/vision/observer.log"
    max_bytes: int = 5242880
    backup_count: int = 3
    level: str = "INFO"

    @classmethod
    def from_dict(cls, d: Dict[str, Any]) -> "LogCfg":
        _require(isinstance(d, dict), "log 必须是对象")
        level = _str(d.get("level", "INFO"), "log.level").upper()
        _require(level in {"DEBUG", "INFO", "WARNING", "ERROR"}, "log.level 只能是 DEBUG/INFO/WARNING/ERROR")
        return cls(
            file=_str(d.get("file", "G:/BB8/data/vision/observer.log"), "log.file").replace("\\", "/"),
            max_bytes=int(_num(d.get("max_bytes", 5242880), "log.max_bytes", 65536, 104857600, integer=True)),
            backup_count=int(_num(d.get("backup_count", 3), "log.backup_count", 0, 20, integer=True)),
            level=level,
        )


@dataclass
class Config:
    enabled: bool = False
    camera: CameraCfg = field(default_factory=CameraCfg)
    buffer: BufferCfg = field(default_factory=BufferCfg)
    detector: DetectorCfg = field(default_factory=DetectorCfg)
    events: EventsCfg = field(default_factory=EventsCfg)
    reconnect: ReconnectCfg = field(default_factory=ReconnectCfg)
    runtime: RuntimeCfg = field(default_factory=RuntimeCfg)
    share: ShareCfg = field(default_factory=ShareCfg)
    log: LogCfg = field(default_factory=LogCfg)
    source_path: Optional[str] = None
    env_overrides: Dict[str, Any] = field(default_factory=dict)

    @classmethod
    def from_dict(cls, d: Dict[str, Any]) -> "Config":
        _require(isinstance(d, dict), "配置根必须是对象")
        unknown = set(d) - {"enabled", "camera", "buffer", "detector", "events",
                            "reconnect", "runtime", "share", "log"} - _META_KEYS
        _require(not unknown, "配置里有未知顶层键：%s" % ", ".join(sorted(unknown)))
        cfg = cls(
            enabled=_bool(d.get("enabled", False), "enabled"),
            camera=CameraCfg.from_dict(d.get("camera", {})),
            buffer=BufferCfg.from_dict(d.get("buffer", {})),
            detector=DetectorCfg.from_dict(d.get("detector", {})),
            events=EventsCfg.from_dict(d.get("events", {})),
            reconnect=ReconnectCfg.from_dict(d.get("reconnect", {})),
            runtime=RuntimeCfg.from_dict(d.get("runtime", {})),
            share=ShareCfg.from_dict(d.get("share", {})),
            log=LogCfg.from_dict(d.get("log", {})),
        )
        cfg._validate_cross()
        return cfg

    def _validate_cross(self) -> None:
        # 单帧上限必须能装下一帧 320x240 JPEG（正常 9–18KB），但不能大到无限
        _require(self.camera.max_frame_bytes <= self.buffer.max_bytes,
                 "camera.max_frame_bytes 不能大于 buffer.max_bytes")
        # 缓冲区至少要能装下 1 帧
        _require(self.buffer.max_bytes >= self.camera.max_frame_bytes,
                 "buffer.max_bytes 至少等于 camera.max_frame_bytes")
        # 去重闸门只在"距上一条已写事件 >= min_interval_s"之后才执行，
        # 因此 dedupe_window_s 短于 min_interval_s 时去重永远不会命中（配置无意义）。
        # 相等是合法的：同一时刻两个条件都判定时去重仍可生效。
        _require(self.events.dedupe_window_s >= self.events.min_interval_s,
                 "events.dedupe_window_s 不能小于 min_interval_s（否则去重闸门永远轮不到）")
        _require(self.reconnect.backoff_initial_s <= self.reconnect.backoff_max_s,
                 "reconnect.backoff_initial_s 不能大于 backoff_max_s")
        _require(self.camera.read_timeout_s <= self.camera.stall_timeout_s,
                 "camera.read_timeout_s 不能大于 stall_timeout_s（否则看门狗永远等不到）")
        # 重基分支在 update() 里先于确认分支执行。若 max_above_frames == min_consecutive，
        # 到达确认帧数时已经先进入重基，事件永远无法确认 → 必须严格大于。
        _require(self.detector.max_above_frames > self.detector.min_consecutive,
                 "detector.max_above_frames 必须大于 min_consecutive（相等会吃掉事件确认）")

    def apply_env(self, environ: Optional[Dict[str, str]] = None) -> "Config":
        """环境变量覆盖，便于临时调试，不写回文件。"""
        env = environ if environ is not None else os.environ
        pairs = {
            "BB8VISION_ENABLED": ("enabled", lambda v: v.strip().lower() in {"1", "true", "yes", "on"}),
            "BB8VISION_HOST": ("camera.host", lambda v: _str(v, "camera.host")),
            "BB8VISION_PORT": ("camera.port", lambda v: int(_num(int(v), "camera.port", 1, 65535, integer=True))),
            "BB8VISION_MAX_EVENTS": ("events.max_total", lambda v: int(_num(int(v), "events.max_total", 1, 10000, integer=True))),
            "BB8VISION_MAX_SECONDS": ("runtime.max_seconds", lambda v: _num(float(v), "runtime.max_seconds", 0.0, 86400.0)),
            "BB8VISION_DATA_DIR": ("events.dir", lambda v: _str(v, "events.dir").replace("\\", "/")),
            "BB8VISION_LOG_LEVEL": ("log.level", lambda v: _str(v, "log.level").upper()),
        }
        for key, (path, conv) in pairs.items():
            if key in env and str(env[key]).strip() != "":
                value = conv(env[key])
                if path == "enabled":
                    self.enabled = bool(value)
                elif path == "camera.host":
                    self.camera.host = value
                elif path == "camera.port":
                    self.camera.port = value
                elif path == "events.max_total":
                    self.events.max_total = value
                elif path == "runtime.max_seconds":
                    self.runtime.max_seconds = value
                elif path == "events.dir":
                    self.events.dir = value
                    self.log.file = value.rstrip("/") + "/observer.log"
                    self.runtime.status_file = value.rstrip("/") + "/status.json"
                    self.runtime.stop_file = value.rstrip("/") + "/observer.stop"
                elif path == "log.level":
                    _require(value in {"DEBUG", "INFO", "WARNING", "ERROR"}, "BB8VISION_LOG_LEVEL 非法：%s" % value)
                    self.log.level = value
                self.env_overrides[key] = env[key]
        self._validate_cross()
        return self

    def to_public_dict(self) -> Dict[str, Any]:
        d = asdict(self)
        d.pop("env_overrides", None)
        return d


def load_config(path: Optional[str] = None, environ: Optional[Dict[str, str]] = None) -> Config:
    """读取配置。路径优先级：参数 > BB8VISION_CONFIG 环境变量 > 包内 config.json。"""
    cfg_path = path or os.environ.get(CONFIG_ENV) or DEFAULT_CONFIG_PATH
    if not os.path.isfile(cfg_path):
        raise ConfigError("配置文件不存在：%s" % cfg_path)
    with open(cfg_path, "r", encoding="utf-8") as f:
        try:
            raw = json.load(f)
        except json.JSONDecodeError as exc:
            raise ConfigError("配置文件不是合法 JSON：%s（%s）" % (cfg_path, exc)) from exc
    cfg = Config.from_dict(raw)
    cfg.source_path = cfg_path
    cfg.apply_env(environ)
    return cfg
