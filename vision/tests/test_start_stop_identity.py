# -*- coding: utf-8 -*-
r"""正式 P1 启动方式与 stop 脚本身份校验兼容性测试（不启动生产服务、不连摄像头）。

1. start / stop 脚本使用同一正式根目录 G:\BB8\vision_p2\vision。
2. 正式 -m 启动方式（带 --config 正式路径）必须被 Test-BB8ObserverCommandLine 匹配。
3. 其他目录同名脚本 / 普通 Python 进程必须拒绝。
4. 用真实进程 WMI CommandLine（不是手写字符串）驱动匹配函数验证。
"""
from __future__ import annotations

import os
import subprocess
import sys
import time
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
PKG_ROOT = os.path.dirname(HERE)
OFFICIAL_ROOT = r"G:\BB8\vision_p2\vision"
OFFICIAL_CONFIG = os.path.join(OFFICIAL_ROOT, "observer", "config.json")
PYTHON = r"C:\Users\王坚\AppData\Local\Programs\Python\Python312\python.exe"
NATIVE = os.path.join(PKG_ROOT, "stop_observer_native.ps1")


def _ps_match(command_line: str) -> bool:
    """在 PowerShell 中点源 native 助手，返回匹配结果（只读）。"""
    script = (
        ". '%s'\n"
        "$r = Test-BB8ObserverCommandLine -CommandLine '%s' -Root '%s'\n"
        "if ($r) { 'MATCH' } else { 'NO_MATCH' }"
    ) % (NATIVE, command_line.replace("'", "''"), OFFICIAL_ROOT)
    r = subprocess.run(
        ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", script],
        capture_output=True, text=True, timeout=30)
    if r.returncode != 0:
        raise RuntimeError("PowerShell failed: %s" % r.stderr)
    return r.stdout.strip() == "MATCH"


def _real_commandline(extra_args: list, hold_s: float = 2.0) -> str:
    """启动一个不联网的短命 Python 进程，用 WMI 读取其真实 CommandLine。"""
    p = subprocess.Popen([PYTHON, "-c", "import time; time.sleep(%s)" % hold_s] + extra_args)
    try:
        deadline = time.time() + 3.0
        while time.time() < deadline:
            if p.poll() is not None:
                break
            r = subprocess.run(
                ["powershell", "-NoProfile", "-Command",
                 "(Get-CimInstance Win32_Process -Filter \"ProcessId=%d\").CommandLine" % p.pid],
                capture_output=True, text=True, timeout=20)
            cl = r.stdout.strip()
            if cl:
                return cl
            time.sleep(0.1)
        raise RuntimeError("WMI 未返回 CommandLine")
    finally:
        if p.poll() is None:
            p.kill()
            p.wait(timeout=5)


class StartStopIdentityTests(unittest.TestCase):
    def test_01_scripts_share_official_root(self):
        for name in ("start_observer.ps1", "stop_observer.ps1"):
            path = os.path.join(PKG_ROOT, name)
            with open(path, encoding="utf-8") as fh:
                text = fh.read()
            self.assertIn("$root = '%s'" % OFFICIAL_ROOT, text, "%s 未使用正式根目录" % name)

    def test_02_start_script_passes_official_config(self):
        path = os.path.join(PKG_ROOT, "start_observer.ps1")
        with open(path, encoding="utf-8") as fh:
            text = fh.read()
        self.assertIn("-ArgumentList '-m', 'observer.run_observer', '--config', $cfgFull", text)

    def test_03_official_form_matches_real_commandline(self):
        cl = _real_commandline(["-m", "observer.run_observer", "--config", OFFICIAL_CONFIG])
        self.assertIn("observer.run_observer", cl)
        self.assertIn(OFFICIAL_ROOT, cl)
        self.assertTrue(_ps_match(cl), "正式启动方式的真实命令行必须匹配：%s" % cl)

    def test_04_foreign_same_name_script_rejected(self):
        foreign_cfg = r"D:\other\observer\config.json"
        cl = _real_commandline(["-m", "observer.run_observer", "--config", foreign_cfg])
        self.assertFalse(_ps_match(cl), "其他目录同名脚本/配置必须拒绝：%s" % cl)
        cl2 = _real_commandline([r"D:\other\observer\run_observer.py"])
        self.assertFalse(_ps_match(cl2), "其他目录 run_observer.py 必须拒绝：%s" % cl2)

    def test_05_plain_python_process_rejected(self):
        cl = _real_commandline([r"D:\other\job_worker.py"])
        self.assertFalse(_ps_match(cl), "普通 Python 进程必须拒绝：%s" % cl)


if __name__ == "__main__":
    unittest.main(verbosity=2)
