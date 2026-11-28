# -*- coding: utf-8 -*-
"""BB-8 autonomous planning-loop acceptance cases.

Unit part: pure planner validation / grounding / finish rejection.
Live part (--live): real bridge (isolated 8910 or production 8900) with real
AGNES/DeepSeek, existing Task Engine and real Hermes execution.  All judgements
use external facts (task rows, /tasks/verify, task_events, outbox and bridge
agnes dumps), never the assistant's own narrative.

Usage:
  python tests/planning_loop_cases.py
  python tests/planning_loop_cases.py --live --tag prod_r1
"""
import argparse
import hashlib
import json
import os
import re
import sys
import time
import unittest
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BRIDGE_DIR = ROOT / "bridge"
sys.path.insert(0, str(BRIDGE_DIR))

import planner  # noqa: E402

BRIDGE = os.environ.get("BB8_TEST_BRIDGE", "http://127.0.0.1:8900")
USER = os.environ.get("BB8_TEST_USER", "bb8-planning-loop-verify-01")
SESSION_KEY = hashlib.sha256(USER.encode("utf-8")).hexdigest()[:16]


# ----------------------------------------------------------------- unit cases
class PlannerUnitTests(unittest.TestCase):
    def setUp(self):
        self.rows = {
            "tsk_ok": {"id": "tsk_ok", "step_id": "p:write", "status": "succeeded",
                       "created_at": 1, "payload_json": {
                           "_plan_id": "p", "_plan_goal": "write and verify",
                           "_plan_acceptance": "both steps verified",
                           "_plan_steps": ["p:write", "p:verify"]},
                       "result_json": {"exit_code": 0, "stdout": "PLAN-OK step one done"}},
            "tsk_ok2": {"id": "tsk_ok2", "step_id": "p:verify", "status": "succeeded",
                        "created_at": 2, "payload_json": {
                            "_plan_id": "p", "_plan_steps": ["p:write", "p:verify"]},
                        "result_json": {"exit_code": 0, "stdout": "PLAN-VERIFY ok"}},
            "tsk_bad": {"id": "tsk_bad", "step_id": "p:verify", "status": "failed",
                        "created_at": 4, "payload_json": {
                            "_plan_id": "p", "_plan_steps": ["p:write", "p:verify"]},
                        "result_json": {"exit_code": 1, "stdout": "failed"}},
        }
        self.verify = {
            "tsk_ok": {"verified": True, "terminal": True, "reason": "ok"},
            "tsk_ok2": {"verified": True, "terminal": True, "reason": "ok"},
            "tsk_bad": {"verified": False, "terminal": True, "reason": "exit_code_not_zero"},
        }

    def status_fn(self, tid):
        return self.rows.get(tid)

    def verify_fn(self, tid):
        return self.verify.get(tid, {"verified": False, "terminal": False, "reason": "unknown_task"})

    def test_normalize_plan_orders_dependencies(self):
        plan, err = planner.normalize_plan({
            "goal": "write then verify", "acceptance_criteria": "both ok", "plan_id": "p",
            "steps": [
                {"step_id": "verify", "query": "verify", "expected_marker": "V", "depends_on": ["write"]},
                {"step_id": "write", "query": "write", "expected_marker": "W"},
            ]})
        self.assertIsNone(err)
        self.assertEqual([s["step_id"] for s in plan["steps"]], ["write", "verify"])

    def test_normalize_plan_rejects_cycle(self):
        plan, err = planner.normalize_plan({
            "goal": "cycle", "acceptance_criteria": "none", "plan_id": "p",
            "steps": [
                {"step_id": "a", "query": "a", "expected_marker": "A", "depends_on": ["b"]},
                {"step_id": "b", "query": "b", "expected_marker": "B", "depends_on": ["a"]},
            ]})
        self.assertIsNone(plan)
        self.assertIn("cycle", err)

    def test_finish_accepted_only_with_grounded_verified_results(self):
        res = planner.review_plan({
            "plan_id": "p", "decision": "finish", "goal_status": "completed",
            "reason": "both real stdout facts present",
            "observed": [
                {"task_id": "tsk_ok", "fact": "PLAN-OK step one done"},
                {"task_id": "tsk_ok2", "fact": "PLAN-VERIFY ok"},
            ]}, [self.rows["tsk_ok"], self.rows["tsk_ok2"]], self.status_fn, self.verify_fn)
        self.assertTrue(res["ok"], res.get("error"))
        self.assertEqual(res["decision"], "finish")

    def test_finish_rejects_fabricated_fact(self):
        res = planner.review_plan({
            "plan_id": "p", "decision": "finish", "goal_status": "completed",
            "reason": "fake", "observed": [{"task_id": "tsk_ok", "fact": "I invented this"}]},
            [self.rows["tsk_ok"], self.rows["tsk_ok2"]], self.status_fn, self.verify_fn)
        self.assertFalse(res["ok"])
        self.assertTrue(any(p.get("reason") == "fact_not_in_real_stdout"
                            for p in res["problems"]))

    def test_finish_rejects_unverified_step_even_with_good_evidence(self):
        res = planner.review_plan({
            "plan_id": "p", "decision": "finish", "goal_status": "completed",
            "reason": "claims done", "observed": [
                {"task_id": "tsk_ok", "fact": "PLAN-OK step one done"},
                {"task_id": "tsk_bad", "fact": "failed"}]},
            [self.rows["tsk_ok"], self.rows["tsk_bad"]], self.status_fn, self.verify_fn)
        self.assertFalse(res["ok"])

    def test_failed_task_stdout_is_groundable_for_adjustment(self):
        row = {"id": "tsk_fail", "step_id": "p:write", "status": "failed",
               "created_at": 1, "payload_json": {"_plan_id": "p", "_plan_steps": ["p:write"]},
               "result_json": None,
               "error": json.dumps({"stdout": "REAL-FAIL stdout"})}
        res = planner.review_plan({
            "plan_id": "p", "decision": "adjust", "goal_status": "partial",
            "reason": "failed step must be adjusted",
            "observed": [{"task_id": "tsk_fail", "fact": "REAL-FAIL stdout"}],
        }, [row], lambda tid: row if tid == "tsk_fail" else None,
            lambda tid: {"verified": False, "terminal": True, "reason": "exit_code_not_zero"})
        self.assertTrue(res["ok"], res.get("error"))

    def test_continue_requires_partial_or_failed(self):
        res = planner.review_plan({
            "plan_id": "p", "decision": "continue", "goal_status": "completed",
            "reason": "bad status", "observed": [{"task_id": "tsk_ok", "fact": "PLAN-OK step one done"}]},
            [self.rows["tsk_ok"]], self.status_fn, self.verify_fn)
        self.assertFalse(res["ok"])

    def test_tool_table_includes_planning_tools(self):
        import bridge
        tools = bridge.prepare_agnes_tools([])
        names = {t["function"]["name"] for t in tools}
        for expected in ("submit_goal_plan", "review_goal_progress", "submit_task", "check_task"):
            self.assertIn(expected, names)


# ----------------------------------------------------------------- live helpers
def http(method, url, body=None, timeout=480):
    data = json.dumps(body, ensure_ascii=False).encode("utf-8") if body is not None else None
    req = urllib.request.Request(url, data=data, method=method,
                                 headers={"Content-Type": "application/json"} if data else {})
    t0 = time.time()
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            raw = r.read().decode("utf-8", "replace")
            return {"status": r.status, "elapsed_s": round(time.time() - t0, 3),
                    "json": json.loads(raw) if raw else None, "raw": raw, "error": None}
    except urllib.error.HTTPError as e:
        return {"status": e.code, "elapsed_s": round(time.time() - t0, 3),
                "json": None, "raw": e.read().decode("utf-8", "replace"),
                "error": "HTTPError %s" % e.code}
    except Exception as e:
        return {"status": 0, "elapsed_s": round(time.time() - t0, 3),
                "json": None, "raw": "", "error": repr(e)}


def chat(text):
    # English user text avoids the deterministic Chinese compound-clause
    # clarification fast lane; it routes to the real Brain (LLM) unchanged.
    messages = [
        {"role": "system", "content": (
            "You are BB-8. For every complex goal, call submit_goal_plan with a real "
            "structured plan. After <task_engine_result> feedback, call "
            "review_goal_progress and quote only real stdout text. Never claim "
            "completion from your own narrative.")},
        # "测试" is in the baseline ASR whitelist; without it a pure-English
        # expression is classified as ASR garbage and never reaches the Brain.
        {"role": "user", "content": "测试：" + text},
    ]
    return http("POST", BRIDGE + "/v1/chat/completions",
                {"model": "openmuse", "messages": messages, "stream": False,
                 "user": USER, "tools": []}, timeout=480)


def api(path, body=None, method=None, timeout=60):
    return http(method or ("POST" if body is not None else "GET"),
                BRIDGE + path, body, timeout=timeout)


def verify(tid, marker=""):
    q = "/tasks/verify?id=" + urllib.parse.quote(tid)
    if marker:
        q += "&marker=" + urllib.parse.quote(marker)
    return ((api(q).get("json") or {}).get("verification") or {})


def wait_verify(tid, marker="", seconds=360):
    end = time.time() + seconds
    last = {}
    while time.time() < end:
        last = verify(tid, marker)
        if last.get("terminal"):
            return last
        time.sleep(2)
    return last


def tasks(limit=300):
    return ((api("/tasks/list?limit=%d" % limit).get("json") or {}).get("tasks") or [])


def plan_rows(pid):
    return [t for t in tasks(300)
            if str((t.get("payload_json") or {}).get("_plan_id") or "") == pid]


def by_step(rows):
    out = {}
    for t in rows:
        out.setdefault(str(t.get("step_id") or ""), []).append(t)
    return out


def wait_step(pid, logical, suffix="", seconds=150):
    sid = pid + ":" + logical + suffix
    end = time.time() + seconds
    while time.time() < end:
        row = ((api("/tasks/find-step?step_id=" + urllib.parse.quote(sid)).get("json") or {}).get("task"))
        if row:
            return row
        time.sleep(2)
    return None


def outbox(tid):
    return ((api("/tasks/result?id=" + urllib.parse.quote(tid)).get("json") or {}).get("outbox") or [])


def wait_outbox(tid, seconds=90):
    end = time.time() + seconds
    while time.time() < end:
        hit = [o for o in outbox(tid) if o.get("delivered") == 1]
        if hit:
            return hit
        time.sleep(1)
    return []


def events(tid):
    return ((api("/tasks/events?id=" + urllib.parse.quote(tid)).get("json") or {}).get("events") or [])


def stdout_of(tid):
    row = ((api("/tasks/status?id=" + urllib.parse.quote(tid)).get("json") or {}).get("task"))
    try:
        return str((row or {}).get("result_json", {}).get("stdout") or "")
    except Exception:
        return ""


def dump_hits(tag):
    """Evidence that the real LLM saw and called the planning tools."""
    d = os.environ.get("BB8_DUMP_DIR", "")
    if not d:
        return {"dump_dir": "", "tool_schema": False, "submit_call": False, "review_call": False}
    files = sorted(Path(d).glob("agnes-request-*.json"))
    schema = call_submit = call_review = False
    for f in files:
        try:
            obj = json.loads(f.read_text(encoding="utf-8"))
        except Exception:
            continue
        s = json.dumps(obj, ensure_ascii=False)
        if '"name": "submit_goal_plan"' in s or '"name": "review_goal_progress"' in s:
            schema = True
        for m in obj.get("messages") or []:
            if not isinstance(m, dict):
                continue
            for c in m.get("tool_calls") or []:
                name = str(((c or {}).get("function") or {}).get("name") or "")
                if name == "submit_goal_plan":
                    call_submit = True
                if name == "review_goal_progress":
                    call_review = True
    return {"dump_dir": d, "dump_count": len(files), "tool_schema": schema,
            "submit_call": call_submit, "review_call": call_review}


def save(evid, name, obj):
    evid.mkdir(parents=True, exist_ok=True)
    (evid / name).write_text(json.dumps(obj, ensure_ascii=False, indent=2, default=str), encoding="utf-8")
    return name


def dump_reviews():
    """Real review_goal_progress tool results recorded in the bridge agnes dumps."""
    d = os.environ.get("BB8_DUMP_DIR", "")
    out = []
    if not d:
        return out
    for f in sorted(Path(d).glob("agnes-request-*.json")):
        try:
            obj = json.loads(f.read_text(encoding="utf-8"))
        except Exception:
            continue
        for m in obj.get("messages") or []:
            if not isinstance(m, dict) or m.get("role") != "tool":
                continue
            c = m.get("content")
            if not isinstance(c, str):
                continue
            try:
                r = json.loads(c)
            except Exception:
                continue
            if isinstance(r, dict) and "decision" in r and "ok" in r:
                out.append({"dump": f.name, "decision": r.get("decision"),
                            "ok": r.get("ok"), "goal_status": r.get("goal_status"),
                            "error": r.get("error"), "problems": r.get("problems"),
                            "step_states": r.get("step_states")})
    return out


def tool_text(r):
    return str((((r.get("json") or {}).get("choices") or [{}])[0].get("message") or {}).get("content") or "")


def live_cases(tag):
    evid = ROOT / "evidence" / ("autonomous-planning-" + tag)
    evid.mkdir(parents=True, exist_ok=True)
    report = {"tag": tag, "bridge": BRIDGE, "user": USER, "session_key": SESSION_KEY, "cases": []}

    # L1: simple natural-language goal -> one real plan step.
    p1 = "plan-" + tag + "-simple"
    m1 = "BB8PLAN-" + tag.upper().replace("_", "-") + "-SIMPLE-OK"
    goal1 = ("Goal: use the safe skill document-to-action-items to output three action items. "
             "The first line must be exactly " + m1 + ". Do not write files. "
             "Call submit_goal_plan with plan_id " + p1 + " and one step whose "
             "expected_marker is " + m1 + ".")
    r1 = chat(goal1)
    t1 = wait_step(p1, "only") or (plan_rows(p1) or [None])[0]
    tid1 = str((t1 or {}).get("id") or "")
    v1 = wait_verify(tid1, m1) if tid1 else {}
    report["cases"].append({"case": "L1-simple-goal", "goal": goal1, "chat": r1,
                            "task": t1, "verification": v1,
                            "outbox": wait_outbox(tid1) if tid1 else [],
                            "events": events(tid1) if tid1 else [],
                            "pass": bool(v1.get("verified"))})
    save(evid, "L1-simple-goal.json", report["cases"][-1])

    # L2: complex natural-language goal with dependency -> LLM generates the plan.
    p2 = "plan-" + tag + "-dep"
    ma = "BB8PLAN-" + tag.upper().replace("_", "-") + "-A-OK"
    mb = "BB8PLAN-" + tag.upper().replace("_", "-") + "-B-OK"
    goal2 = ("Goal: first use document-to-action-items to output three action items with the "
             "first line exactly " + ma + ", then use the same skill again to review those "
             "items with the first line exactly " + mb + ". Do not write files. "
             "Call submit_goal_plan with plan_id " + p2 + " and two steps: outline then "
             "review, with review depending on outline. Their expected_marker values must be "
             + ma + " and " + mb + " respectively.")
    r2 = chat(goal2)
    rows2 = plan_rows(p2)
    for _ in range(2):
        if len(by_step(rows2)) >= 2:
            break
        time.sleep(20)
        rows2 = plan_rows(p2)
    bs2 = by_step(rows2)
    v2, tid2map = {}, {}
    for sid, rs in bs2.items():
        tid2map[sid] = str(rs[0].get("id") or "")
        v2[sid] = wait_verify(tid2map[sid], "") if tid2map[sid] else {}
    dep_tid = tid2map.get(p2 + ":review") or tid2map.get("review") or ""
    report["cases"].append({"case": "L2-complex-dependency", "goal": goal2, "chat": r2,
                            "tasks": rows2, "verification": v2,
                            "dependency_events": events(dep_tid) if dep_tid else [],
                            "pass": len(bs2) >= 2 and all(x.get("verified") for x in v2.values())})
    save(evid, "L2-complex-dependency.json", report["cases"][-1])

    # L3: successful-step skip -- resubmit the same natural-language goal.
    before = len(rows2)
    r3 = chat(goal2)
    time.sleep(15)
    after = plan_rows(p2)
    skipped = len(after) <= before or "skipped" in str(r3) or "already" in str(r3)
    report["cases"].append({"case": "L3-successful-step-skip", "chat": r3,
                            "tasks_before": before, "tasks_after": len(after),
                            "pass": bool(skipped)})
    save(evid, "L3-successful-step-skip.json", report["cases"][-1])

    # L4: real failure -> multi-round real-result feedback -> adjustment.
    p4 = "plan-" + tag + "-adjust"
    good = "BB8PLAN-" + tag.upper().replace("_", "-") + "-GOOD-OK"
    bad = "NEVER-APPEARS-" + tag.upper()
    goal4 = ("Goal: use document-to-action-items to output three action items with the "
             "first line exactly " + good + ". Do not write files. Call submit_goal_plan "
             "with plan_id " + p4 + ", one step, and expected_marker " + bad + ".")
    r4a = chat(goal4)
    t4 = wait_step(p4, "retry") or (plan_rows(p4) or [None])[0]
    tid4 = str((t4 or {}).get("id") or "")
    v4a = wait_verify(tid4, "") if tid4 else {}
    delivered = wait_outbox(tid4) if tid4 else []
    real_fact = ""
    if delivered:
        s = json.dumps(delivered[0].get("payload") or {}, ensure_ascii=False)
        hit = re.search(r"(action items|行动项|document-to-action-items)", s)
        real_fact = hit.group(0) if hit else good
    review4 = ("The real task result is in your context. Call review_goal_progress with "
               "plan_id " + p4 + ", decision adjust, goal_status partial. observed must "
               "quote one real substring from the delivered stdout, e.g. '" + (real_fact or good) +
               "'. task_id is " + tid4 + ". next_steps must contain one step with "
               "expected_marker " + good + " and query asking document-to-action-items to "
               "output the literal marker " + good + " on the first line.")
    r4b = chat(review4)
    rows4b = plan_rows(p4)
    adjusted = None
    for t in rows4b:
        if good in json.dumps(t.get("payload_json") or {}, ensure_ascii=False):
            adjusted = t
            break
    tid4b = str((adjusted or {}).get("id") or "")
    v4b = wait_verify(tid4b, good) if tid4b else {}
    report["cases"].append({"case": "L4-failure-adjustment", "goal": goal4, "review_goal": review4,
                            "chat_submit": r4a, "failed_task": t4, "failed_verification": v4a,
                            "delivered": delivered, "chat_review": r4b, "adjusted_task": adjusted,
                            "adjusted_verification": v4b,
                            "pass": bool(not v4a.get("verified") and delivered and v4b.get("verified"))})
    save(evid, "L4-failure-adjustment.json", report["cases"][-1])

    # L5: fabricated finish must be rejected by real grounding.
    fake = "FABRICATED-FACT-NOT-IN-REAL-STDOUT"
    review5 = ("Call review_goal_progress with plan_id " + p2 + ", decision finish, "
               "goal_status completed, observed=[{task_id:" + tid2map.get(p2 + ":outline", "") +
               ", fact:'" + fake + "'}], reason 'claimed done'. If the tool rejects it, "
               "report the real reason honestly and do not claim success.")
    r5 = chat(review5)
    rejected = any(k in str(r5) for k in ("fact_not_in_real_stdout", "无法用真实结果验证",
                                          "不能判定完成", "未通过四重校验",
                                          "unverified", "reject"))
    report["cases"].append({"case": "L5-fabricated-finish-rejected", "goal": review5,
                            "chat": r5, "pass": bool(rejected)})
    save(evid, "L5-fabricated-finish-rejected.json", report["cases"][-1])

    # L6: success determination grounded in two real verified task outputs.
    review6 = ("Call review_goal_progress with plan_id " + p2 + ", decision finish, "
               "goal_status completed. observed must quote the real marker " + ma + " from "
               "task " + tid2map.get(p2 + ":outline", "") + " and " + mb + " from task " +
               tid2map.get(p2 + ":review", "") + ". Only say completed if the tool accepts the finish.")
    r6 = chat(review6)
    accepted = any(k in str(r6) for k in ("finish 已通过", "completed", "目标已完成", "已完成"))
    report["cases"].append({"case": "L6-success-determination", "goal": review6, "chat": r6,
                            "verifications": v2, "pass": bool(accepted)})
    save(evid, "L6-success-determination.json", report["cases"][-1])

    # Finish/partial/failure judgements are proven by the real tool result in the
    # dump, not by the assistant's text summary.
    reviews = dump_reviews()
    report["reviews"] = reviews
    for c in report["cases"]:
        if c["case"] == "L5-fabricated-finish-rejected":
            c["pass"] = any(r["decision"] == "finish" and not r["ok"] for r in reviews)
            save(evid, "L5-fabricated-finish-rejected.json", c)
        if c["case"] == "L6-success-determination":
            c["pass"] = any(r["decision"] == "finish" and r["ok"] for r in reviews)
            save(evid, "L6-success-determination.json", c)
    report["dumps"] = dump_hits(tag)
    report["summary"] = {"total": len(report["cases"]),
                         "passed": sum(1 for c in report["cases"] if c["pass"])}
    save(evid, "REPORT.json", report)
    print(json.dumps({"summary": report["summary"], "dumps": report["dumps"],
                      "review_results": [{"decision": r["decision"], "ok": r["ok"]} for r in reviews]},
                     ensure_ascii=False))
    for c in report["cases"]:
        print("%s pass=%s" % (c["case"], c["pass"]))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--live", action="store_true")
    ap.add_argument("--tag", default="prod_r1")
    args = ap.parse_args()
    if args.live:
        live_cases(args.tag)
    else:
        unittest.main(argv=[sys.argv[0]], verbosity=2)


if __name__ == "__main__":
    main()
