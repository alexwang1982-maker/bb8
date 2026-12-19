# -*- coding: utf-8 -*-
"""Bridge 两条视觉路径共用上下文存储、且每轮仍取帧调 VL 的静态回归（AST）。"""
import ast
import unittest

BRIDGE = r"G:\openmuse\xiaozhi-server\bridge\bridge.py"


def _call_names(node):
    return [n.func.id for n in ast.walk(node)
            if isinstance(n, ast.Call) and isinstance(n.func, ast.Name)]


def _method_node(tree, name):
    for n in ast.walk(tree):
        if isinstance(n, ast.FunctionDef) and n.name == name:
            return n
    return None


class BridgeVisionContextPathTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with open(BRIDGE, encoding="utf-8", errors="replace") as fh:
            cls.src = fh.read()
        cls.tree = ast.parse(cls.src)

    def test_01_both_paths_use_shared_context_store(self):
        for name in ("_handle_chat", "_handle_agnes_chat"):
            node = _method_node(self.tree, name)
            self.assertIsNotNone(node, name)
            calls = _call_names(node)
            for helper in ("_vision_context_begin", "_vision_context_success",
                           "_vision_context_failure"):
                self.assertIn(helper, calls, "%s missing %s" % (name, helper))

    def test_02_every_vision_round_still_observes(self):
        look = _method_node(self.tree, "vision_look")
        calls = _call_names(look)
        self.assertIn("get_vision_image", calls)
        self.assertTrue(any(isinstance(n, ast.Attribute) and n.attr == "sha256" and
                            isinstance(n.value, ast.Name) and n.value.id == "hashlib"
                            for n in ast.walk(look)))
        src_segment = ast.get_source_segment(self.src, look)
        self.assertIn("context_text=context_text", src_segment)
        # Context is only passed into VL; no cache-hit early return path.
        self.assertNotIn("return _VISION_CONTEXT.get_previous", src_segment)

    def test_03_bridge_uses_store_module_and_no_device_id_key(self):
        self.assertIn("from vision_context_store import VisionContextStore", self.src)
        node = _method_node(self.tree, "_vision_context_key")
        self.assertIsNotNone(node)
        seg = ast.get_source_segment(self.src, node)
        self.assertIn('user_hash', seg)
        self.assertNotIn('body.get("user")', seg)
        self.assertNotIn('body.get("device_id")', seg)

    def test_04_vision_observe_forwards_context(self):
        node = _method_node(self.tree, "vision_observe")
        seg = ast.get_source_segment(self.src, node)
        self.assertIn("context_text=context_text", seg)
        self.assertIn("meta_out=meta_out", seg)

    def _key_fn(self):
        node = _method_node(self.tree, "_vision_context_key")
        mod = ast.Module(body=[node], type_ignores=[])
        ast.fix_missing_locations(mod)
        ns = {}
        exec(compile(mod, BRIDGE, "exec"), ns)
        return ns["_vision_context_key"]

    def test_04b_rejected_begin_disables_context_read(self):
        node = _method_node(self.tree, "_vision_context_begin")
        seg = ast.get_source_segment(self.src, node)
        self.assertIn("if token is None", seg)
        self.assertLess(seg.index("if token is None"), seg.index("get_previous"))

    def test_05_session_key_isolation(self):
        key_fn = self._key_fn()
        body_a = {"user": "same-user", "extra_body": {"context_envelope": {"user_hash": "A"}}}
        body_b = {"user": "same-user", "extra_body": {"context_envelope": {"user_hash": "B"}}}
        self.assertNotEqual(key_fn(body_a, []), key_fn(body_b, []))
        self.assertEqual(key_fn(body_a, []), key_fn(dict(body_a), []))
        self.assertIsNone(key_fn({"user": "same-user"}, []))
        self.assertIsNone(key_fn({}, []))
        self.assertEqual(key_fn({"conversation_id": "conv-1"}, []), "ctx:conversation_id:conv-1")


if __name__ == "__main__":
    unittest.main()
