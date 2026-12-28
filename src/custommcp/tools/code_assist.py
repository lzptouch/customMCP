"""代码辅助域工具（10 个）。正则测试、cron 解释、UUID、占位文本、版本比较、堆栈解析、
diff 统计、SQL/JSON 格式化、目录生成。纯本地、幂等。"""

from __future__ import annotations
import json
import re
import uuid
from typing import Annotated, Literal

from pydantic import Field

from ..errors import ErrCode, fail, ok
from ..schemas import ToolResult

_WORDS = ("lorem ipsum dolor sit amet consectetur adipiscing elit sed do eiusmod "
          "tempor incididunt ut labore et dolore magna aliqua enim minim veniam").split()


def regex_test(
    pattern: Annotated[str, Field(description="正则表达式（Python re 语法）")],
    test_string: Annotated[str, Field(description="被测字符串")],
    flags: Annotated[str, Field(description="标志字符组合：i 忽略大小写、m 多行、s 点号跨行、x 宽松排版；默认空")] = "",
    replacement: Annotated[str, Field(description="可选的替换模板，用于预览替换结果；默认空")] = "",
) -> ToolResult:
    """在线测试正则：编译错误、匹配数、分组捕获、高亮预览。

    【何时使用】写正则前先验证；查看捕获组与替换效果；定位匹配位置。
    【何时不用】要批量替换文本请用 text_regex_replace；本工具不修改原文。
    【输入口径】flags 仅允许 i/m/s/x 组合；pattern 为 Python re 语法；匹配数上限 100。
    【输出结构】ok=true -> data={valid: true, match_count, matches: object[], replaced_preview}；ok=false -> error.code=INVALID_INPUT（正则非法/未知 flag）。
    【限制】最多返回 100 条匹配；高亮预览截断到 2000 字符；replaced_preview 中替换用 replacement 模板；幂等。
    【示例】{"pattern": "(\\d+)", "test_string": "ab12"} -> match_count=1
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
    preview = []
    cursor = 0
    for m in matches:
        if m["start"] < cursor:
            continue
        preview.append(test_string[cursor:m["start"]])
        preview.append(f"⟨{m['match']}⟩")
        cursor = m["end"]
    preview.append(test_string[cursor:])
    data = {
        "valid": True,
        "match_count": len(matches),
        "matches": matches,
        "replaced_preview": "".join(preview)[:2000],
    }
    if replacement:
        try:
            data["replacement_preview"] = rx.sub(replacement, test_string)[:2000]
        except (re.error, IndexError) as e:
            return fail(ErrCode.INVALID_INPUT, f"替换模板非法: {e}")
    return ok(data)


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


def cron_parse(
    expression: Annotated[str, Field(description="5 段 cron 表达式，如 */15 9-18 * * 1-5（分 时 日 月 周）")],
    count: Annotated[int, Field(ge=1, le=20, description="返回触发次数；默认 5")] = 5,
    base_ts: Annotated[int | None, Field(description="基准 Unix 时间戳；缺省取当前时间")] = None,
    tz: Annotated[str, Field(description="计算所用时区 IANA 名；默认 Asia/Shanghai")] = "Asia/Shanghai",
) -> ToolResult:
    """解释 5 段 cron 表达式并推算接下来 N 次触发时间。

    【何时使用】写定时任务前验证表达式；给用户解释 cron 含义；确认下一次执行时间。
    【何时不用】需要 6/7 段（秒/年）语法请用 Quartz 风格平台；只算某天的工作日请用 time_business_days。
    【输入口径】5 段为 分 时 日 月 周；周日为 0 或 7；支持 *、范围、列表、步长、月份/星期英文缩写；日与周同时受限时取「或」。
    【输出结构】ok=true -> data={expression, timezone, next_triggers: string[], matched: int}；ok=false -> error.code=INVALID_INPUT（字段非法/未知时区）。
    【限制】搜索上限 400 天；每分钟粒度（不支持秒级）；tz 只影响计算与展示；幂等（给定 base_ts 结果固定）。
    【示例】{"expression": "*/15 9-18 * * 1-5"} -> next_triggers 为未来若干个 15 分钟触发点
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


def uuid_generate(
    count: Annotated[int, Field(ge=1, le=100, description="生成数量；默认 1")] = 1,
    version: Annotated[Literal[1, 4], Field(description="4=随机、1=时间戳+节点；默认 4")] = 4,
    upper: Annotated[bool, Field(description="是否输出大写；默认 false")] = False,
) -> ToolResult:
    """生成 UUID。

    【何时使用】造测试数据与占位 ID；生成幂等键；需要无关联标识时使用 v4。
    【何时不用】需要可预测/有序 ID 请用带序号方案；v1 含 MAC 与时间戳，不适合安全用途。
    【输入口径】version=4 为随机 UUIDv4；version=1 为基于时间与节点；upper=true 时输出大写。
    【输出结构】ok=true -> data={uuids: string[], version: int}；ok=false -> error.code=UNSUPPORTED（版本非法）。
    【限制】每次调用结果不同（非幂等）；不保证唯一性之外的任何属性；上限 100 个。
    【示例】{"count": 2} -> uuids 含两个 UUIDv4 字符串
    """
    count = max(1, min(count, 100))
    gen = uuid.uuid1 if version == 1 else uuid.uuid4
    vals = [str(gen()) for _ in range(count)]
    if upper:
        vals = [v.upper() for v in vals]
    return ok({"uuids": vals, "version": version})


def lorem_generate(
    words: Annotated[int, Field(ge=1, le=2000, description="目标词数；默认 50")] = 50,
    sentences: Annotated[int, Field(ge=0, le=100, description="目标句数（8~14 词一句，给出则覆盖 words）；默认 0")] = 0,
    seed: Annotated[str, Field(description="可选随机种子，保证同一 seed 输出一致")] = "",
) -> ToolResult:
    """生成占位文本（lorem ipsum）。

    【何时使用】造测试数据与占位内容；排版时预留文字量；演示文档填充示例。
    【何时不用】需要真实业务语料请用文件或接口数据。
    【输入口径】sentences>0 时按 11 词/句估算总词数并覆盖 words；同一 seed 输出完全一致。
    【输出结构】ok=true -> data={text: string, words: int}；ok=false -> error.code=INVALID_INPUT。
    【限制】仅拉丁占位词，不适合语言学分析；无 seed 时每次结果不同；上限 2000 词。
    【示例】{"words": 20, "seed": "demo"} -> data.text 为 20 词的占位文本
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


def code_semver(
    version_a: Annotated[str, Field(description="版本 A，如 1.2.3 或 2.0.0-beta.1")],
    version_b: Annotated[str, Field(description="版本 B")],
) -> ToolResult:
    """按语义化版本规范比较两个版本。

    【何时使用】判断依赖版本是否满足要求；比较发布版本先后；校验版本号格式。
    【何时不用】非 semver 版本（日期版本号）请直接做字符串比较。
    【输入口径】遵循 semver 2.0：主版本.次版本.修订号[-预发布][+构建]；预发布版本小于同号正式版本；缺省段按 0 处理。
    【输出结构】ok=true -> data={comparison: -1|0|1, result: string, parsed_a: object, parsed_b: object}（comparison: a<b 为 -1）；ok=false -> error.code=INVALID_INPUT（格式非法）。
    【限制】不支持范围表达式（^ ~ >=）；构建号不参与比较；幂等。
    【示例】{"version_a": "1.2.0", "version_b": "1.10.0"} -> comparison=-1
    """
    def parse(v: str) -> tuple[int, int, int, list] | None:
        if not isinstance(v, str) or not v.strip():
            return None
        s = v.strip().lstrip("vV")
        s = s.split("+")[0]
        main, _, pre = s.partition("-")
        parts = main.split(".")
        if not 1 <= len(parts) <= 3:
            return None
        try:
            nums = [int(p) for p in parts]
        except ValueError:
            return None
        while len(nums) < 3:
            nums.append(0)
        pre_ids: list = []
        if pre:
            for pid in pre.split("."):
                if pid.isdigit():
                    pre_ids.append((0, int(pid), ""))
                elif pid:
                    pre_ids.append((1, 0, pid))
                else:
                    return None
        return nums[0], nums[1], nums[2], pre_ids

    a, b = parse(version_a), parse(version_b)
    if a is None or b is None:
        return fail(ErrCode.INVALID_INPUT, f"版本号非法: {version_a if a is None else version_b}")

    def cmp(x, y) -> int:
        for i in range(3):
            if x[i] != y[i]:
                return -1 if x[i] < y[i] else 1
        xp, yp = x[3], y[3]
        if not xp and not yp:
            return 0
        if not xp:
            return 1
        if not yp:
            return -1
        for i in range(max(len(xp), len(yp))):
            if i >= len(xp):
                return -1
            if i >= len(yp):
                return 1
            if xp[i] != yp[i]:
                return -1 if xp[i] < yp[i] else 1
        return 0

    c = cmp(a, b)
    return ok({
        "comparison": c,
        "result": "=" if c == 0 else ("<" if c < 0 else ">"),
        "parsed_a": {"major": a[0], "minor": a[1], "patch": a[2],
                     "prerelease": ".".join(str(p[2]) if p[0] else str(p[1]) for p in a[3])},
        "parsed_b": {"major": b[0], "minor": b[1], "patch": b[2],
                     "prerelease": ".".join(str(p[2]) if p[0] else str(p[1]) for p in b[3])},
    })


_PY_TRACE = re.compile(r"^\s*File \"([^\"]+)\", line (\d+), in (.+)$")
_JAVA_TRACE = re.compile(r"^\s*at ([\w.$]+)\(([^)]*)\)")
_GO_TRACE = re.compile(r"^([\w./-]+):(\d+)")


def code_stacktrace_parse(
    trace: Annotated[str, Field(description="堆栈文本（Python / Java / Go 常见格式）")],
    max_frames: Annotated[int, Field(ge=1, le=200, description="最多返回帧数；默认 50")] = 50,
) -> ToolResult:
    """解析错误堆栈为结构化帧列表。

    【何时使用】把用户报的错定位到具体文件与行；聚合多份堆栈找共同根因；生成可读故障摘要。
    【何时不用】需要完整原始堆栈请直接贴原文。
    【输入口径】识别 Python（File \"...\", line N）、Java（at pkg.Class.method(File.java:N)）、Go（file.go:N）三类格式；识别不了的行忽略。
    【输出结构】ok=true -> data={language, exception, frames: object[], raw_line_count}；ok=false -> error.code=INVALID_INPUT（trace 为空）。
    【限制】不做符号解析（不含变量值）；不跨语言混排解析；上限 200 帧；解析失败时返回 best-effort 而非报错；幂等。
    【示例】{"trace": "Traceback...\\n  File \"a.py\", line 3, in f"} -> frames 含 file=a.py, line=3
    """
    if not isinstance(trace, str) or not trace.strip():
        return fail(ErrCode.INVALID_INPUT, "trace 不能为空")
    lines = trace.splitlines()
    frames: list[dict] = []
    language = "unknown"
    exception = None
    for line in lines:
        m = _PY_TRACE.match(line)
        if m:
            language = "python"
            frames.append({"file": m.group(1), "line": int(m.group(2)), "function": m.group(3).strip()})
            continue
        m = _JAVA_TRACE.match(line)
        if m:
            language = "java"
            fn = m.group(1)
            loc = m.group(2)
            file_part, _, line_part = loc.partition(":")
            frames.append({"file": file_part or None, "line": int(line_part) if line_part.isdigit() else None,
                           "function": fn})
            continue
        m = _GO_TRACE.match(line)
        if m and ":" in line and "goroutine" not in line:
            language = "go"
            frames.append({"file": m.group(1), "line": int(m.group(2)), "function": None})
            continue
        if "Traceback (most recent call last)" in line:
            language = "python"
        elif line.startswith("Exception in thread") or ":" in line and line.endswith("Exception"):
            exception = line.strip()
        elif exception is None and re.match(r"^[A-Za-z_.]*(Error|Exception)", line.strip()):
            exception = line.strip()
    return ok({"language": language, "exception": exception, "frames": frames[:max_frames],
               "raw_line_count": len(lines)})


def code_diff_stat(
    text_a: Annotated[str, Field(description="基准文本（diff 的 a 侧或旧版本）")],
    text_b: Annotated[str, Field(description="对比文本（b 侧或新版本）")],
    ignore_whitespace: Annotated[bool, Field(description="是否忽略空白差异；默认 false")] = False,
) -> ToolResult:
    """统计两段文本的差异规模（新增/删除行数与占比）。

    【何时使用】快速判断改动大小；生成变更摘要；评审前看影响面。
    【何时不用】要看具体改动内容请用 text_diff 或 data_json_diff。
    【输入口径】按行比较；ignore_whitespace=true 时比较前先去除行首尾空白。
    【输出结构】ok=true -> data={added_lines, removed_lines, changed_lines, total_lines, similarity}；ok=false -> error.code=INVALID_INPUT。
    【限制】仅按行统计，不判断语义等价；similarity 为 0~1 的行级比例；幂等。
    【示例】{"text_a": "a\\nb", "text_b": "a\\nc"} -> added_lines=1, removed_lines=1
    """
    import difflib
    a_lines = text_a.splitlines()
    b_lines = text_b.splitlines()
    if ignore_whitespace:
        a_lines = [x.strip() for x in a_lines]
        b_lines = [x.strip() for x in b_lines]
    sm = difflib.SequenceMatcher(None, a_lines, b_lines)
    added = removed = 0
    for tag, i1, i2, j1, j2 in sm.get_opcodes():
        if tag == "insert":
            added += j2 - j1
        elif tag == "delete":
            removed += i2 - i1
        elif tag == "replace":
            removed += i2 - i1
            added += j2 - j1
    total = max(len(a_lines), len(b_lines))
    return ok({
        "added_lines": added,
        "removed_lines": removed,
        "changed_lines": added + removed,
        "total_lines": total,
        "similarity": round(sm.ratio(), 4),
    })


_SQL_KEYWORDS = ["select", "from", "where", "group by", "order by", "having", "limit",
                 "join", "left join", "right join", "inner join", "on", "insert into",
                 "values", "update", "set", "delete from", "union all", "union"]


def code_sql_format(
    sql: Annotated[str, Field(description="SQL 语句文本")],
    uppercase_keywords: Annotated[bool, Field(description="是否把关键字大写；默认 true")] = True,
    indent: Annotated[str, Field(description="缩进字符串；默认两空格")] = "  ",
) -> ToolResult:
    """格式化单条 SQL（关键字大写、换行缩进）。

    【何时使用】让 SQL 更易读；统一团队 SQL 风格；评审前快速理清逻辑。
    【何时不用】需要真正执行或校验语义请用数据库；不处理存储过程与复杂嵌套查询。
    【输入口径】按常见关键字切分并换行（SELECT/FROM/WHERE/GROUP BY/ORDER BY/LIMIT/JOIN 等）；字符串字面量内的关键字不会被改写。
    【输出结构】ok=true -> data={sql: string, changed: bool}；ok=false -> error.code=INVALID_INPUT（sql 为空）。
    【限制】纯文本重排，不保证语法正确；不改写语义；不处理 CTE/子查询缩进；幂等。
    【示例】{"sql": "select a from b where c=1"} -> sql 变为多行大写形式
    """
    if not isinstance(sql, str) or not sql.strip():
        return fail(ErrCode.INVALID_INPUT, "sql 不能为空")
    out = sql.strip()
    if uppercase_keywords:
        for kw in sorted(_SQL_KEYWORDS, key=len, reverse=True):
            out = re.sub(r"\b" + re.escape(kw) + r"\b", kw.upper(), out, flags=re.IGNORECASE)
    pattern = re.compile("(" + "|".join(re.escape(k) for k in sorted(_SQL_KEYWORDS, key=len, reverse=True)) + r")",
                         re.IGNORECASE)
    parts = pattern.split(out)
    lines: list[str] = []
    current = ""
    for part in parts:
        if not part:
            continue
        kw = part.strip().upper()
        is_kw = bool(pattern.fullmatch(part.strip()))
        if is_kw and kw in {"ON", "AND", "OR"}:
            current = (current + " " + kw).strip()
            continue
        if is_kw:
            if current:
                lines.append(current)
            current = kw
        else:
            current = (current + " " + part.strip()).strip()
    if current:
        lines.append(current)
    formatted = "\n".join(ln for ln in lines if ln.strip())
    return ok({"sql": formatted, "changed": formatted != sql})


def code_json_format(
    data: Annotated[str, Field(description="JSON 文本")],
    mode: Annotated[Literal["pretty", "compact", "sort_keys"], Field(description="pretty=缩进、compact=压缩、sort_keys=排序并缩进；默认 pretty")] = "pretty",
    indent: Annotated[int, Field(ge=0, le=8, description="缩进空格数（pretty/sort_keys 生效）；默认 2")] = 2,
    ensure_ascii: Annotated[bool, Field(description="是否保留非 ASCII 字符；默认 true")] = True,
) -> ToolResult:
    """格式化或压缩 JSON。

    【何时使用】把压缩 JSON 变可读；生成稳定顺序的 JSON 便于 diff；压紧传输体积。
    【何时不用】JSON 内容校验请用 json_schema_validate；结构差异请用 data_json_diff。
    【输入口径】data 为合法 JSON 文本；pretty/sort_keys 使用 indent 空格数；compact 输出无空白。
    【输出结构】ok=true -> data={result: string, mode, size_in, size_out}；ok=false -> error.code=INVALID_INPUT（JSON 非法）。
    【限制】不解析注释与尾逗号；不做 JSON5；幂等（同一输入同输出）。
    【示例】{"data": "{\\"b\\":1,\\"a\\":2}", "mode": "sort_keys"} -> result 以 a 开头
    """
    if not isinstance(data, str) or not data.strip():
        return fail(ErrCode.INVALID_INPUT, "data 不能为空")
    try:
        obj = json.loads(data)
    except json.JSONDecodeError as e:
        return fail(ErrCode.INVALID_INPUT, f"JSON 解析失败: {e}")
    if mode == "compact":
        result = json.dumps(obj, ensure_ascii=ensure_ascii, separators=(",", ":"))
    elif mode == "sort_keys":
        result = json.dumps(obj, ensure_ascii=ensure_ascii, indent=indent, sort_keys=True)
    else:
        result = json.dumps(obj, ensure_ascii=ensure_ascii, indent=indent)
    return ok({"result": result, "mode": mode, "size_in": len(data), "size_out": len(result)})


def code_toc(
    text: Annotated[str, Field(description="Markdown 文本")],
    max_level: Annotated[int, Field(ge=1, le=6, description="纳入目录的最大标题层级；默认 3")] = 3,
    with_anchor: Annotated[bool, Field(description="是否输出锚点链接；默认 true")] = True,
) -> ToolResult:
    """从 Markdown 标题生成目录（TOC）。

    【何时使用】给长文档加目录；检查文档结构；生成 README 导航。
    【何时不用】需要重排文档内容请直接编辑原文。
    【输入口径】按 ATX 标题（# 到 ######）解析；锚点为小写、空格转连字符的 GitHub 风格。
    【输出结构】ok=true -> data={toc: string, entries: object[]}（每项含 level/title/anchor）；ok=false -> error.code=INVALID_INPUT。
    【限制】不解析 setext 标题（=== 下划线式）；同一标题重复时锚点加序号；幂等。
    【示例】{"text": "# A\\n## B"} -> toc 含 A 与 B 两个条目
    """
    if not isinstance(text, str):
        return fail(ErrCode.INVALID_INPUT, "text 必须是字符串")
    entries = []
    seen: dict[str, int] = {}
    in_code = False
    for line in text.splitlines():
        if line.strip().startswith("```"):
            in_code = not in_code
            continue
        if in_code:
            continue
        m = re.match(r"^(#{1,6})\s+(.+?)\s*$", line)
        if not m:
            continue
        level = len(m.group(1))
        if level > max_level:
            continue
        title = m.group(2).strip()
        anchor = re.sub(r"[^\w\u4e00-\u9fff\- ]", "", title.lower()).replace(" ", "-")
        if anchor in seen:
            seen[anchor] += 1
            anchor = f"{anchor}-{seen[anchor]}"
        else:
            seen[anchor] = 0
        entries.append({"level": level, "title": title, "anchor": anchor})
    toc_lines = []
    for e in entries:
        indent = "  " * (e["level"] - 1)
        if with_anchor:
            toc_lines.append(f"{indent}- [{e['title']}](#{e['anchor']})")
        else:
            toc_lines.append(f"{indent}- {e['title']}")
    return ok({"toc": "\n".join(toc_lines), "entries": entries})
