# -*- coding: utf-8 -*-
"""Bridge VisionContextStore 确定性并发/容量单元测试（离线，不启服务）。"""
import sys
import unittest

BRIDGE_DIR = r"G:\openmuse\xiaozhi-server\bridge"
if BRIDGE_DIR not in sys.path:
    sys.path.insert(0, BRIDGE_DIR)
from vision_context_store import VisionContextStore  # noqa: E402


class FakeClock:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t


class VisionContextStoreTests(unittest.TestCase):
    def setUp(self):
        self.clock = FakeClock()
        self.store = VisionContextStore(ttl_s=30.0, max_entries=64, clock=self.clock)

    def test_01_session_isolation(self):
        t1 = self.store.begin_request("sessA")
        self.assertTrue(self.store.put("sessA", t1, "A看到杯子", {"frame_seq": 1}))
        t2 = self.store.begin_request("sessB")
        self.assertIsNone(self.store.get_previous("sessB"))
        self.assertEqual(self.store.get_previous("sessA")["observation"], "A看到杯子")
        self.assertTrue(self.store.put("sessB", t2, "B看到书", {"frame_seq": 2}))
        self.assertEqual(self.store.get_previous("sessA")["observation"], "A看到杯子")
        self.assertEqual(self.store.get_previous("sessB")["observation"], "B看到书")

    def test_A_10000_inflight_sessions_token_bounded(self):
        st = VisionContextStore(ttl_s=30.0, max_entries=64, clock=self.clock)
        accepted = 0
        for i in range(10000):
            tok = st.begin_request("s%d" % i)
            if tok is not None:
                accepted += 1
            self.assertLessEqual(st.token_count(), 64)
            self.assertLessEqual(st.state_count(), 64)
        self.assertEqual(accepted, 64)

    def test_B_capacity_rejects_new_session_but_existing_commits(self):
        st = VisionContextStore(ttl_s=30.0, max_entries=3, clock=self.clock)
        toks = {k: st.begin_request(k) for k in ("k0", "k1", "k2")}
        self.assertIsNone(st.begin_request("k3"))
        self.assertTrue(st.put("k0", toks["k0"], "obs0"))
        self.assertEqual(st.get_previous("k0")["observation"], "obs0")
        self.assertIsNone(st.get_previous("k3"))
        self.assertLessEqual(st.state_count(), 3)

    def test_C_ttl_purge_keeps_inflight_token_and_new_request_commits(self):
        t1 = self.store.begin_request("s")
        self.assertTrue(self.store.put("s", t1, "旧观察", {"frame_seq": 1}))
        self.clock.t += 29.0
        t2 = self.store.begin_request("s")
        self.assertIsNotNone(t2)
        self.clock.t += 2.0  # 旧观察已过期
        self.assertIsNone(self.store.get_previous("s"))  # 触发 purge
        self.assertEqual(self.store.token_count(), 1, "TTL 不得删除进行中 token")
        self.assertTrue(self.store.put("s", t2, "新观察", {"frame_seq": 2}))
        self.assertEqual(self.store.get_previous("s")["observation"], "新观察")
        self.assertEqual(self.store.token_count(), 0)

    def test_D_old_request_cannot_overwrite_or_clear_newer(self):
        t1 = self.store.begin_request("s")
        t2 = self.store.begin_request("s")
        self.assertTrue(self.store.put("s", t2, "新观察"))
        self.assertFalse(self.store.put("s", t1, "旧观察"))
        self.assertEqual(self.store.get_previous("s")["observation"], "新观察")
        self.assertFalse(self.store.clear("s", t1))
        self.assertEqual(self.store.get_previous("s")["observation"], "新观察")

    def test_E_ttl_lru_failure_no_token_leak(self):
        # TTL
        t = self.store.begin_request("s")
        self.store.put("s", t, "obs")
        self.clock.t += 31.0
        self.store.get_previous("s")
        self.assertEqual(self.store.token_count(), 0)
        # failure clear
        t = self.store.begin_request("f")
        self.store.clear("f", t)
        self.assertEqual(self.store.token_count(), 0)
        # LRU eviction path (direct internal setup; deterministic)
        st = VisionContextStore(ttl_s=30.0, max_entries=3, clock=self.clock)
        tnew = st.begin_request("new")
        for i in range(3):
            st._data["k%d" % i] = {"observation": "x", "created_at": self.clock()}
        self.assertTrue(st.put("new", tnew, "newobs"))
        self.assertEqual(st.token_count(), 0)

    def test_F_new_request_reads_valid_previous_observation(self):
        t1 = self.store.begin_request("s")
        self.store.put("s", t1, "上一轮看到杯子")
        t2 = self.store.begin_request("s")
        prev = self.store.get_previous("s")
        self.assertIsNotNone(prev)
        self.assertEqual(prev["observation"], "上一轮看到杯子")
        self.assertTrue(self.store.put("s", t2, "本轮看到书"))
        self.assertEqual(self.store.get_previous("s")["observation"], "本轮看到书")

    def test_06_no_image_payload_and_empty_key(self):
        self.assertIsNone(self.store.begin_request(None))
        self.assertIsNone(self.store.begin_request(""))
        t = self.store.begin_request("s")
        self.assertFalse(self.store.put("s", t, "obs", {"jpeg": b"x"}))
        self.assertIsNone(self.store.get_previous("s"))
        t = self.store.begin_request("s")  # 失败提交已回收 token，需重新登记
        self.assertTrue(self.store.put("s", t, "obs", {"frame_seq": 9, "frame_sha256": "abc"}))
        e = self.store.get_previous("s")
        self.assertNotIn("jpeg", e)
        self.assertEqual(e["frame_seq"], 9)
        self.assertEqual(e["frame_sha256"], "abc")

    def test_07_context_text_limit_and_session_key_source(self):
        t = self.store.begin_request("s")
        self.store.put("s", t, "x" * 1000)
        self.assertEqual(len(self.store.get_previous("s")["observation"]), 800)
        with open(r"G:\openmuse\xiaozhi-server\bridge\bridge.py", encoding="utf-8", errors="replace") as fh:
            src = fh.read()
        start = src.index("def _vision_context_key")
        block = src[start:start + 1200]
        self.assertIn('user_hash', block)
        self.assertNotIn('body.get("user")', block)
        self.assertNotIn('body.get("device_id")', block)


    def test_10_empty_observation_recycles_current_token(self):
        t = self.store.begin_request("s")
        self.assertFalse(self.store.put("s", t, "   "))
        self.assertEqual(self.store.token_count(), 0)
        self.assertIsNone(self.store.get_previous("s"))

    def test_11_illegal_meta_recycles_current_token(self):
        t = self.store.begin_request("s")
        self.assertFalse(self.store.put("s", t, "obs", {"jpeg": b"x"}))
        self.assertEqual(self.store.token_count(), 0)
        self.assertIsNone(self.store.get_previous("s"))

    def test_12_old_token_failure_does_not_affect_new_token(self):
        t1 = self.store.begin_request("s")
        t2 = self.store.begin_request("s")
        self.assertFalse(self.store.put("s", t1, "", {"bytes": 1}))
        self.assertEqual(self.store.token_count(), 1)
        self.assertTrue(self.store.put("s", t2, "新观察", {"frame_seq": 7}))
        self.assertEqual(self.store.get_previous("s")["observation"], "新观察")
        self.assertEqual(self.store.token_count(), 0)

    def test_13_capacity_released_after_failed_put(self):
        st = VisionContextStore(ttl_s=30.0, max_entries=1, clock=self.clock)
        t1 = st.begin_request("s1")
        self.assertIsNone(st.begin_request("s2"))
        self.assertFalse(st.put("s1", t1, "", {"image": b"x"}))
        self.assertEqual(st.token_count(), 0)
        self.assertEqual(st.state_count(), 0)
        t2 = st.begin_request("s2")
        self.assertIsNotNone(t2)
        self.assertTrue(st.put("s2", t2, "obs2"))
        self.assertEqual(st.get_previous("s2")["observation"], "obs2")


if __name__ == "__main__":
    unittest.main()
