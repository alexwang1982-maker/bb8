# -*- coding: utf-8 -*-
"""Bridge 统一取帧入口静态回归（AST，不导入 bridge，不启服务）。"""
import ast
import os
import unittest

BRIDGE = r"G:\openmuse\xiaozhi-server\bridge\bridge.py"


def _func_calls(tree, name):
    for node in ast.walk(tree):
        if isinstance(node, ast.FunctionDef) and node.name == name:
            return [n.func.id for n in ast.walk(node)
                    if isinstance(n, ast.Call) and isinstance(n.func, ast.Name)]
    return None


class BridgeUnifiedGateTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with open(BRIDGE, "r", encoding="utf-8", errors="replace") as fh:
            cls.tree = ast.parse(fh.read())
        cls.funcs = {n.name: n for n in ast.walk(cls.tree)
                     if isinstance(n, ast.FunctionDef)}

    def test_01_unified_entry_exists(self):
        self.assertIn("get_vision_image", self.funcs)

    def test_02_entries_do_not_call_capture_image_directly(self):
        for name in ("vision_look", "vision_watch", "remember_face", "recognize_face"):
            calls = _func_calls(self.tree, name)
            self.assertIsNotNone(calls, name)
            self.assertNotIn("capture_image", calls, "%s 仍直接调用 capture_image" % name)
            self.assertIn("get_vision_image", calls, "%s 未走统一入口" % name)

    def test_03_only_unified_entry_calls_capture_image(self):
        direct = []
        for name, node in self.funcs.items():
            if name == "capture_image":
                continue
            for n in ast.walk(node):
                if isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and \
                        n.func.id == "capture_image":
                    direct.append(name)
        self.assertEqual(direct, ["get_vision_image"], direct)

    def test_04_p2_branch_has_no_fallback(self):
        fn = self.funcs["get_vision_image"]
        text = open(BRIDGE, encoding="utf-8", errors="replace").read()
        ifs = [n for n in ast.walk(fn) if isinstance(n, ast.If)]
        p2_if = next(n for n in ifs
                     if any(isinstance(t, ast.Name) and t.id == "P2_LATEST_FRAME"
                            for t in ast.walk(n.test)))
        p2_src = "\n".join(ast.get_source_segment(text, n) or "" for n in p2_if.body)
        self.assertNotIn("capture_image", p2_src, "P2 分支存在 /capture 回退")

    def test_05_vision_look_uses_p2_vision(self):
        calls = _func_calls(self.tree, "vision_look")
        self.assertIn("get_vision_image", calls)
        src = ast.get_source_segment(open(BRIDGE, encoding="utf-8", errors="replace").read(),
                                     self.funcs["vision_look"])
        self.assertIn("p2_vision", src)


if __name__ == "__main__":
    unittest.main()
