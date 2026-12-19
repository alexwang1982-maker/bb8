# -*- coding: utf-8 -*-
r"""BB-8 P2 离线测试：只读 P1 共享最新帧（不连摄像头、不启动服务）。

覆盖：
- LatestFrameReader 有效帧/缺失/过期/损坏/生产者退出/io_error/超时；
- P1 正常停止（删除共享文件）后 P2 不接受旧帧；
- p2_vision 成功/失败返回结构；
- Bridge vision_look 的 P2 成功、Reader 失败、VL 失败、import 失败、运行异常
  均不调用 capture_image()；P2 关闭时原流程不变；
- 静态检查 P2 生产路径无摄像头直连与旧采集逻辑。
"""
from __future__ import annotations

import ast
import base64
import importlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import types
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)
VISION_DIR = os.path.join(ROOT, "vision")
if VISION_DIR not in sys.path:
    sys.path.insert(0, VISION_DIR)

import p2_frame_source as srcmod  # noqa: E402
import p2_vision  # noqa: E402
from observer import latest_frame_io as lf  # noqa: E402

BRIDGE = r"G:\openmuse\xiaozhi-server\bridge\bridge.py"
P1_CONFIG = os.path.join(VISION_DIR, "observer", "config.json")


def make_jpeg(tag=1, size=96):
    return b"\xff\xd8" + bytes([tag % 256]) * size + b"\xff\xd9"


class LatestFrameReaderTests(unittest.TestCase):
    def setUp(self):
        base = r"D:\Temp\opencode"
        os.makedirs(base, exist_ok=True)
        self.tmp = tempfile.mkdtemp(prefix="bb8_p2_test_", dir=base)
        self.path = os.path.join(self.tmp, "latest_frame.bin")

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _write(self, seq=1, jpeg=None, **kw):
        lf.write_latest_frame(
            self.path, seq=seq, jpeg=jpeg if jpeg is not None else make_jpeg(seq),
            ts_wall=time.time(), width=320, height=240, **kw)

    def test_01_valid_shared_frame(self):
        jpeg = make_jpeg(7, 120)
        self._write(seq=42, jpeg=jpeg)
        r = srcmod.LatestFrameReader(path=self.path, max_age_ms=5000)
        got = r.get(5000)
        self.assertIsNotNone(got)
        self.assertEqual(got[0], jpeg)
        self.assertEqual(got[2], 42)
        self.assertGreaterEqual(got[1], 0.0)
        self.assertEqual(r.last_reason, "")
        self.assertEqual(r.last_seq, 42)
        self.assertEqual(r.stats()["path"], self.path)

    def test_02_missing(self):
        r = srcmod.LatestFrameReader(path=self.path, max_age_ms=1000, wait_ms=0)
        self.assertIsNone(r.get())
        self.assertEqual(r.last_reason, "missing")
        self.assertEqual(r.status, "missing")

    def test_03_stale(self):
        self._write(seq=1, tick_ms=lf.now_tick_ms() - 100000,
                    boot_id=lf.current_boot_id())
        r = srcmod.LatestFrameReader(path=self.path, max_age_ms=100, wait_ms=0)
        self.assertIsNone(r.get(100))
        self.assertEqual(r.last_reason, "stale")

    def test_04_malformed(self):
        with open(self.path, "wb") as fh:
            fh.write(b"not a valid shared frame")
        r = srcmod.LatestFrameReader(path=self.path, max_age_ms=1000, wait_ms=0)
        self.assertIsNone(r.get())
        self.assertEqual(r.last_reason, "malformed")

    def test_05_producer_dead(self):
        child = (
            "import sys,time\n"
            "sys.path.insert(0, sys.argv[2])\n"
            "from observer.latest_frame_io import write_latest_frame\n"
            "write_latest_frame(sys.argv[1], seq=77, "
            "jpeg=b'\\xff\\xd8' + b'x'*80 + b'\\xff\\xd9', "
            "ts_wall=time.time(), width=32, height=24)\n"
        )
        proc = subprocess.run([sys.executable, "-B", "-c", child, self.path, VISION_DIR],
                              capture_output=True, text=True, timeout=30)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        r = srcmod.LatestFrameReader(path=self.path, max_age_ms=100000, wait_ms=0,
                                     require_alive=True)
        self.assertIsNone(r.get(100000))
        self.assertEqual(r.last_reason, "producer_dead")
        # 证明文件本身存在且新鲜，拒绝来自生产者存活校验
        r2 = srcmod.LatestFrameReader(path=self.path, max_age_ms=100000, wait_ms=0,
                                      require_alive=False)
        self.assertIsNotNone(r2.get(100000))

    def test_06_io_error(self):
        dir_path = os.path.join(self.tmp, "dirframe.bin")
        os.makedirs(dir_path)
        r = srcmod.LatestFrameReader(path=dir_path, max_age_ms=1000, wait_ms=0)
        self.assertIsNone(r.get())
        self.assertEqual(r.last_reason, "io_error")

    def test_07_timeout(self):
        t0 = time.monotonic()
        r = srcmod.LatestFrameReader(path=self.path, max_age_ms=1000, wait_ms=50)
        self.assertIsNone(r.get())
        elapsed = time.monotonic() - t0
        self.assertEqual(r.last_reason, "timeout")
        self.assertGreaterEqual(elapsed, 0.03)
        self.assertLess(elapsed, 1.0)
        self.assertLessEqual(r.wait_ms, srcmod.MAX_WAIT_MS)

    def test_08_p1_normal_stop_rejects_old_frame(self):
        self._write(seq=5)
        r = srcmod.LatestFrameReader(path=self.path, max_age_ms=100000, wait_ms=0)
        self.assertIsNotNone(r.get(100000))
        os.unlink(self.path)  # 模拟 P1 正常 close 删除共享帧
        self.assertIsNone(r.get(100000))
        self.assertEqual(r.last_reason, "missing")

    def test_09_shared_path_matches_p1_config_and_env_override(self):
        with open(P1_CONFIG, encoding="utf-8") as fh:
            cfg = json.load(fh)
        self.assertFalse(cfg["share"]["enabled"])
        self.assertEqual(
            os.path.normcase(os.path.normpath(srcmod.DEFAULT_SHARED_FRAME)),
            os.path.normcase(os.path.normpath(cfg["share"]["file"])))
        old = os.environ.get("BB8_P1_SHARED_FRAME")
        try:
            os.environ["BB8_P1_SHARED_FRAME"] = self.path
            r = srcmod.LatestFrameReader()
            self.assertEqual(r.path, self.path)
        finally:
            if old is None:
                os.environ.pop("BB8_P1_SHARED_FRAME", None)
            else:
                os.environ["BB8_P1_SHARED_FRAME"] = old

    def test_10_wait_is_bounded(self):
        old = os.environ.get("BB8_P2_FRAME_WAIT_MS")
        try:
            os.environ["BB8_P2_FRAME_WAIT_MS"] = "999999"
            r = srcmod.LatestFrameReader(path=self.path)
            self.assertEqual(r.wait_ms, srcmod.MAX_WAIT_MS)
            os.environ["BB8_P2_FRAME_WAIT_MS"] = "-5"
            r2 = srcmod.LatestFrameReader(path=self.path)
            self.assertEqual(r2.wait_ms, 0.0)
        finally:
            if old is None:
                os.environ.pop("BB8_P2_FRAME_WAIT_MS", None)
            else:
                os.environ["BB8_P2_FRAME_WAIT_MS"] = old


class VisionCallTests(unittest.TestCase):
    def test_01_payload_matches_existing_vision_look_and_non_stream(self):
        j = make_jpeg()
        payload = p2_vision.build_payload("你看到了什么", j, "Qwen/Qwen3-VL-8B-Instruct")
        self.assertNotIn("stream", payload)
        self.assertEqual(payload["max_tokens"], 300)
        self.assertEqual(payload["model"], "Qwen/Qwen3-VL-8B-Instruct")
        user = payload["messages"][1]["content"]
        self.assertTrue(user[0]["image_url"]["url"].startswith("data:image/jpeg;base64,"))
        self.assertEqual(user[1]["text"], "你看到了什么")

    def test_02_answer_success_and_failure_shapes(self):
        class Resp:
            def __init__(self, data):
                self.data = data

            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

            def read(self):
                return self.data

        def ok_opener(req, timeout):
            return Resp(json.dumps({"choices": [{"message": {"content": "看到了一个人"}}],
                                    "usage": {"prompt_tokens": 1}}).encode())

        out = p2_vision.answer("q", make_jpeg(), "m", "k", "https://x.invalid", 6.0,
                               opener=ok_opener)
        self.assertEqual(out["reply"], "看到了一个人")
        self.assertFalse(out["stream"])
        self.assertEqual(out["usage"]["prompt_tokens"], 1)

        def bad_opener(req, timeout):
            raise RuntimeError("network down")

        out2 = p2_vision.answer("q", make_jpeg(), "m", "k", "https://x.invalid", 6.0,
                                opener=bad_opener)
        self.assertEqual(out2["reply"], "")
        self.assertIn("network down", out2["error"])

    def test_03_no_control_tool_imports(self):
        with open(os.path.join(ROOT, "p2_vision.py"), encoding="utf-8") as fh:
            code = fh.read()
        for forbidden in ("motor", "servo", "head_move", "move_head", "self.camera.move"):
            self.assertNotIn(forbidden, code.lower())


class BridgeVisionLookP2Tests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with open(BRIDGE, encoding="utf-8") as fh:
            cls.src = fh.read()
        tree = ast.parse(cls.src)
        gvi = next(n for n in tree.body
                   if isinstance(n, ast.FunctionDef) and n.name == "get_vision_image")
        fn = next(n for n in tree.body
                  if isinstance(n, ast.FunctionDef) and n.name == "vision_look")
        mod = ast.Module(body=[gvi, fn], type_ignores=[])
        ast.fix_missing_locations(mod)
        cls.code = compile(mod, BRIDGE, "exec")

    def _run_with_modules(self, p2_enabled, reader=None, vl_answer=None, import_fail=False):
        capture_calls = []
        sentinel = object()
        saved = {k: sys.modules.get(k, sentinel) for k in ("p2_frame_source", "p2_vision")}

        class Resp:
            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

            def read(self):
                return json.dumps({"choices": [{"message": {"content": "原有回答"}}]}).encode()

        class FakeRequest:
            def __init__(self, *a, **k):
                pass

        fake_urllib = types.SimpleNamespace(request=types.SimpleNamespace(
            Request=FakeRequest, urlopen=lambda req, timeout=None: Resp()))
        ns = {
            "__builtins__": __builtins__,
            "time": time,
            "base64": base64,
            "json": json,
            "urllib": fake_urllib,
            "P2_LATEST_FRAME": p2_enabled,
            "P2_FRAME_MAX_AGE_MS": 800.0,
            "VISION_FAIL_MSG": "VISION_FAIL_MSG",
            "SF_VISION_MODEL": "model",
            "SF_VISION_KEY": "key",
            "SF_VISION_TIMEOUT": 1.0,
            "capture_image": lambda: (capture_calls.append(1) or make_jpeg()),
        }
        exec(self.code, ns)
        try:
            if import_fail:
                sys.modules["p2_frame_source"] = None
                sys.modules["p2_vision"] = None
            else:
                sys.modules["p2_frame_source"] = types.SimpleNamespace(get_global=lambda: reader)
                sys.modules["p2_vision"] = types.SimpleNamespace(answer=lambda *a, **k: vl_answer)
            result = ns["vision_look"]("你看到了什么")
        finally:
            for k, v in saved.items():
                if v is sentinel:
                    sys.modules.pop(k, None)
                else:
                    sys.modules[k] = v
        return result, len(capture_calls)

    def test_01_vl_success_no_capture(self):
        class Reader:
            last_reason = ""

            def get(self, max_age_ms):
                return (make_jpeg(), 12.0, 5)

        res, caps = self._run_with_modules(
            True, Reader(), {"reply": "看到了", "ms": 1.0, "usage": {"a": 1}})
        self.assertEqual(res, "看到了")
        self.assertEqual(caps, 0, "P2 成功时不得调用 capture_image")

    def test_02_reader_failure_no_capture(self):
        class Reader:
            last_reason = "missing"

            def get(self, max_age_ms):
                return None

        res, caps = self._run_with_modules(True, Reader(), {"reply": "x"})
        self.assertEqual(res, "VISION_FAIL_MSG")
        self.assertEqual(caps, 0, "Reader 失败时不得回退 capture_image")

    def test_03_vl_failure_no_capture(self):
        class Reader:
            last_reason = ""

            def get(self, max_age_ms):
                return (make_jpeg(), 1.0, 1)

        res, caps = self._run_with_modules(
            True, Reader(), {"reply": "", "ms": 2.0, "error": "vl boom"})
        self.assertEqual(res, "VISION_FAIL_MSG")
        self.assertEqual(caps, 0, "VL 失败时不得回退 capture_image")

    def test_04_import_failure_no_capture(self):
        res, caps = self._run_with_modules(True, import_fail=True)
        self.assertEqual(res, "VISION_FAIL_MSG")
        self.assertEqual(caps, 0, "模块导入失败时不得回退 capture_image")

    def test_05_runtime_exception_no_capture(self):
        class Reader:
            last_reason = ""

            def get(self, max_age_ms):
                raise RuntimeError("reader boom")

        res, caps = self._run_with_modules(True, Reader(), {"reply": "x"})
        self.assertEqual(res, "VISION_FAIL_MSG")
        self.assertEqual(caps, 0, "运行异常时不得回退 capture_image")

    def test_06_p2_disabled_original_path_unchanged(self):
        res, caps = self._run_with_modules(False)
        self.assertEqual(res, "原有回答")
        self.assertEqual(caps, 1, "P2 关闭时必须走原有 capture_image 路径")

    def test_07_static_checks(self):
        self.assertIn('os.environ.get("BB8_P2_LATEST_FRAME", "0")', self.src)
        self.assertIn("if P2_LATEST_FRAME:", self.src)
        self.assertNotIn("-> fallback capture", self.src,
                         "P2 分支不得保留 fallback capture")
        with open(os.path.join(ROOT, "p2_frame_source.py"), encoding="utf-8") as fh:
            p2code = fh.read()
        for token in ("socket", "create_connection", "Mjpeg", "_Mutex",
                      "BB8VisionObserverP1", "BB8_P2_CAM_HOST", "BB8_CAM_URL",
                      "192.168.1.8", "_Client", "FrameStore", "FrameSource"):
            self.assertNotIn(token, p2code, "P2 生产路径不得包含旧采集/直连逻辑：%s" % token)
        self.assertIn("LatestFrameReader", p2code)
        self.assertIn("read_latest_frame", p2code)


class P2ImportIsolationTests(unittest.TestCase):
    """证明 P2 始终从指定 P1 文件独立加载 latest_frame_io：
    sys.path 不变、不占用 observer/tests 名、不受 observer 名称冲突影响。
    """

    _WATCH = ("observer", "observer.latest_frame_io", "tests",
              "_bb8_p2_latest_frame_io")

    def setUp(self):
        self._sentinel = object()
        self._saved_modules = {k: sys.modules.get(k, self._sentinel) for k in self._WATCH}
        self._saved_path = list(sys.path)
        import observer
        self._real_observer = observer

    def tearDown(self):
        for k, v in self._saved_modules.items():
            if v is self._sentinel:
                sys.modules.pop(k, None)
            else:
                sys.modules[k] = v
        sys.path[:] = self._saved_path
        importlib.reload(srcmod)

    def _reload_isolated(self):
        before = list(sys.path)
        importlib.reload(srcmod)
        self.assertEqual(sys.path, before, "P2 导入不得改变 sys.path")

    def _assert_from_specified_file(self):
        expected = os.path.normcase(os.path.abspath(srcmod._LATEST_FRAME_IO_PATH))
        actual = os.path.normcase(os.path.abspath(srcmod._io.__file__))
        self.assertEqual(actual, expected, "P2 必须从指定 P1 文件加载")
        self.assertEqual(srcmod._io.__name__, srcmod._P2_IO_MODULE_NAME)
        self.assertIs(srcmod.read_latest_frame, srcmod._io.read_latest_frame)
        self.assertIs(srcmod.FrameUnavailable, srcmod._io.FrameUnavailable)

    def _assert_functional(self):
        tmpdir = tempfile.mkdtemp(prefix="bb8_p2_iso_", dir=r"D:\Temp\opencode")
        try:
            p = os.path.join(tmpdir, "latest_frame.bin")
            jpeg = make_jpeg(9, 100)
            srcmod._io.write_latest_frame(
                p, seq=909, jpeg=jpeg, ts_wall=time.time(), width=64, height=48)
            fr = srcmod.read_latest_frame(p, max_age_ms=5000)
            self.assertEqual(fr.seq, 909)
            self.assertEqual(fr.jpeg, jpeg)
        finally:
            shutil.rmtree(tmpdir, ignore_errors=True)

    def test_01_observer_already_loaded(self):
        self.assertIn("observer", sys.modules)
        self.assertIs(sys.modules["observer"], self._real_observer)
        self._reload_isolated()
        self._assert_from_specified_file()
        self.assertIsNot(srcmod._io, sys.modules.get("observer.latest_frame_io"))
        self._assert_functional()

    def test_02_observer_name_conflict(self):
        fake_io = types.ModuleType("observer.latest_frame_io")

        def fake_reader(*a, **k):
            raise AssertionError("P2 不应调用冲突模块的 read_latest_frame")

        fake_io.read_latest_frame = fake_reader
        fake_io.FrameUnavailable = type("FrameUnavailable", (Exception,), {})
        fake_obs = types.ModuleType("observer")
        fake_obs.latest_frame_io = fake_io
        sys.modules["observer"] = fake_obs
        sys.modules["observer.latest_frame_io"] = fake_io
        self._reload_isolated()
        self._assert_from_specified_file()
        self.assertIsNot(srcmod.read_latest_frame, fake_reader,
                         "P2 不得使用 observer 名称冲突模块的函数")
        self.assertIsNot(srcmod.FrameUnavailable, fake_io.FrameUnavailable)
        self._assert_functional()

    def test_03_clean_import(self):
        sys.modules.pop("_bb8_p2_latest_frame_io", None)
        sys.modules["observer"] = self._real_observer
        sys.modules.pop("observer.latest_frame_io", None)
        self._reload_isolated()
        self._assert_from_specified_file()
        self.assertIn("_bb8_p2_latest_frame_io", sys.modules)
        self._assert_functional()

    def test_04_clean_process_no_syspath_change(self):
        # 全新 Python 进程：只 import p2_frame_source，验证 sys.path 与命名空间不变
        code = (
            "import sys, os\n"
            "root = sys.argv[1]\n"
            "sys.path.insert(0, root)\n"  # 仅为让 p2_frame_source 可导入的测试脚手架
            "before = list(sys.path)\n"
            "import p2_frame_source as m\n"
            "after = list(sys.path)\n"
            "assert before == after, ('sys.path changed', before, after)\n"
            "assert os.path.normcase(os.path.abspath(m._io.__file__)) == "
            "os.path.normcase(os.path.abspath(m._LATEST_FRAME_IO_PATH))\n"
            "assert 'observer' not in sys.modules, 'observer namespace polluted'\n"
            "assert 'tests' not in sys.modules, 'tests namespace polluted'\n"
            "print('CLEAN_OK')\n"
        )
        proc = subprocess.run([sys.executable, "-B", "-c", code, ROOT],
                              capture_output=True, text=True, timeout=60)
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertIn("CLEAN_OK", proc.stdout)


if __name__ == "__main__":
    unittest.main(verbosity=2)
