"""代码辅助域工具（P2）。正则测试、cron 解释、UUID 与占位文本生成。纯本地、幂等。"""

from __future__ import annotations

import re
import uuid

from ..errors import ErrCode, fail, ok

_WORDS = ("lorem ipsum dolor sit amet consectetur adipiscing elit sed do eiusmod "
          "tempor incididunt ut labore et dolore magna aliqua enim minim veniam").split()


def regex_test(pattern: str, test_string: str, flags: str = "") -> dict:
    """在线测试正则：编译错误、匹配数、分组捕获、替换预览。

    Args:
        pattern: 正则表达式。
        test_string: 被测字符串。
        flags: 组合 i(忽略大小写) m(多行) s(点号跨行) x(宽松排版)。
    """
    if not isinstance(pattern, str) or not pattern:
        return fail(ErrCode.INVALID_INPUT, "pattern 不能为空")
    if not isinstance(test_string, str):
        return fail(ErrCode.INVALID_INPUT, "test_string 必须是字符串")
    fl = 0
    for ch in flags.lower():
        if ch == "i":
            fl |= re.IGNORECASE
        elif ch == "m":
            fl |= re.MULTILINE
        elif ch == "s":
            fl |= re.DOTALL
        elif ch == "x":
            fl |= re.VERBOSE
        else:
            return fail(ErrCode.INVALID_INPUT, f"未知 flag: {ch}")
    try:
        rx = re.compile(pattern, fl)
    except re.error as e:
        return fail(ErrCode.INVALID_INPUT, f"正则编译失败: {e}", retryable=False)

    matches = []
    for m in rx.finditer(test_string):
        matches.append({
            "match": m.group(0),
            "start": m.start(),
            "end": m.end(),
            "groups": list(m.groups()),
            "groupdict": m.groupdict(),
        })
        if len(matches) >= 100:
            break
    # 高亮预览：按匹配区间插入标记，不用 re.sub 模板避免转义歧义
    preview = []
    cursor = 0
    for m in matches:
        if m["start"] < cursor:
            continue
        preview.append(test_string[cursor:m["start"]])
        preview.append(f"⟨{m['match']}⟩")
        cursor = m["end"]
    preview.append(test_string[cursor:])
    return ok({
        "valid": True,
        "match_count": len(matches),
        "matches": matches,
        "replaced_preview": "".join(preview)[:2000],
    })


def _parse_cron_field(field: str, lo: int, hi: int, names: dict[str, int] | None = None) -> set[int] | None:
    names = names or {}
    out: set[int] = set()
    for part in field.split(","):
        if not part:
            return None
        step = 1
        if "/" in part:
            part, step_s = part.split("/", 1)
            if not step_s.isdigit() or int(step_s) <= 0:
                return None
            step = int(step_s)
        if part in ("*", ""):
            base = set(range(lo, hi + 1))
        elif "-" in part:
            a, b = part.split("-", 1)
            a, b = names.get(a.lower(), a), names.get(b.lower(), b)
            if not (str(a).isdigit() and str(b).isdigit()):
                return None
            if int(a) < lo or int(b) > hi or int(a) > int(b):
                return None
            base = set(range(int(a), int(b) + 1))
        else:
            v = names.get(part.lower(), part)
            if not str(v).isdigit() or not (lo <= int(v) <= hi):
                return None
            base = {int(v)}
        out |= {v for v in base if (v - lo) % step == 0}
    return out or None


_MONTH_NAMES = {m: i + 1 for i, m in enumerate(
    "jan feb mar apr may jun jul aug sep oct nov dec".split())}
_DOW_NAMES = {d: i for i, d in enumerate(
    "sun mon tue wed thu fri sat".split())}


def cron_parse(expression: str, count: int = 5, base_ts: int | None = None, tz: str = "Asia/Shanghai") -> dict:
    """解释 5 段 cron 表达式并推算接下来 N 次触发时间（分 时 日 月 周；周 0/7=周日）。

    Args:
        expression: cron 表达式，如 "*/15 9-18 * * 1-5"。
        count: 返回触发次数（上限 20）。
        base_ts: 基准 Unix 时间戳；缺省取当前时间。
        tz: 计算所用时区。
    """
    if not isinstance(expression, str):
        return fail(ErrCode.INVALID_INPUT, "expression 必须是字符串")
    fields = expression.split()
    if len(fields) != 5:
        return fail(ErrCode.INVALID_INPUT, "需要 5 段：分 时 日 月 周")
    minute = _parse_cron_field(fields[0], 0, 59)
    hour = _parse_cron_field(fields[1], 0, 23)
    dom = _parse_cron_field(fields[2], 1, 31)
    month = _parse_cron_field(fields[3], 1, 12, _MONTH_NAMES)
    dow = _parse_cron_field(fields[4], 0, 7, _DOW_NAMES)
    if None in (minute, hour, dom, month, dow):
        return fail(ErrCode.INVALID_INPUT, f"cron 字段非法: {expression}", retryable=False)
    dow = {0 if d == 7 else d for d in dow}

    from datetime import datetime, timedelta
    from zoneinfo import ZoneInfo
    try:
        zone = ZoneInfo(tz)
    except Exception:
        return fail(ErrCode.INVALID_INPUT, f"未知时区: {tz}")
    moment = datetime.fromtimestamp(base_ts, zone) if base_ts else datetime.now(zone)
    moment = moment.replace(second=0, microsecond=0) + timedelta(minutes=1)

    count = max(1, min(count, 20))
    triggers = []
    # 标准 cron 语义：dom 与 dow 都受限时取「或」，仅一方受限时按该方匹配
    dom_restricted = fields[2] != "*"
    dow_restricted = fields[4] != "*"

    def day_ok(m) -> bool:
        day_match = m.day in dom
        dow_match = ((m.weekday() + 1) % 7) in dow
        if dom_restricted and dow_restricted:
            return day_match or dow_match
        if dom_restricted:
            return day_match
        return dow_match

    # 逐分钟推进，上限 400 天
    for _ in range(60 * 24 * 400):
        if (moment.minute in minute and moment.hour in hour
                and moment.month in month and day_ok(moment)):
            triggers.append(moment.isoformat())
            if len(triggers) >= count:
                break
        moment += timedelta(minutes=1)
    return ok({
        "expression": expression,
        "timezone": tz,
        "next_triggers": triggers,
        "matched": len(triggers),
    })


def uuid_generate(count: int = 1, version: int = 4) -> dict:
    """生成 UUID。

    Args:
        count: 生成数量（上限 100）。
        version: 4（随机）或 1（时间戳+节点，本机生成）。
    """
    count = max(1, min(count, 100))
    if version not in (1, 4):
        return fail(ErrCode.UNSUPPORTED, "version 仅支持 1 或 4")
    gen = uuid.uuid1 if version == 1 else uuid.uuid4
    return ok({"uuids": [str(gen()) for _ in range(count)], "version": version})


def lorem_generate(words: int = 50, sentences: int = 0, seed: str = "") -> dict:
    """生成占位文本（lorem ipsum）。给定 seed 则结果可复现。

    Args:
        words: 目标词数（上限 2000）。
        sentences: 目标句数（8~14 词一句，给出则覆盖 words）。
        seed: 可选随机种子，保证同一 seed 输出一致。
    """
    import random
    words = max(1, min(words, 2000))
    if sentences:
        words = max(8, min(sentences, 100) * 11)
    rng = random.Random(seed) if seed else random.Random()
    out = [rng.choice(_WORDS) for _ in range(words)]
    for i in range(0, len(out), rng.randint(8, 14)):
        if i < len(out):
            out[i] = out[i].capitalize()
    text = " ".join(out) + "."
    return ok({"text": text, "words": len(out)})
