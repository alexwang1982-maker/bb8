# -*- coding: utf-8 -*-
"""P1 只读视觉观察器 —— 命令行入口。

用法（P1：默认 enabled=false，不连摄像头）：
  python run_observer.py --check                       # 只校验配置/解码器/锁，不联网
  python run_observer.py --check --replay-dir <dir>    # 校验 + 列出可回放样本
  python run_observer.py --replay-dir <dir> --seconds 30   # 离线回放（不联网，来源标 replay）
  python run_observer.py                               # 仅当 enabled=true 才连流
  python run_observer.py --show-status                 # 打印上一次运行的状态文件

退出码见 observer.py 顶部说明。
"""
from __future__ import annotations

import argparse
import json
import logging
import logging.handlers
import os
import sys
from typing import Any, Dict, Optional

from . import OBSERVER_VERSION
from .config import ConfigError, load_config
from .instance import probe_lock
from .observer import (EXIT_CONFIG, EXIT_INTERNAL, EXIT_LOCKED, EXIT_OK,
                       Observer, install_signal_handlers)
from .replay import ReplayError, ReplaySource, list_frames


def _setup_logging(cfg, cli_level: Optional[str]) -> logging.Logger:
    logger = logging.getLogger("bb8vision")
    logger.setLevel(logging.DEBUG)
    logger.handlers.clear()
    logger.propagate = False

    level_name = (cli_level or cfg.log.level).upper()
    level = getattr(logging, level_name, logging.INFO)
    fmt = logging.Formatter("%(asctime)s %(levelname)s %(name)s %(message)s",
                            datefmt="%Y-%m-%d %H:%M:%S")

    try:
        log_dir = os.path.dirname(cfg.log.file)
        if log_dir:
            os.makedirs(log_dir, exist_ok=True)
        fh = logging.handlers.RotatingFileHandler(
            cfg.log.file, maxBytes=cfg.log.max_bytes,
            backupCount=cfg.log.backup_count, encoding="utf-8")
        fh.setLevel(level)
        fh.setFormatter(fmt)
        logger.addHandler(fh)
    except OSError as exc:
        print("警告：日志文件打不开（%s），只输出到控制台" % exc, file=sys.stderr)

    ch = logging.StreamHandler(sys.stderr)
    ch.setLevel(level)
    ch.setFormatter(fmt)
    logger.addHandler(ch)
    return logger


def _check_report(cfg, replay_dir: Optional[str]) -> Dict[str, Any]:
    """不联网的启动前检查。"""
    report: Dict[str, Any] = {
        "version": OBSERVER_VERSION,
        "config_path": cfg.source_path,
        "enabled": cfg.enabled,
        "stream_url": cfg.camera.url,
        "data_dir": cfg.events.dir,
        "data_dir_exists": os.path.isdir(cfg.events.dir),
        "log_file": cfg.log.file,
        "status_file": cfg.runtime.status_file,
        "stop_file": cfg.runtime.stop_file,
        "limits": {
            "buffer_frames": cfg.buffer.max_frames,
            "buffer_bytes": cfg.buffer.max_bytes,
            "events_total": cfg.events.max_total,
            "events_per_minute": cfg.events.max_per_minute,
            "reconnect_attempts": cfg.reconnect.max_attempts,
            "max_seconds": cfg.runtime.max_seconds,
        },
        "env_overrides": cfg.env_overrides,
        "problems": [],
    }
    try:
        from .imaging import backend
        report["decoder"] = backend()
    except Exception as exc:
        report["decoder"] = None
        report["problems"].append("解码器不可用：%s" % exc)

    lock = probe_lock(os.path.join(cfg.events.dir, "observer.lock"))
    report["lock"] = lock
    if lock.get("held"):
        report["problems"].append("已有实例在运行：%s" % lock.get("owner"))

    if replay_dir:
        try:
            frames = list_frames(replay_dir)
            report["replay_frames"] = len(frames)
            report["replay_sample"] = [os.path.basename(p) for p in frames[:3]]
        except ReplayError as exc:
            report["problems"].append(str(exc))

    report["network_will_be_used"] = bool(cfg.enabled and not replay_dir)
    report["ready"] = not report["problems"]
    return report


def main(argv: Optional[list] = None) -> int:
    ap = argparse.ArgumentParser(description="BB-8 P1 只读视觉观察器（不调模型、不控制设备）")
    ap.add_argument("--config", help="配置文件路径（默认包内 config.json，或 BB8VISION_CONFIG）")
    ap.add_argument("--check", action="store_true", help="只做配置/解码器/锁检查，不联网")
    ap.add_argument("--replay-dir", help="离线回放目录（jpg），不联网；事件 source=replay")
    ap.add_argument("--replay-interval", type=float, default=0.0, help="回放每帧间隔秒")
    ap.add_argument("--seconds", type=float, help="覆盖 runtime.max_seconds")
    ap.add_argument("--max-events", type=int, help="覆盖 events.max_total")
    ap.add_argument("--log-level", choices=["DEBUG", "INFO", "WARNING", "ERROR"])
    ap.add_argument("--show-status", action="store_true", help="打印状态文件后退出")
    ap.add_argument("--json", action="store_true", help="--check 结果用 JSON 输出")
    args = ap.parse_args(argv)

    try:
        cfg = load_config(args.config)
    except ConfigError as exc:
        print("配置错误：%s" % exc, file=sys.stderr)
        return EXIT_CONFIG

    if args.seconds is not None:
        cfg.runtime.max_seconds = max(0.0, float(args.seconds))
    if args.max_events is not None:
        cfg.events.max_total = max(1, int(args.max_events))

    if args.show_status:
        try:
            with open(cfg.runtime.status_file, "r", encoding="utf-8") as f:
                print(f.read())
            return EXIT_OK
        except OSError as exc:
            print("状态文件读不到：%s" % exc, file=sys.stderr)
            return EXIT_INTERNAL

    if args.check:
        report = _check_report(cfg, args.replay_dir)
        if args.json:
            print(json.dumps(report, ensure_ascii=False, indent=1))
        else:
            for k, v in report.items():
                print("%-22s %s" % (k + ":", v))
        return EXIT_OK if report["ready"] else EXIT_CONFIG

    logger = _setup_logging(cfg, args.log_level)

    if args.replay_dir:
        try:
            replay = ReplaySource(args.replay_dir, args.replay_interval)
        except ReplayError as exc:
            logger.error("回放源不可用：%s", exc)
            return EXIT_CONFIG
    else:
        replay = None
        if not cfg.enabled:
            msg = ("观察器未启用（config.enabled=false）。P1 阶段禁止自动连接摄像头，"
                   "确认供电验收通过后把 enabled 改为 true 再启动。")
            logger.warning(msg)
            print(msg)
            return EXIT_OK

    obs = Observer(cfg, logger, replay=replay)
    try:
        obs.setup()
    except Exception as exc:
        from .instance import InstanceBusy
        if isinstance(exc, InstanceBusy):
            logger.error("单实例检查失败：%s", exc)
            return EXIT_LOCKED
        logger.error("启动失败：%s", exc)
        return EXIT_INTERNAL

    install_signal_handlers(obs, logger)
    try:
        code = obs.run()
    except Exception as exc:  # 兜底：任何未预期异常都要释放锁
        logger.exception("观察器异常退出：%s", exc)
        code = EXIT_INTERNAL
    finally:
        obs.close()
    if obs.fatal_reason:
        logger.error("退出原因：%s", obs.fatal_reason)
    logger.info("观察器退出，code=%d", code)
    return code


if __name__ == "__main__":
    sys.exit(main())
