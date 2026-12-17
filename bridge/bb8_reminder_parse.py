# -*- coding: utf-8 -*-
"""用嘴说提醒：把中文口语时间解析成具体时刻。

为什么不用模型转述：实测 AGNES 会把提醒内容听错/改写（要"吃药"存成"提醒"），
时间也会算错。提醒是"到点要做的事"，错一条就是真错过，所以这里用确定性规则，
解析不出就明确说不支持，不猜。

覆盖的说法（够日常用，不追求穷举）：
  - 十分钟后 / 20分钟后 / 一个小时后 / 半小时后 / 1小时20分后
  - 明天早上八点 / 明早8点 / 明天8:30 / 后天晚上九点
  - 今天下午三点 / 今晚七点 / 今天晚上8点
  - 早上七点 / 上午九点半（没说今天就当今天或明天，取最近的将来）
  - 每天早上八点（重复）
  - 每周一早上九点（重复）
  - 下周三下午两点
"""
from __future__ import annotations

import datetime
import re
from typing import Optional, Tuple

CN_NUM = {
    "零": 0, "〇": 0, "一": 1, "二": 2, "两": 2, "三": 3, "四": 4, "五": 5,
    "六": 6, "七": 7, "八": 8, "九": 9, "十": 10,
}
# 口语里的时段 -> 粗略小时（用于"早上八点"这种没写具体钟点的）
PERIOD_HOUR = {
    "凌晨": 3, "早上": 8, "早晨": 8, "清晨": 7, "上午": 10, "中午": 12,
    "下午": 15, "傍晚": 18, "晚上": 20, "夜里": 22, "半夜": 23, "深夜": 22,
}
PERIOD_OFFSET = {
    # 时段词给出的"参考小时"，用来把"下午三点"这种修正成 15 点
    "下午": -12, "傍晚": -12, "晚上": -12, "夜里": -12, "深夜": -12, "半夜": -12,
    "上午": 0, "早上": 0, "早晨": 0, "清晨": 0, "凌晨": 0, "中午": 0,
}

_WEEKDAYS = {
    "一": 0, "二": 1, "三": 2, "四": 3, "五": 4, "六": 5, "日": 6, "天": 6,
}


def _cn_number(text: str) -> Optional[int]:
    """把 '十' '二十' '十五' '二十三' 这类中文数字转成 int。"""
    text = text.strip()
    if not text:
        return None
    if text.isdigit():
        return int(text)
    total = 0
    if "十" in text:
        head, _, tail = text.partition("十")
        head_val = CN_NUM.get(head, 1) if head else 1
        tail_val = CN_NUM.get(tail, 0) if tail else 0
        return head_val * 10 + tail_val
    total = 0
    for ch in text:
        if ch not in CN_NUM:
            return None
        total = total * 10 + CN_NUM[ch]
    return total


def _clock_from(text: str) -> Optional[Tuple[int, int]]:
    """从 '八点' '8点' '8:30' '八点半' '8点一刻' '8点05分' 里取 (时, 分)。"""
    m = re.search(r"(\d{1,2}|[零〇一二两三四五六七八九十]+)\s*[点时]\s*"
                  r"(半|一刻|三刻|\d{1,2}|[零〇一二两三四五六七八九十]+)?\s*"
                  r"(分)?", text)
    if not m:
        m2 = re.search(r"(\d{1,2})\s*[:：]\s*(\d{1,2})", text)
        if m2:
            return int(m2.group(1)), int(m2.group(2))
        return None
    hour = _cn_number(m.group(1))
    if hour is None:
        return None
    minute = 0
    sub = m.group(2)
    if sub:
        if sub == "半":
            minute = 30
        elif sub == "一刻":
            minute = 15
        elif sub == "三刻":
            minute = 45
        else:
            v = _cn_number(sub)
            if v is None:
                return None
            minute = v
    if hour > 24 or minute > 59:
        return None
    return hour, minute


def _apply_period(hour: int, period: Optional[str]) -> int:
    if period is None:
        return hour
    if hour < 12 and period in PERIOD_OFFSET and PERIOD_OFFSET[period] != 0:
        return hour - PERIOD_OFFSET[period]
    if hour == 12 and period in ("下午", "傍晚", "晚上", "夜里", "深夜", "半夜"):
        return 12
    return hour


def _nearest_future(base: datetime.datetime, hour: int, minute: int) -> datetime.datetime:
    """把 '今天/明天' 之外的裸时刻推到最近的将来（今天已过就顺延）。"""
    cand = base.replace(hour=hour, minute=minute, second=0, microsecond=0)
    if cand <= base:
        cand += datetime.timedelta(days=1)
    return cand


def parse_when(text: str, now: Optional[datetime.datetime] = None) -> Tuple[str, str]:
    """解析口语时间。

    返回 (kind, value)：
      kind == 'at'      -> value 是 'YYYY-MM-DD HH:MM'
      kind == 'repeat'  -> value 是 'daily 08:00' / 'weekdays 07:30' / 'weekly mon 09:00'
      kind == 'none'    -> 没解析出来，调用方应明确告诉用户不支持
    """
    raw = str(text or "")
    if not raw.strip():
        return "none", ""

    now = now or datetime.datetime.now()

    # ---- 1) 相对时间：X分钟后 / X小时后 ----
    m = re.search(r"(\d{1,3}|[零〇一二两三四五六七八九十]+)\s*个?\s*"
                  r"(半)?\s*(分钟|分|小时|钟头)\s*(之)?后", raw)
    if m:
        n = _cn_number(m.group(1))
        if n is None:
            return "none", ""
        if m.group(2) == "半":
            n = 0.5
        unit = m.group(3)
        if unit in ("分钟", "分"):
            delta = datetime.timedelta(minutes=n)
        else:
            delta = datetime.timedelta(hours=n)
        return "at", (now + delta).strftime("%Y-%m-%d %H:%M")

    # ---- 2) 重复：每天/每周/工作日 ----
    rep = None
    if re.search(r"每(天|日|晚|早)", raw):
        rep = "daily"
    elif re.search(r"工作日|每个工作日", raw):
        rep = "weekdays"
    elif re.search(r"每(周|星期|礼拜)", raw):
        rep = "weekly"
    elif re.search(r"每(个)?月", raw):
        rep = "monthly"

    # ---- 3) 星期几 ----
    weekday = None
    mw = re.search(r"(下*|这|本)?\s*(?:周|星期|礼拜)\s*([一二三四五六日天])", raw)
    if mw:
        weekday = _WEEKDAYS.get(mw.group(2))
        if weekday is not None:
            nxt = mw.group(1) or ""
            if nxt.startswith("下"):
                pass
            elif nxt in ("这", "本"):
                weekday = weekday

    # ---- 4) 重复的固定时刻：每天早上八点 ----
    if rep:
        hm = _clock_from(raw)
        if hm is None:
            return "none", ""
        hour, minute = hm
        period = _find_period(raw)
        hour = _apply_period(hour, period)
        if rep == "daily":
            return "repeat", "daily %02d:%02d" % (hour, minute)
        if rep == "weekdays":
            return "repeat", "weekdays %02d:%02d" % (hour, minute)
        if rep == "weekly":
            if weekday is None:
                return "none", ""
            names = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"]
            return "repeat", "weekly %s %02d:%02d" % (names[weekday], hour, minute)
        if rep == "monthly":
            md = re.search(r"每(?:个)?月\s*(\d{1,2})\s*[号日]", raw)
            if not md:
                return "none", ""
            return "repeat", "monthly %s %02d:%02d" % (int(md.group(1)), hour, minute)

    # ---- 5) 一次性时间 ----
    hm = _clock_from(raw)
    if hm is None:
        # 只说了日期没说钟点（'明天提醒我买菜'）：给一个明确时刻（早上 9 点）。
        # 返回时会在回答里说出具体几点，用户听错能立刻纠正。
        day_only = None
        if re.search(r"大后天", raw):
            day_only = 3
        elif re.search(r"后天", raw):
            day_only = 2
        elif re.search(r"明天|明早|明晚|明日|明儿", raw):
            day_only = 1
        elif re.search(r"今天|今晚|今早|今日", raw):
            day_only = 0
        if day_only is None:
            return "none", ""
        target = (now + datetime.timedelta(days=day_only)).replace(
            hour=9, minute=0, second=0, microsecond=0)
        if target <= now:
            target += datetime.timedelta(days=1)
        return "at", target.strftime("%Y-%m-%d %H:%M")
    hour, minute = hm
    period = _find_period(raw)
    hour = _apply_period(hour, period)

    day_delta = 0
    if re.search(r"大后天", raw):
        day_delta = 3
    elif re.search(r"后天", raw):
        day_delta = 2
    elif re.search(r"明天|明早|明晚|明日|明儿", raw):
        day_delta = 1
    elif re.search(r"今天|今晚|今早|今日", raw):
        day_delta = 0

    target = (now + datetime.timedelta(days=day_delta)).replace(
        hour=hour, minute=minute, second=0, microsecond=0)

    # 没指定日期：推到最近的将来
    if day_delta == 0 and not re.search(r"今天|今晚|今早|今日", raw):
        target = _nearest_future(now, hour, minute)
    elif target <= now:
        # 指定了今天但时间已过 -> 明天
        target += datetime.timedelta(days=1)

    # 星期几（不带"每天"）
    if weekday is not None:
        days = (weekday - target.weekday()) % 7
        if days == 0:
            days = 7
        target += datetime.timedelta(days=days)

    return "at", target.strftime("%Y-%m-%d %H:%M")


# ===== 取消 / 查询提醒 =====
# 用户说 '取消吃药那个提醒' -> 要按内容匹配到具体那一条。
# 只做明确的词：'取消'/'删掉'/'去掉'/'不用了' + 提醒动作词。
CANCEL_VERBS = ("取消", "删掉", "删除", "去掉", "不用了", "别提醒", "不用提醒",
                "撤掉", "取消掉", "移除")
CANCEL_OBJECTS = ("提醒", "闹钟", "备忘", "记号", "事项")
LIST_MARKERS = ("有哪些提醒", "有什么提醒", "我的提醒", "提醒列表", "看看提醒",
                "列一下提醒", "查看提醒", "都有什么提醒", "还剩什么提醒",
                "还有什么提醒", "提醒有哪些")
CANCEL_ALL_MARKERS = ("所有提醒", "全部提醒", "所有闹钟", "全部闹钟", "都取消",
                      "全都取消", "全删", "都删掉", "清空提醒", "清理提醒")


def parse_cancel(text: str):
    """判断是不是要取消提醒。

    返回 (mode, keyword)：
      mode == 'all'     -> '取消所有提醒'
      mode == 'one'     -> '取消吃药那个提醒'，keyword 是 '吃药'
      mode == 'list'    -> '有哪些提醒'
      mode == 'none'    -> 不是取消/查询
    """
    t = str(text or "").strip()
    if not t:
        return "none", ""

    if any(m in t for m in LIST_MARKERS):
        return "list", ""

    if any(v in t for v in CANCEL_VERBS):
        if any(m in t for m in CANCEL_ALL_MARKERS):
            return "all", ""
        # 要有提醒动作词，避免把'取消静音'之类误判
        if not any(o in t for o in CANCEL_OBJECTS):
            # '取消吃药' 这种省略'提醒'的说法：只有当关键词本身像个提醒内容
            # （有实际内容、且不太短）才当作取消某条，其余交给上层按普通指令处理。
            if len(t) <= 12:
                kw = _cancel_keyword(t)
                if kw and len(kw) >= 2 and not _looks_like_device_setting(kw):
                    return "one", kw
            return "none", ""
        kw = _cancel_keyword(t)
        if kw:
            return "one", kw
        # '删掉那个提醒'——说要删但没说删哪条：交给上层去问，别乱删。
        return "ambiguous", ""

    return "none", ""


# 这些词是设备设置，不是提醒内容。用户说'取消静音'不该被当成取消提醒。
DEVICE_SETTING_WORDS = ("静音", "声音", "音量", "闹钟声", "提示音", "播报", "语音",
                        "音乐", "震动", "震动", "播放", "监听", "录音", "摄像头",
                        "跟随", "唤醒", "对话", "聊天")


def _looks_like_device_setting(keyword: str) -> bool:
    return any(w in keyword for w in DEVICE_SETTING_WORDS)


def _cancel_keyword(text: str) -> str:
    """从 '取消吃药那个提醒' 里抽出 '吃药'。

    注意：不能直接用 extract_reminder_text，它会把'提醒'当触发词剥掉，
    也会把'取消'留在结果里。
    """
    t = str(text or "")
    # 先去掉取消动词
    for v in sorted(CANCEL_VERBS, key=len, reverse=True):
        t = t.replace(v, "")
    # 再去掉提醒动作词和量词
    for o in CANCEL_OBJECTS:
        t = t.replace(o, "")
    t = re.sub(r"(那个|这个|那条|这条|一下|一个|一番|的)\s*", "", t)
    # '把吃药的提醒取消了' -> '把吃药'：动词性助词'了'在中间也要去掉
    t = re.sub(r"[了啦呀啊吧呢]\s*", "", t)
    t = re.sub(r"^(把|将)\s*", "", t)
    t = t.strip(" ，,。.、:：")
    # 只留下提醒的内容（去掉时间描述，时间不参与匹配）
    t = re.sub(r"(今天|今晚|今早|明天|明早|明晚|后天|每天|每个工作日|工作日)", "", t)
    t = re.sub(r"(\d{1,2}|[零〇一二两三四五六七八九十]+)\s*[点时]\s*"
               r"(半|一刻|三刻|\d{1,2}|[零〇一二两三四五六七八九十]+)?\s*分?", "", t)
    t = t.strip(" ，,。.、:：")
    return t.strip()


def _find_period(text: str) -> Optional[str]:
    # 组合词优先：'今晚'/'明晚'/'明早' 里的时段含义要先定下来，
    # 否则 '今晚八点' 会因为词表里只有 '晚上' 而丢掉时段信息。
    for combo, period in (
        ("今晚", "晚上"), ("明晚", "晚上"), ("今早", "早上"), ("明早", "早上"),
        ("今晨", "清晨"), ("明晨", "清晨"), ("今午", "中午"), ("明午", "中午"),
        ("今晚儿", "晚上"),
    ):
        if combo in text:
            return period
    for w in ("凌晨", "早上", "早晨", "清晨", "上午", "中午", "下午", "傍晚",
              "晚上", "夜里", "深夜", "半夜"):
        if w in text:
            return w
    return None


def extract_reminder_text(user_text: str) -> str:
    """从 '提醒我明天早上八点吃药' 里抽出要提醒的内容 '吃药'。

    去掉开头的触发词，再剥掉时间短语（时间已经由 parse_when 处理），
    只留下用户真正要提醒的那件事。
    """
    t = str(user_text or "").strip()
    # 触发词可能在句首也可能在句中（'明天8点提醒我吃药'），全局剥掉。
    t = re.sub(r"(请|帮我|麻烦|能不能|可以|给我)?\s*"
               r"(记得|别忘了|提醒我|提醒一下|提醒|记一下|记下|告诉我|喊我|叫我)\s*", "", t)
    t = re.sub(r"(吧|呗|啊|哦|好吗|好不好|可以吗|谢谢|thanks)\s*$", "", t, flags=re.I)

    # 剥掉时间短语：'十分钟后' '明天早上八点' '每天' '每周三' '今晚八点' ...
    # 相对时间的中文数字也要能剥掉（'十分钟后' 里是中文 '十'）。
    t = re.sub(r"(\d{1,3}|[零〇一二两三四五六七八九十]+)\s*个?\s*半?\s*"
               r"(分钟|分|小时|钟头)\s*(之)?后", "", t)
    t = re.sub(r"(大后天|后天|明天|明早|明晚|明天|今天|今晚|今早|今日|明儿)", "", t)
    t = re.sub(r"(每\s*(天|日|周|星期|礼拜|个?月)|工作日|礼拜|星期)", "", t)
    t = re.sub(r"[一二三四五六日天]\s*(?:周|星期|礼拜)", "", t)
    t = re.sub(r"(凌晨|早上|早晨|清晨|上午|中午|下午|傍晚|晚上|夜里|深夜|半夜)", "", t)
    t = re.sub(r"(\d{1,2}|[零〇一二两三四五六七八九十]+)\s*[点时]\s*"
               r"(半|一刻|三刻|\d{1,2}|[零〇一二两三四五六七八九十]+)?\s*分?", "", t)
    t = re.sub(r"\d{1,2}\s*[:：]\s*\d{1,2}", "", t)
    t = re.sub(r"(第[一二三四五六七八九十]+[号日]|\d{1,2}[号日])", "", t)

    t = re.sub(r"^(在|于|到|到点|到时候|到了)?\s*", "", t)
    t = t.strip(" ，,。.、:：")
    return t.strip()


if __name__ == "__main__":
    import sys, io
    sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")
    now = datetime.datetime(2026, 12, 2, 15, 40)
    cases = [
        "提醒我明天早上八点吃药",
        "十分钟后提醒我起来活动",
        "明天8点提醒我吃药",
        "每天早上七点提醒我吃维生素",
        "工作日早上八点半提醒我打卡",
        "每周三下午两点提醒我开会",
        "今晚八点提醒我看电视",
        "后天上午九点提醒我交房租",
        "30分钟后提醒我烧水",
        "帮我记一下明天买菜",
        "提醒我",
    ]
    for c in cases:
        print("%-28s -> %s | text=%r" % (c, parse_when(c, now), extract_reminder_text(c)))
