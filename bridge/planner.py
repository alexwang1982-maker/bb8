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
_TASK_ID_RE = re.compile(r"^tsk_[0-9a-fA-F]{16}$")
# Literal requirements stated by the *user*, e.g. "first line must be exactly
# BB8PLAN-X-OK" or "第一行必须是 BB8PLAN-X-OK".  These are extracted by the
# bridge from the original user text and checked against real stdout, so a
# model cannot silently drop a user condition from its own acceptance criteria.
_REQUIREMENT_RE = re.compile(
    r"(?:first\s+line\s+(?:must\s+be\s+)?exactly|must\s+be\s+exactly|"
    r"(?:must|had\s+to|has\s+to|need(?:s)?\s+to|required\s+to)\s+"
    r"contain(?:\s+the\s+exact\s+word)?|exactly|"
    r"第一行必须(?:是)?|必须包含|字面值)\s+([A-Z][A-Z0-9][A-Z0-9_-]{4,})",
    re.IGNORECASE)

# A process constraint ("do not write files", "files were not written",
# "不要写文件") is a limit on how the work is done, not a literal line that can
# appear in stdout.  It must never be turned into an impossible stdout fact.
# It must instead be proven by an INDEPENDENT filesystem audit recorded outside
# the LLM tool surface (see fs_audit.py).  Hermes stdout, model narrative and
# markers are not proof that a write did not happen.
_NEGATIVE_CONSTRAINT_RE = re.compile(
    r"(?:^|\W)(?:no|not|never|without|don'?t|do\s+not|must\s+not)\s+\w+\s+\w+|"
    r"不要|不许|不能|不写|不创建|不得|无需",
    re.IGNORECASE)
_NO_FILE_WRITE_RE = re.compile(
    r"(?:no|not|never|without|don'?t|do\s+not|must\s+not|should\s+not|did\s+not)\s+"
    r"(?:\w+\s+){0,3}(?:writ(?:e|ing|ten)|creat(?:e|ing|ed)|modif(?:y|ying|ied)|sav(?:e|ing|ed))\b|"
    r"(?:files?|anything|documents?)\s+(?:were|was|are|is|should\s+be|must\s+be)\s+not\s+"
    r"(?:written|created|modified|saved)\b|"
    r"不要(?:写|创建|修改|保存)|不许(?:写|创建|修改|保存)|"
    r"不能(?:写|创建|修改|保存)|不得(?:写|创建|修改|保存)|"
    r"无需(?:写|创建|修改|保存)|不写(?:文件|任何)",
    re.IGNORECASE)


def negative_constraints(text):
    """Canonical negative process constraints stated in natural user text."""
    out = []
    value = str(text or "")
    if _NO_FILE_WRITE_RE.search(value):
        out.append("no_file_writes")
    return out


def is_process_constraint(text):
    """True for 'do not write files'-style limits that are not stdout literals."""
    value = str(text or "").strip()
    if not value:
        return False
    if negative_constraints(value):
        return True
    if _NEGATIVE_CONSTRAINT_RE.search(value):
        return True
    return value.lower() in ("no file written", "do not write files", "no files written")


def valid_step_id(value):
    return bool(_STEP_ID_RE.match(str(value or "").strip()))


def valid_task_id(value):
    return bool(_TASK_ID_RE.match(str(value or "").strip()))


def extract_user_requirements(text):
    """Deterministically read explicit literal conditions from the user's goal."""
    out = []
    for m in _REQUIREMENT_RE.finditer(str(text or "")):
        token = m.group(1).strip()
        if token not in out:
            out.append(token)
    return out

_ACCEPTANCE_CHECK_SCHEMA = {
    "type": "object",
    "properties": {
        "check_id": {"type": "string", "description": "Short id for this acceptance condition"},
        "required_fact": {"type": "string",
                          "description": "Literal text that must really appear in a verified task result"},
        "description": {"type": "string", "description": "Which user condition this proves"},
    },
    "required": ["required_fact"],
}

_PLAN_STEP_SCHEMA = {
    "type": "object",
    "properties": {
        "step_id": {"type": "string", "description": "Stable short id, e.g. outline, todo, verify"},
        "query": {"type": "string", "description": "What the Hermes skill must really do for this step"},
        "skill": {"type": "string",
                  "description": "用户点名技能时必须原样传入，由工具判定是否允许；不要自行改名或替换"},
        "expected_marker": {"type": "string", "description": "Literal string that must appear in real stdout"},
        "depends_on": {
            "type": "array",
            "items": {"type": "string"},
            "description": (
                "step_id(s) that must be verified before this step is submitted. "
                "**多步计划必须填**：如果本步要用到前面某步的产出（例如先取数据再汇总、"
                "先写再查、先算再写），必须把前面那步的 step_id 填进来。"
                "只有真正互不依赖的步骤才可以留空数组。"
                "例：[{step_id:outline},{step_id:summary,depends_on:[outline]}]"
            ),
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
                "acceptance_checks": {
                    "type": "array", "items": _ACCEPTANCE_CHECK_SCHEMA,
                    "minItems": 1, "maxItems": MAX_STEPS,
                    "description": "Literal conditions from the user's own request that must be proven by real results",
                },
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
            "收到 <task_engine_result> 真实结果后，或用户询问整个目标是否完成时，必须用本工具判定，"
            "不能用单步查询工具或直接回答代替。依据原始目标和证据决定 finish / continue / adjust。"
            "finish 必须引用真实任务 ID 与真实结果原文；"
            "只要还有失败、未验证或未完成的步骤，就不能 finish。"
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "plan_id": {"type": "string",
                            "description": "可省略；省略时只按当前会话唯一执行实例定位计划。"
                                           "必须与当前会话的计划一致，不能引用其它会话或轮次的计划"},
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
                            "fact": {"type": "string",
                                     "description": "真实 stdout 中逐字复制的一行原文片段；不要跨行拼接、不要用省略号、不要改写、不要加引号，否则会被真实结果拒绝"},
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
            "required": ["decision", "observed", "goal_status", "reason"],
        },
    },
}

PLAN_TOOLS = (PLAN_TOOL, DECISION_TOOL)

_PLAN_FIELDS = ("_plan_id", "_plan_goal", "_plan_acceptance", "_plan_steps")


def _clean(value, limit=2000):
    return str(value or "").strip()[:limit]


def normalize_plan(raw, plan_id=None, max_steps=MAX_STEPS, user_requirements=None):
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
    if not valid_step_id(pid):
        return None, "plan_id contains unsupported characters"
    checks_raw = raw.get("acceptance_checks") or []
    if not isinstance(checks_raw, list) or len(checks_raw) > MAX_STEPS:
        return None, "acceptance_checks must be a short list"
    checks = []
    for item in checks_raw:
        if not isinstance(item, dict):
            return None, "each acceptance_check must be an object"
        fact = _clean(item.get("required_fact"), 200)
        if not fact:
            return None, "acceptance_check has empty required_fact"
        checks.append({"check_id": _clean(item.get("check_id"), 80),
                       "required_fact": fact,
                       "description": _clean(item.get("description"), 500)})
    requirements = []
    for fact in list(user_requirements or []) + [c["required_fact"] for c in checks]:
        fact = _clean(fact, 200)
        if fact and fact not in requirements:
            requirements.append(fact)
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
        "acceptance_checks": checks,
        "user_requirements": requirements,
        "steps": ordered,
    }, None


def normalize_steps(raw, max_steps=MAX_STEPS, with_goal=False, known_ids=None):
    """Validate plan/decision steps.  Invalid dependencies are never filtered."""
    if not isinstance(raw, list) or not (1 <= len(raw) <= max_steps):
        return None, "steps must be a list of 1..%d items" % max_steps
    steps = []
    seen = set()
    for item in raw:
        if not isinstance(item, dict):
            return None, "each step must be an object"
        sid = _clean(item.get("step_id"), 80)
        if not valid_step_id(sid):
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
            deps_raw = [deps_raw]
        if not isinstance(deps_raw, list) or len(deps_raw) > MAX_DEPENDENCY_DEPTH:
            return None, "step %s depends_on must be a short list" % sid
        deps = []
        for dep in deps_raw:
            if not isinstance(dep, str):
                return None, "step %s has a non-string dependency %r" % (sid, str(dep)[:80])
            dep = dep.strip()
            if not dep:
                return None, "step %s has an empty dependency" % sid
            if not (valid_step_id(dep) or valid_task_id(dep)):
                return None, "step %s has an invalid dependency %r" % (sid, dep[:80])
            if dep not in deps:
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
    elif known_ids is not None:
        known = set(known_ids)
        for step in steps:
            for dep in step["depends_on"]:
                if dep not in known:
                    return None, "step %s depends on unknown step_id %r" % (step["step_id"], dep)
    return steps, None


def infer_sequential_dependencies(steps):
    """模型没填 depends_on 时，按步骤顺序串成链（安全兜底）。

    为什么需要：实测 AGNES 提交多步计划时经常不填 depends_on，
    结果两步被并行提交，"先做A再做B"就变成了"同时做A和B"，
    第二步拿不到第一步的产出 —— 这正是 GitHub 报告里
    "多步编排不等齐" 的真正原因（不是代码缺编排，编排代码一直都在）。

    规则（保守，宁可串行不要并行）：
    - 只有 >=2 步、且所有步骤的 depends_on 都是空时才补。
    - 只要模型填了任何一条依赖，就完全尊重模型的选择，不动它。
    - 串成链后每一步都必须等前一步 verified 才会提交，顺序一定正确。

    返回 (steps, changed)：changed=True 表示本次补了链。
    """
    if len(steps) < 2:
        return steps, False
    # 模型自己填过依赖 -> 不动
    if any(s.get("depends_on") for s in steps):
        return steps, False
    out = []
    prev = None
    for s in steps:
        item = dict(s)
        if prev is not None:
            item["depends_on"] = [prev]
        out.append(item)
        prev = item["step_id"]
    return out, True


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


def missing_material_requirements(context):
    """Return original-goal literals that depend on real input material.

    R19: a no-write task may legitimately have no file-write requirement, but a
    goal that asks to read/summarise/rewrite a named document still has a hard
    precondition: that document must exist and be readable before execution.
    Generic answers are not allowed to stand in for it.  The bridge captures
    the original user text, so later follow-ups cannot create new material.
    """
    text = str((context or {}).get("user_goal") or (context or {}).get("goal") or "")
    out = []
    seen = set()
    for regex in (
        re.compile(r"(?im)^\s*(?:please\s+)?(?:read|open|summari[sz]e|rewrite|proofread|extract|analyse|analyze|check|review|inspect)\b[^\n]{0,180}"),
        re.compile(r"(?i)\b(?:read|open|summari[sz]e|rewrite|proofread|extract|analyse|analyze|check|review|inspect)\s+(?:the\s+)?(?:attached\s+|provided\s+|uploaded\s+|following\s+)?(?:file|document|doc|pdf|docx|txt|text|spreadsheet|workbook|sheet|image)\b[^\n]{0,180}"),
        re.compile(r"(?i)\b(?:file|document|doc|pdf|docx|txt|text|spreadsheet|workbook|sheet|image)\s+(?:named|called|at)\s+([^\s,;，。]+)"),
    ):
        for match in regex.finditer(text):
            phrase = " ".join(str(match.group(0) or "").split())
            if phrase and phrase.lower() not in seen:
                seen.add(phrase.lower())
                out.append(phrase)
    return out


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
    goal = criteria = user_goal = ""
    steps = []
    checks = []
    requirements = []
    plan_ids = set()
    for row in tasks or []:
        p = payload_obj(row)
        pid = str(p.get("_plan_id") or "")
        if pid:
            plan_ids.add(pid)
        if not goal:
            goal = str(p.get("_plan_goal") or "")
            criteria = str(p.get("_plan_acceptance") or "")
            user_goal = str(p.get("_plan_user_goal") or "")
        for key, sink in (("_plan_checks", checks), ("_plan_user_requirements", requirements)):
            raw = p.get(key) or []
            if isinstance(raw, str):
                try:
                    raw = json.loads(raw)
                except Exception:
                    raw = []
            for item in raw if isinstance(raw, list) else []:
                value = item if isinstance(item, str) else (
                    str((item or {}).get("required_fact") or "") if isinstance(item, dict) else "")
                value = str(value or "").strip()
                if value and value not in sink:
                    sink.append(value)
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
        "user_goal": user_goal,
        "acceptance_criteria": criteria,
        "acceptance_checks": checks,
        "user_requirements": requirements,
        "steps": steps,
    }


def review_plan(raw, all_tasks, status_fn, verify_fn,
                extra_requirements=None, latest_user_text="", audit=None,
                material_state=None, isolation_state=None):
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

    # A negative constraint such as "do not write files" is not a stdout fact.
    # It is only satisfied by a real before/after filesystem audit recorded
    # outside the LLM tool surface.  Without that audit, finish is refused.
    negative = negative_constraints(ctx["user_goal"] + "\n" + str(latest_user_text or ""))
    audit_state = {"required": bool(negative), "ok": True,
                   "constraints": negative, "reason": "not_required"}
    if negative:
        if decision["decision"] == "finish":
            # audit_failed / audit_incomplete / a changed filesystem can never
            # satisfy a negative constraint.  Only a complete, instance-bound
            # audit with reason="clean" is accepted.
            accepted_audit = (isinstance(audit, dict) and audit.get("ok") is True
                              and audit.get("status") in (None, "clean")
                              and str(audit.get("reason") or "") == "clean"
                              and "no_file_writes" in (audit.get("constraints") or []))
            if not accepted_audit:
                audit_state = {"required": True, "ok": False, "constraints": negative,
                               "reason": "negative_constraint_audit_missing",
                               "status": str((audit or {}).get("status") or "audit_failed"),
                               "detail": str((audit or {}).get("reason") or "")}
            else:
                audit_state = {"required": True, "ok": True, "constraints": negative,
                               "reason": "clean", "status": "clean",
                               "file_count_before": audit.get("file_count_before"),
                               "file_count_after": audit.get("file_count_after")}
        else:
            audit_state = {"required": True, "ok": None, "constraints": negative,
                           "reason": "not_evaluated_for_non_finish"}

    # R19 trusted states.  A caller that does not supply them keeps R17/R18
    # behaviour; production bridge always supplies them.  Once supplied as
    # required, finish is refused unless the OS boundary and original material
    # are independently confirmed.
    material_state = material_state or {"required": False, "ok": True,
                                        "reason": "not_supplied", "required_facts": []}
    isolation_state = isolation_state or {"required": False, "confirmed": True,
                                          "reason": "not_supplied", "records": []}
    if material_state.get("required") and material_state.get("ok") is not True:
        problems.append({"reason": "original_material_precondition_failed",
                         "detail": str(material_state.get("reason") or "unknown")})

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

    # Goal-level acceptance is checked against the ORIGINAL user request, not
    # merely against the model's plan or a single marker.  Every explicit user
    # literal and every model-declared acceptance check must appear in the real
    # stdout of a verified task belonging to this plan.
    verified_stdout = []
    for row in all_tasks or []:
        v = verify_fn(str(row.get("id") or ""))
        if v.get("verified"):
            verified_stdout.append(task_stdout(row))
    required_facts = []
    for fact in (list(ctx["user_requirements"]) + list(ctx["acceptance_checks"])
                 + list(extra_requirements or [])
                 + (list(material_state.get("required_facts") or [])
                    if material_state.get("required") else [])):
        fact = _clean(fact, 200)
        # Process limits are enforced by the executed tool calls, not by a
        # literal stdout line; demanding their presence would make finish
        # impossible even when the user's goal is genuinely satisfied.
        if fact and not is_process_constraint(fact) and fact not in required_facts:
            required_facts.append(fact)
    acceptance_states = [{"required_fact": fact,
                          "satisfied": any(fact in text for text in verified_stdout)}
                         for fact in required_facts]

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
        if accepted and not required_facts:
            accepted = False
            verdict_error = "无法从原始用户目标回读可验证的完成条件，不能仅凭步骤成功或标记命中判定完成"
        unsatisfied = [a["required_fact"] for a in acceptance_states if not a["satisfied"]]
        if accepted and unsatisfied:
            accepted = False
            verdict_error = ("步骤虽已成功，但用户目标的验收条件仍未由真实结果满足：" +
                             json.dumps(unsatisfied, ensure_ascii=False)[:1200])
        if accepted and audit_state["required"] and audit_state.get("ok") is not True:
            accepted = False
            verdict_error = ("原始目标含否定型约束，但没有独立文件系统审计证据证明其未被违反：" +
                             json.dumps(audit_state, ensure_ascii=False)[:1200])
        if accepted and material_state.get("required") and material_state.get("ok") is not True:
            accepted = False
            verdict_error = ("原始目标依赖真实输入材料，但材料存在性/可读性校验失败：" +
                             json.dumps(material_state, ensure_ascii=False)[:1200])
        if accepted and isolation_state.get("required") and isolation_state.get("confirmed") is not True:
            accepted = False
            verdict_error = ("无写入任务的执行边界未被确认，不能完成：" +
                             json.dumps(isolation_state, ensure_ascii=False)[:1200])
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
        "user_goal": ctx["user_goal"],
        "latest_user_text": _clean(latest_user_text, 4000),
        "acceptance_criteria": ctx["acceptance_criteria"],
        "acceptance_states": acceptance_states,
        "grounded": grounded,
        "problems": problems,
        "step_states": step_states,
        "audit_state": audit_state,
        "material_state": material_state,
        "isolation_state": isolation_state,
        "next_steps_raw": decision["next_steps_raw"],
        "error": verdict_error,
        "note": ("finish 已通过真实结果校验" if accepted and decision["decision"] == "finish"
                 else "请依据真实结果继续调整；已成功步骤不会重复执行"),
    }


def result_json(obj):
    return json.dumps(obj, ensure_ascii=False)[:6000]
