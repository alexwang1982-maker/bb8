# -*- coding: utf-8 -*-
"""BB-8 autonomous planning layer.

The LLM owns understanding, planning and judgement.  This module only:
  * validates the structured plan/decision emitted by the LLM;
  * maps a plan onto the *existing* Task Engine step API (via bridge helpers);
  * grounds the LLM's final judgement in real outbox/task evidence.

It deliberately contains no queue, no retry loop, no task state table and no
agent framework.  Those responsibilities stay in task_engine.py / bridge.py.
"""

import hashlib
import json
import re

PLAN_TOOL_NAME = "submit_goal_plan"
DECISION_TOOL_NAME = "review_goal_progress"

MAX_STEPS = 8
MAX_DEPENDENCY_DEPTH = 8

_STEP_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.:-]{0,79}$")

_PLAN_STEP_SCHEMA = {
    "type": "object",
    "properties": {
        "step_id": {"type": "string", "description": "Stable short id, e.g. outline, todo, verify"},
        "query": {"type": "string", "description": "What the Hermes skill must really do for this step"},
        "skill": {"type": "string", "description": "Safe non-physical skill name"},
        "expected_marker": {"type": "string", "description": "Literal string that must appear in real stdout"},
        "depends_on": {
            "type": "array",
            "items": {"type": "string"},
            "description": "step_id(s) that must be verified before this step is submitted",
        },
        "purpose": {"type": "string", "description": "Why this step exists in the plan"},
    },
    "required": ["step_id", "query", "expected_marker"],
}

PLAN_TOOL = {
    "type": "function",
    "function": {
        "name": PLAN_TOOL_NAME,
        "description": (
            "当用户给出复杂目标（需要两个或以上真实步骤、有依赖或完成条件）时调用。"
            "由你根据目标和约束自主生成结构化多步骤计划；系统只做权限校验，"
            "然后交给现有 Task Engine 按依赖顺序调度，由 Hermes 真实执行。"
            "不要伪造执行结果；提交后等待真实结果回灌再判断。"
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "goal": {"type": "string", "description": "用户原始目标，不擅自缩小范围"},
                "acceptance_criteria": {"type": "string", "description": "你认为目标真正完成必须满足的条件"},
                "plan_id": {"type": "string", "description": "Stable id for this goal, e.g. goal-20261128-01"},
                "steps": {"type": "array", "items": _PLAN_STEP_SCHEMA, "minItems": 1, "maxItems": MAX_STEPS},
            },
            "required": ["goal", "acceptance_criteria", "steps"],
        },
    },
}

DECISION_TOOL = {
    "type": "function",
    "function": {
        "name": DECISION_TOOL_NAME,
        "description": (
            "每次收到 <task_engine_result> 真实结果后调用。依据原始目标和证据决定 "
            "finish / continue / adjust。finish 必须引用真实任务 ID 与真实结果原文；"
            "只要还有失败、未验证或未完成的步骤，就不能 finish。"
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "plan_id": {"type": "string", "description": "原计划的 plan_id"},
                "decision": {
                    "type": "string", "enum": ["finish", "continue", "adjust"],
                    "description": "finish=目标已真正完成；continue=继续执行剩余已计划步骤；"
                                   "adjust=根据真实结果修改剩余计划",
                },
                "observed": {
                    "type": "array",
                    "description": "必须来自真实回灌结果的证据，至少一条",
                    "items": {
                        "type": "object",
                        "properties": {
                            "task_id": {"type": "string"},
                            "fact": {"type": "string", "description": "真实 stdout 中的原文片段，不能编造"},
                            "meaning": {"type": "string", "description": "该事实对目标意味着什么"},
                        },
                        "required": ["task_id", "fact"],
                    },
                },
                "goal_status": {
                    "type": "string", "enum": ["completed", "partial", "failed"],
                    "description": "依据真实结果判断的最终状态；finish 时只能是 completed",
                },
                "reason": {"type": "string", "description": "基于证据的判断说明"},
                "next_steps": {
                    "type": "array", "items": _PLAN_STEP_SCHEMA,
                    "description": "continue/adjust 时新增或修正的剩余步骤",
                },
            },
            "required": ["plan_id", "decision", "observed", "goal_status", "reason"],
        },
    },
}

PLAN_TOOLS = (PLAN_TOOL, DECISION_TOOL)

_PLAN_FIELDS = ("_plan_id", "_plan_goal", "_plan_acceptance", "_plan_steps")


def _clean(value, limit=2000):
    return str(value or "").strip()[:limit]


def normalize_plan(raw, plan_id=None, max_steps=MAX_STEPS):
    """Return (plan, error).  No execution, no state mutation."""
    if not isinstance(raw, dict):
        return None, "plan must be a JSON object"
    goal = _clean(raw.get("goal"), 4000)
    criteria = _clean(raw.get("acceptance_criteria"), 2000)
    if not goal:
        return None, "goal is empty"
    if not criteria:
        return None, "acceptance_criteria is empty; cannot judge completion later"
    pid = _clean(plan_id or raw.get("plan_id"), 80)
    if not pid:
        pid = "plan-" + hashlib.sha256(goal.encode("utf-8")).hexdigest()[:12]
    if not _STEP_ID_RE.match(pid):
        return None, "plan_id contains unsupported characters"
    steps, err = normalize_steps(raw.get("steps"), max_steps=max_steps, with_goal=True)
    if err:
        return None, err
    ordered = order_steps(steps)
    if ordered is None:
        return None, "dependency cycle detected"
    return {
        "plan_id": pid,
        "goal": goal,
        "acceptance_criteria": criteria,
        "steps": ordered,
    }, None


def normalize_steps(raw, max_steps=MAX_STEPS, with_goal=False):
    """Validate a list of plan/decision steps.  Returns (steps, error)."""
    if not isinstance(raw, list) or not (1 <= len(raw) <= max_steps):
        return None, "steps must be a list of 1..%d items" % max_steps
    steps = []
    seen = set()
    for item in raw:
        if not isinstance(item, dict):
            return None, "each step must be an object"
        sid = _clean(item.get("step_id"), 80)
        if not _STEP_ID_RE.match(sid):
            return None, "invalid step_id %r" % sid[:80]
        if sid in seen:
            return None, "duplicate step_id %r" % sid
        seen.add(sid)
        query = _clean(item.get("query"), 4000)
        marker = _clean(item.get("expected_marker"), 200)
        if not query:
            return None, "step %s has empty query" % sid
        if not marker:
            return None, "step %s has empty expected_marker" % sid
        deps_raw = item.get("depends_on") or []
        if isinstance(deps_raw, str):
            deps_raw = [deps_raw] if deps_raw.strip() else []
        if not isinstance(deps_raw, list) or len(deps_raw) > MAX_DEPENDENCY_DEPTH:
            return None, "step %s depends_on must be a short list" % sid
        deps = []
        for dep in deps_raw:
            dep = _clean(dep, 80)
            if dep and dep not in deps:
                deps.append(dep)
        steps.append({
            "step_id": sid,
            "query": query,
            "skill": _clean(item.get("skill") or "document-to-action-items", 120),
            "expected_marker": marker,
            "depends_on": deps,
            "purpose": _clean(item.get("purpose"), 500),
        })
    if with_goal:
        known = set(seen)
        for step in steps:
            for dep in step["depends_on"]:
                if dep not in known:
                    return None, "step %s depends on unknown step_id %r" % (step["step_id"], dep)
    return steps, None


def order_steps(steps):
    """Topological order by step_id dependencies; None on cycle."""
    remaining = {s["step_id"]: s for s in steps}
    done = set()
    ordered = []
    while remaining:
        ready = [sid for sid, s in remaining.items()
                 if all(dep in done for dep in s["depends_on"])]
        if not ready:
            return None
        for sid in sorted(ready):
            ordered.append(remaining.pop(sid))
            done.add(sid)
    return ordered


def scoped_step_id(plan_id, step_id, revision=0):
    suffix = "" if not revision else ":r%d" % revision
    return "%s:%s%s" % (plan_id, step_id, suffix)


def normalize_decision(raw):
    """Return (decision, error).  Evidence is validated later against real tasks."""
    if not isinstance(raw, dict):
        return None, "decision must be a JSON object"
    pid = _clean(raw.get("plan_id"), 80)
    decision = _clean(raw.get("decision"), 20).lower()
    status = _clean(raw.get("goal_status"), 20).lower()
    reason = _clean(raw.get("reason"), 2000)
    if not pid:
        return None, "plan_id is empty"
    if decision not in ("finish", "continue", "adjust"):
        return None, "decision must be finish/continue/adjust"
    if status not in ("completed", "partial", "failed"):
        return None, "goal_status must be completed/partial/failed"
    if not reason:
        return None, "reason is empty"
    observed_raw = raw.get("observed")
    if not isinstance(observed_raw, list) or not observed_raw:
        return None, "observed must contain at least one real result evidence"
    observed = []
    for item in observed_raw:
        if not isinstance(item, dict):
            return None, "each observed item must be an object"
        tid = _clean(item.get("task_id"), 80)
        fact = _clean(item.get("fact"), 1000)
        if not tid or not fact:
            return None, "observed item needs task_id and fact"
        observed.append({"task_id": tid, "fact": fact,
                         "meaning": _clean(item.get("meaning"), 500)})
    next_steps_raw = raw.get("next_steps") or []
    if not isinstance(next_steps_raw, list) or len(next_steps_raw) > MAX_STEPS:
        return None, "next_steps must be a short list"
    return {
        "plan_id": pid,
        "decision": decision,
        "goal_status": status,
        "reason": reason,
        "observed": observed,
        "next_steps_raw": next_steps_raw,
    }, None


def payload_obj(row):
    """Parse the authoritative task payload without trusting model text."""
    if not isinstance(row, dict):
        return {}
    p = row.get("payload_json")
    if isinstance(p, str):
        try:
            p = json.loads(p)
        except Exception:
            return {}
    return p if isinstance(p, dict) else {}


def task_stdout(status_row):
    """Extract real captured stdout from a task row without trusting the model.

    Succeeded tasks store stdout in result_json; failed/errored tasks keep the
    same real captured output inside the error object.  Both are external facts
    and both must be groundable, otherwise a failed step could never be honestly
    reported as partial/failed and adjusted.
    """
    if not isinstance(status_row, dict):
        return ""
    result = status_row.get("result_json")
    if isinstance(result, str):
        try:
            result = json.loads(result)
        except Exception:
            result = {}
    if isinstance(result, dict):
        text = str(result.get("stdout") or result.get("output") or "")
        if text:
            return text
    err = status_row.get("error")
    if isinstance(err, str):
        try:
            err = json.loads(err)
        except Exception:
            err = {}
    if isinstance(err, dict):
        return str(err.get("stdout") or err.get("output") or "")
    return ""


def ground_evidence(observed, status_fn, verify_fn, stdout_limit=20000):
    """Check every cited fact against the real task row and verification.

    Returns (grounded_items, problems).
    """
    grounded = []
    problems = []
    for item in observed:
        tid = item["task_id"]
        fact = item["fact"]
        row = status_fn(tid)
        if not row:
            problems.append({"task_id": tid, "reason": "task_not_found"})
            continue
        verification = verify_fn(tid)
        stdout = task_stdout(row)[:stdout_limit]
        if fact not in stdout:
            problems.append({"task_id": tid, "reason": "fact_not_in_real_stdout",
                             "fact": fact[:200]})
            continue
        payload = payload_obj(row)
        grounded.append({
            "task_id": tid,
            "fact": fact,
            "meaning": item.get("meaning", ""),
            "status": row.get("status"),
            "plan_id": str(payload.get("_plan_id") or ""),
            "step_id": str(payload.get("_plan_step_id") or row.get("step_id") or ""),
            "verified": bool(verification.get("verified")),
            "terminal": bool(verification.get("terminal")),
            "reason": verification.get("reason"),
        })
    return grounded, problems


def check_finish(grounded, problems, goal_status):
    """Reject 'done' claims that are not backed by verified real results."""
    if problems:
        return False, "存在无法用真实结果验证的证据：" + json.dumps(problems, ensure_ascii=False)[:1200]
    if not grounded:
        return False, "没有真实执行结果证据，不能判定完成"
    if goal_status != "completed":
        return False, "goal_status=%s 不能 finish；只能如实报告部分完成或失败" % goal_status
    bad = [g for g in grounded if not (g["terminal"] and g["verified"])]
    if bad:
        return False, ("以下任务未通过四重校验，不能算完成：" +
                       json.dumps(bad, ensure_ascii=False)[:1200])
    return True, ""


def plan_context(tasks):
    """Derive plan goal/criteria/steps from real task payloads (not model memory)."""
    goal = criteria = ""
    steps = []
    plan_ids = set()
    for row in tasks or []:
        p = payload_obj(row)
        pid = str(p.get("_plan_id") or "")
        if pid:
            plan_ids.add(pid)
        if not goal:
            goal = str(p.get("_plan_goal") or "")
            criteria = str(p.get("_plan_acceptance") or "")
        raw_steps = p.get("_plan_steps") or []
        if isinstance(raw_steps, str):
            try:
                raw_steps = json.loads(raw_steps)
            except Exception:
                raw_steps = []
        for sid in raw_steps if isinstance(raw_steps, list) else []:
            sid = str(sid or "").strip()
            if sid and sid not in steps:
                steps.append(sid)
    return {
        "plan_ids": sorted(plan_ids),
        "goal": goal,
        "acceptance_criteria": criteria,
        "steps": steps,
    }


def review_plan(raw, all_tasks, status_fn, verify_fn):
    """Ground an LLM decision in real Task Engine rows.

    `all_tasks` is the task rows belonging to this plan, read from the existing
    Task Engine.  It is used to prove that every planned step really succeeded
    before a `finish` is accepted.
    """
    decision, err = normalize_decision(raw)
    if err:
        return {"ok": False, "rejected": True, "error": err}
    pid = decision["plan_id"]
    grounded, problems = ground_evidence(decision["observed"], status_fn, verify_fn)
    mismatched = [g["task_id"] for g in grounded if g["plan_id"] and g["plan_id"] != pid]
    if mismatched:
        problems.append({"task_ids": mismatched, "reason": "plan_id_mismatch"})
        grounded = [g for g in grounded if g["plan_id"] == pid]
    ctx = plan_context(all_tasks)
    if pid not in ctx["plan_ids"]:
        problems.append({"reason": "unknown_plan_id", "plan_id": pid,
                         "known_plan_ids": ctx["plan_ids"]})

    step_states = []
    for sid in ctx["steps"]:
        candidates = [row for row in (all_tasks or [])
                      if str(row.get("step_id") or "") == sid]
        hit = None
        hit_v = None
        for row in candidates:
            v = verify_fn(str(row.get("id") or ""))
            if v.get("verified"):
                hit, hit_v = row, v
                break
            if hit is None or float(row.get("created_at") or 0) > float(hit.get("created_at") or 0):
                hit, hit_v = row, v
        v = hit_v or {"verified": False, "reason": "step_not_submitted"}
        step_states.append({"step_id": sid, "task_id": str((hit or {}).get("id") or ""),
                            "status": str((hit or {}).get("status") or ""),
                            "verified": bool(v.get("verified")), "reason": v.get("reason")})

    accepted = False
    verdict_error = ""
    if decision["decision"] == "finish":
        accepted, verdict_error = check_finish(grounded, problems, decision["goal_status"])
        missing = [s for s in step_states if not s["verified"]]
        if accepted and missing:
            accepted = False
            verdict_error = ("计划仍有未真实成功的步骤：" +
                             json.dumps(missing, ensure_ascii=False)[:1200])
        if accepted and not step_states:
            accepted = False
            verdict_error = "无法从真实任务回读计划步骤，不能判定完成"
    else:
        if problems:
            accepted = False
            verdict_error = "证据无法用真实结果验证：" + json.dumps(problems, ensure_ascii=False)[:1200]
        elif decision["goal_status"] == "completed":
            accepted = False
            verdict_error = "goal_status=completed 只能 finish；continue/adjust 必须如实标为 partial/failed"
        else:
            accepted = True

    return {
        "ok": accepted,
        "decision": decision["decision"],
        "goal_status": decision["goal_status"],
        "reason": decision["reason"],
        "plan_id": pid,
        "goal": ctx["goal"],
        "acceptance_criteria": ctx["acceptance_criteria"],
        "grounded": grounded,
        "problems": problems,
        "step_states": step_states,
        "next_steps_raw": decision["next_steps_raw"],
        "error": verdict_error,
        "note": ("finish 已通过真实结果校验" if accepted and decision["decision"] == "finish"
                 else "请依据真实结果继续调整；已成功步骤不会重复执行"),
    }


def result_json(obj):
    return json.dumps(obj, ensure_ascii=False)[:6000]
