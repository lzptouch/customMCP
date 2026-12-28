"""文本处理域工具（12 个）。纯函数、幂等、无外部副作用；输入长度设上限防撑爆上下文。

每个工具的描述统一为 7 段式契约：用途 / 何时使用 / 何时不用 / 输入口径 / 输出结构 / 限制 / 示例。
参数说明一律写在 `inputSchema`（Annotated + Field），不写进描述正文。
"""

from __future__ import annotations

import difflib
import re
from typing import Annotated, Literal

from pydantic import Field

from ..errors import ErrCode, fail, ok
from ..schemas import ToolResult

_MAX_INPUT_CHARS = 200_000
_MAX_OUTPUT_CHARS = 50_000

_Mode = Literal["length", "paragraph", "regex"]
_Case = Literal["snake", "camel", "pascal", "kebab", "upper", "lower"]
_Unique = Literal["unique", "dedupe", "sort"]
_RedactType = Literal["phone", "email", "id_card", "bank_card", "ipv4", "all"]


def _check_input(text: str) -> ToolResult | None:
    if not isinstance(text, str):
        return fail(ErrCode.INVALID_INPUT, "text 必须是字符串")
    if len(text) > _MAX_INPUT_CHARS:
        return fail(ErrCode.TOO_LARGE, f"输入超过 {_MAX_INPUT_CHARS} 字符上限")
    return None


def _clip_output(text: str) -> str:
    if len(text) > _MAX_OUTPUT_CHARS:
        return text[:_MAX_OUTPUT_CHARS] + f"\n...[已截断，原长 {len(text)} 字符]"
    return text


def text_truncate(
    text: Annotated[str, Field(description="待截断文本，UTF-8；上限 200000 字符")],
    max_chars: Annotated[int, Field(ge=0, le=200_000, description="保留的最大字符数（不含后缀），按字符非字节计；默认 2000")] = 2000,
    suffix: Annotated[str, Field(description="截断后附加的后缀，默认「…」；可传空串")] = "…",
) -> ToolResult:
    """按字符截断文本，超长时附加省略后缀。

    【何时使用】把超长内容裁到指定长度：日志/正文预览、模型上下文瘦身、字段长度校验。
    【何时不用】要保留完整结构再切块请用 text_split；要按语义摘要请用写作类提示词。
    【输入口径】text 为 UTF-8 文本；max_chars 按字符计数（含换行，不含后缀）；suffix 追加在结果末尾。
    【输出结构】ok=true -> data={text: string, truncated: bool, original_chars: int}；ok=false -> error.code ∈ {INVALID_INPUT, TOO_LARGE}。
    【限制】text 上限 200000 字符；纯字符级截断，可能截断在句子中间；幂等、同输入同输出。
    【示例】{"text": "abcdef", "max_chars": 3} -> text="abc…", truncated=true
    """
    err = _check_input(text)
    if err:
        return err
    if len(text) <= max_chars:
        return ok({"text": text, "truncated": False, "original_chars": len(text)})
    return ok({"text": text[:max_chars] + suffix, "truncated": True, "original_chars": len(text)})


def text_split(
    text: Annotated[str, Field(description="待切块文本，UTF-8；上限 200000 字符")],
    mode: Annotated[_Mode, Field(description="切分方式：length=固定长度、paragraph=按空行、regex=按正则分隔；默认 length")] = "length",
    size: Annotated[int, Field(ge=1, le=200_000, description="mode=length 时的块大小（字符数）；默认 2000，其他模式忽略")] = 2000,
    pattern: Annotated[str | None, Field(description="mode=regex 时的分隔正则（Python re 语法，分隔符本身不保留）；其他模式忽略")] = None,
) -> ToolResult:
    """把长文本按长度、段落或正则切块，用于分片处理与向量化前的预处理。

    【何时使用】上下文超长需分片；按语义段落切分后逐段处理；按自定义分隔符切日志或对话。
    【何时不用】仅需截断头部请用 text_truncate；需要语义合并/摘要请用写作类提示词，不要用本工具替代理解。
    【输入口径】size 仅 mode=length 生效（字符数，非字节）；pattern 仅 mode=regex 生效，按 re.split 语义；paragraph 按空行（\\n\\s*\\n）切分并丢弃空段。
    【输出结构】ok=true -> data={chunks: string[], count: int}；ok=false -> error.code ∈ {INVALID_INPUT(size<=0/pattern 缺失/正则非法), UNSUPPORTED(mode 非法), TOO_LARGE}。
    【限制】text 上限 200000 字符；结果为纯字符级切分，不做语义合并；幂等。
    【示例】{"text": "A段\\n\\nB段", "mode": "paragraph"} -> chunks=["A段","B段"]
    """
    err = _check_input(text)
    if err:
        return err
    if mode == "length":
        if size <= 0:
            return fail(ErrCode.INVALID_INPUT, "size 必须为正整数")
        chunks = [text[i : i + size] for i in range(0, len(text), size)]
    elif mode == "paragraph":
        chunks = [c.strip() for c in re.split(r"\n\s*\n", text) if c.strip()]
    elif mode == "regex":
        if not pattern:
            return fail(ErrCode.INVALID_INPUT, "regex 模式必须提供 pattern")
        try:
            chunks = [c for c in re.split(pattern, text) if c]
        except re.error as e:
            return fail(ErrCode.INVALID_INPUT, f"正则非法: {e}")
    else:
        return fail(ErrCode.UNSUPPORTED, f"不支持的 mode: {mode}", retryable=False)
    return ok({"chunks": chunks, "count": len(chunks)})


def text_normalize(
    text: Annotated[str, Field(description="待处理文本，UTF-8；上限 200000 字符")],
    full_width: Annotated[bool, Field(description="是否做全角→半角转换（空格、字母数字、常见标点）；默认 true")] = True,
    whitespace: Annotated[bool, Field(description="是否把连续空白压缩为单个空格并去掉行首尾空白；默认 true")] = True,
    line_endings: Annotated[bool, Field(description="是否把 CRLF/CR 统一为 LF；默认 true")] = True,
) -> ToolResult:
    """文本规范化：全角转半角、压缩连续空白、统一换行为 LF。

    【何时使用】清洗用户输入/爬取文本以便比较或入库；统一不同来源文本的空白与换行。
    【何时不用】需要语义改写请用写作类提示词；需要 Unicode 规范化（NFC/NFD）本工具不支持。
    【输入口径】三个开关相互独立；full_width 只转换 ASCII 区全角字符与全角空格，不动中文标点。
    【输出结构】ok=true -> data={text: string, original_chars: int}；ok=false -> error.code ∈ {INVALID_INPUT, TOO_LARGE}。
    【限制】不做大小写转换、不去除零宽字符；输出上限 50000 字符（超出截断并标注）；幂等。
    【示例】{"text": "Ｈｅｌｌｏ，　Ｗｏｒｌｄ！"} -> text="Hello, World!"
    """
    err = _check_input(text)
    if err:
        return err
    out = text
    if line_endings:
        out = out.replace("\r\n", "\n").replace("\r", "\n")
    if whitespace:
        out = re.sub(r"[ \t\f\v]+", " ", out)
        out = re.sub(r" *\n *", "\n", out)
    if full_width:
        table = {0x3000: 0x20}
        for i in range(0xFF01, 0xFF5F):
            table[i] = i - 0xFEE0
        out = out.translate(table)
    return ok({"text": _clip_output(out), "original_chars": len(text)})


def text_diff(
    text_a: Annotated[str, Field(description="原文（基准）")],
    text_b: Annotated[str, Field(description="修改后文本")],
    context_lines: Annotated[int, Field(ge=0, le=50, description="diff 上下文中显示的行数；默认 3")] = 3,
) -> ToolResult:
    """比较两段文本，输出 unified diff。

    【何时使用】给出改动摘要、评审文案变更、对比两个版本片段。
    【何时不用】需要结构化字段级差异（JSON）请用 data_json_diff；只看新增删了什么请用 code_diff_stat。
    【输入口径】按行比较（splitlines）；文本 A 为基准（-），文本 B 为新内容（+）。
    【输出结构】ok=true -> data={diff: string}（unified diff 文本）；ok=false -> error.code ∈ {INVALID_INPUT, TOO_LARGE}。
    【限制】不含行号信息；不做空白敏感标记（空白差异也会体现为整行变化）；幂等。
    【示例】{"text_a": "a\\nb", "text_b": "a\\nc"} -> diff 含 "-b" 与 "+c"
    """
    for t in (text_a, text_b):
        err = _check_input(t)
        if err:
            return err
    diff = difflib.unified_diff(
        text_a.splitlines(), text_b.splitlines(),
        fromfile="a", tofile="b", lineterm="", n=context_lines,
    )
    return ok({"diff": _clip_output("\n".join(diff))})


def text_count(
    text: Annotated[str, Field(description="待统计文本，UTF-8；上限 200000 字符")],
) -> ToolResult:
    """统计字符数、行数、非空白字符数、中日韩字符数与词元数。

    【何时使用】估算 token/字数、校验长度上限、写作字数统计、批处理量统计。
    【何时不用】需要按语言分词（英文词根、中文分词）请用专门分词工具。
    【输入口径】CJK 字符按单个字计；英文/数字按 [A-Za-z0-9_]+ 词元计；空文本 lines 记为 1。
    【输出结构】ok=true -> data={chars, lines, non_whitespace_chars, cjk_chars, word_tokens}（均为 int）；ok=false -> error.code ∈ {INVALID_INPUT, TOO_LARGE}。
    【限制】纯统计，不做语义分析；幂等。
    【示例】{"text": "你好abc\\n世界"} -> cjk_chars=4, lines=2
    """
    err = _check_input(text)
    if err:
        return err
    cjk = len(re.findall(r"[\u4e00-\u9fff]", text))
    words = len(re.findall(r"[A-Za-z0-9_]+|[\u4e00-\鿿]", text))
    return ok({
        "chars": len(text),
        "lines": text.count("\n") + (1 if text else 0),
        "non_whitespace_chars": len(re.sub(r"\s", "", text)),
        "cjk_chars": cjk,
        "word_tokens": words,
    })


def text_regex_replace(
    text: Annotated[str, Field(description="待处理文本；上限 200000 字符")],
    pattern: Annotated[str, Field(description="Python 正则表达式（re 语法）；支持分组引用如 \\1")],
    replacement: Annotated[str, Field(description="替换文本，可用 \\1 \\2 引用捕获组，\\g<name> 引用命名组")],
    count: Annotated[int, Field(ge=0, le=1000, description="最多替换次数，0 表示全部替换；默认 0")] = 0,
    flags: Annotated[str, Field(description="标志字符组合：i 忽略大小写、m 多行、s 点号跨行、x 宽松排版；默认空")] = "",
) -> ToolResult:
    """按正则查找并替换文本，替换前先校验模式。

    【何时使用】批量脱敏（手机号/邮箱）、抽取重排、模板化替换、日志清洗。
    【何时不用】只想查看匹配结果不要改内容请用 regex_test；需要语义改写请用写作类提示词。
    【输入口径】pattern 为 Python re 语法；replacement 中 \\1/\\g<name> 引用捕获组；flags 仅允许 i/m/s/x 组合。
    【输出结构】ok=true -> data={result: string, replacements: int, groups: object}；ok=false -> error.code ∈ {INVALID_INPUT(正则非法/flags 非法/分组不存在), TOO_LARGE}。
    【限制】不做跨行（除非加 s 标志）语义；输出上限 50000 字符；幂等取决于输入。
    【示例】{"text": "a1b2", "pattern": "(\\d)", "replacement": "<\\1>"} -> result="a<1>b<2>"
    """
    err = _check_input(text)
    if err:
        return err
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
        elif ch != " ":
            return fail(ErrCode.INVALID_INPUT, f"未知 flag: {ch}")
    try:
        rx = re.compile(pattern, fl)
    except re.error as e:
        return fail(ErrCode.INVALID_INPUT, f"正则编译失败: {e}", retryable=False)
    try:
        result, n = rx.subn(replacement, text, count=count if count > 0 else 0)
    except (re.error, IndexError) as e:
        return fail(ErrCode.INVALID_INPUT, f"替换失败（可能引用了不存在的分组）: {e}")
    groups: dict[str, str] = {}
    m = rx.search(text)
    if m:
        groups = {k: (v or "") for k, v in (m.groupdict() or {}).items()}
    return ok({"result": _clip_output(result), "replacements": n, "groups": groups})


def text_unique_sort(
    text: Annotated[str, Field(description="待处理文本，每行一个条目")],
    mode: Annotated[_Unique, Field(description="unique=去重且保持原序、dedupe=仅去重、sort=去重并排序；默认 unique")] = "unique",
    order: Annotated[Literal["asc", "desc"], Field(description="排序方向，mode=sort 时生效；默认 asc")] = "asc",
    numeric: Annotated[bool, Field(description="是否按数值大小排序（默认按字符串字典序）")] = False,
    case_sensitive: Annotated[bool, Field(description="去重与比较是否区分大小写；默认 false")] = False,
) -> ToolResult:
    """对多行文本去重与排序，返回清洗后的条目列表。

    【何时使用】整理日志/名单/关键词、去重后再统计或喂给其他工具、生成有序清单。
    【何时不用】需要保留重复计数请用 text_count；需要分组聚合请用 data_table_ops。
    【输入口径】按行拆分（\\n），逐行去除首尾空白，丢弃空行；numeric 排序时非数字项按 0 处理并排在数字前。
    【输出结构】ok=true -> data={items: string[], text: string（换行拼接）, removed: int, count: int}；ok=false -> error.code ∈ {INVALID_INPUT, TOO_LARGE}。
    【限制】纯字符串处理，不做语义去重；输出上限 50000 字符；幂等。
    【示例】{"text": "b\\na\\nb", "mode": "unique"} -> items=["b","a"], removed=1
    """
    err = _check_input(text)
    if err:
        return err
    lines = [ln.strip() for ln in text.splitlines()]
    lines = [ln for ln in lines if ln]
    total = len(lines)
    seen: set[str] = set()
    uniq: list[str] = []
    for ln in lines:
        key = ln if case_sensitive else ln.lower()
        if key in seen:
            continue
        seen.add(key)
        uniq.append(ln)
    removed = total - len(uniq)
    if mode == "sort":
        if numeric:
            def key(s: str) -> tuple[int, float, str]:
                try:
                    return (1, float(s), s)
                except ValueError:
                    return (0, 0.0, s)
            uniq.sort(key=key, reverse=(order == "desc"))
        else:
            uniq.sort(key=lambda s: (s if case_sensitive else s.lower()), reverse=(order == "desc"))
    capped = uniq[:5000]
    return ok({"items": capped, "text": _clip_output("\n".join(capped)), "removed": removed, "count": len(uniq)})


def text_case_convert(
    text: Annotated[str, Field(description="待转换文本")],
    target: Annotated[_Case, Field(description="目标风格：snake/camel/pascal/kebab/upper/lower；默认 snake")] = "snake",
) -> ToolResult:
    """在常见编程命名风格之间互转（snake/camel/pascal/kebab/大写/小写）。

    【何时使用】统一字段/变量命名风格；把接口字段转成代码标识符；生成表名或列名。
    【何时不用】只改英文大小写请用 target=upper/lower；中文命名本工具无意义。
    【输入口径】先按驼峰边界切词，再按非字母数字字符细分（连续大写缩写会拆出独立词，如 HTTPHeader -> http/header）；再按目标风格拼接。
    【输出结构】ok=true -> data={result: string, style: string, words: int}；ok=false -> error.code ∈ {INVALID_INPUT, UNSUPPORTED, TOO_LARGE}。
    【限制】仅处理 ASCII 字母数字；不处理中文/驼峰里的缩写语义（HTTP→http）；幂等。
    【示例】{"text": "userProfileName", "target": "snake"} -> result="user_profile_name"
    """
    err = _check_input(text)
    if err:
        return err
    spaced = re.sub(r"(?<=[a-z0-9])(?=[A-Z])", " ", text)
    spaced = re.sub(r"(?<=[A-Z])(?=[A-Z][a-z])", " ", spaced)
    words = [w for w in re.split(r"[^A-Za-z0-9]+", spaced) if w]
    if not words:
        return ok({"result": "", "style": target, "words": 0})
    lowered = [w.lower() for w in words]
    if target == "snake":
        result = "_".join(lowered)
    elif target == "kebab":
        result = "-".join(lowered)
    elif target == "camel":
        result = lowered[0] + "".join(w.capitalize() for w in lowered[1:])
    elif target == "pascal":
        result = "".join(w.capitalize() for w in lowered)
    elif target == "upper":
        result = text.upper()
    elif target == "lower":
        result = text.lower()
    else:
        return fail(ErrCode.UNSUPPORTED, f"不支持的 target: {target}")
    return ok({"result": result, "style": target, "words": len(words)})


def text_wrap(
    text: Annotated[str, Field(description="待换行文本")],
    width: Annotated[int, Field(ge=1, le=500, description="每行最大宽度（字符数）；默认 80")] = 80,
    break_long_words: Annotated[bool, Field(description="超长单词是否硬切；默认 true")] = True,
) -> ToolResult:
    """按指定宽度对文本换行，用于控制输出版面。

    【何时使用】生成固定宽度的日志/报表/ASCII 表格；把长段落排版成多行；邮件正文折行。
    【何时不用】需要按语义分段请用 text_split(mode=paragraph)；需要 Markdown 排版请用写作类提示词。
    【输入口径】width 以字符计，不考虑全角字符宽度；原文中的换行符会被视为硬换行并保留。
    【输出结构】ok=true -> data={text: string, lines: string[], line_count: int}；ok=false -> error.code ∈ {INVALID_INPUT, TOO_LARGE}。
    【限制】不做中英文混排宽度修正；幂等。
    【示例】{"text": "hello world", "width": 5} -> lines=["hello","world"]
    """
    err = _check_input(text)
    if err:
        return err
    import textwrap
    lines: list[str] = []
    for para in text.splitlines():
        if not para.strip():
            lines.append("")
            continue
        lines.extend(textwrap.wrap(para, width=width, break_long_words=break_long_words,
                                  break_on_hyphens=False) or [""])
    return ok({"text": _clip_output("\n".join(lines)), "lines": lines[:500], "line_count": len(lines)})


_REDACT_PATTERNS: dict[str, re.Pattern[str]] = {
    "phone": re.compile(r"(?<!\d)1[3-9]\d{9}(?!\d)"),
    "email": re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}"),
    "id_card": re.compile(r"(?<!\d)\d{17}[\dXx](?!\d)"),
    "bank_card": re.compile(r"(?<!\d)\d{16,19}(?!\d)"),
    "ipv4": re.compile(r"(?<!\d)(?:\d{1,3}\.){3}\d{1,3}(?!\d)"),
}


def text_redact(
    text: Annotated[str, Field(description="待脱敏文本")],
    types: Annotated[_RedactType, Field(description="脱敏类型：phone/email/id_card/bank_card/ipv4/all；默认 all")] = "all",
    mask: Annotated[str, Field(description="替换样式：full=整体替换为星号，keep=保留首尾各若干字符；默认 keep")] = "keep",
) -> ToolResult:
    """识别并遮蔽文本中的敏感信息（手机号、邮箱、身份证、银行卡、IPv4）。

    【何时使用】日志/工单/聊天记录外发前的脱敏；把含个人信息的文本贴进模型前清洗。
    【何时不用】需要判断信息真伪或做鉴权请用专用服务；复杂自定义规则本工具不支持。
    【输入口径】按正则模式匹配中国大陆手机号/身份证/银行卡、常见邮箱与 IPv4；mask=keep 时保留首 3 尾 2（邮箱保留首 1 尾 1）。
    【输出结构】ok=true -> data={redacted: string, counts: object}；ok=false -> error.code ∈ {INVALID_INPUT, TOO_LARGE}。
    【限制】正则规则是启发式，可能漏判（如座机号、境外证件）；不保证完全消除敏感信息；幂等。
    【示例】{"text": "联系 13800138000", "types": "phone"} -> redacted="联系 138******00"
    """
    err = _check_input(text)
    if err:
        return err
    if mask not in ("full", "keep"):
        return fail(ErrCode.INVALID_INPUT, "mask 仅支持 full 或 keep")
    keys = list(_REDACT_PATTERNS) if types == "all" else [types]
    out = text
    counts: dict[str, int] = {}
    for key in keys:
        pat = _REDACT_PATTERNS.get(key)
        if pat is None:
            return fail(ErrCode.UNSUPPORTED, f"不支持的脱敏类型: {types}")
        n = 0

        def _sub(m: re.Match[str]) -> str:
            nonlocal n
            n += 1
            s = m.group(0)
            if mask == "full":
                return "*" * len(s)
            keep_head, keep_tail = (1, 1) if "@" in s else (3, 2)
            if len(s) <= keep_head + keep_tail:
                return "*" * len(s)
            return s[:keep_head] + "*" * (len(s) - keep_head - keep_tail) + s[-keep_tail:]

        out = pat.sub(_sub, out)
        counts[key] = n
    return ok({"redacted": out, "counts": counts})


def text_similarity(
    text_a: Annotated[str, Field(description="文本 A")],
    text_b: Annotated[str, Field(description="文本 B")],
    ratio_scale: Annotated[Literal["0_1", "0_100"], Field(description="相似度刻度：0_1 或 0_100；默认 0_1")] = "0_1",
) -> ToolResult:
    """计算两段文本的相似度（基于 difflib 序列比率）。

    【何时使用】查重与近似匹配、去重前预筛、比对工单描述与已知问题、模板匹配评分。
    【何时不用】需要语义相似度（换词同义）请用向量检索；仅需看差异请用 text_diff。
    【输入口径】基于字符序列匹配，非分词非语义；ratio_scale=0_100 时结果放大 100 倍取整。
    【输出结构】ok=true -> data={similarity: float, ratio_scale: string}；ok=false -> error.code ∈ {INVALID_INPUT, TOO_LARGE}。
    【限制】文本越长越慢（O(n*m)）；不忽略大小写与空白差异；幂等。
    【示例】{"text_a": "hello", "text_b": "hallo"} -> similarity≈0.8
    """
    for t in (text_a, text_b):
        err = _check_input(t)
        if err:
            return err
    ratio = difflib.SequenceMatcher(None, text_a, text_b).ratio()
    value = ratio * 100 if ratio_scale == "0_100" else ratio
    return ok({"similarity": round(value, 4), "ratio_scale": ratio_scale})


def text_markdown_lint(
    text: Annotated[str, Field(description="待检查的 Markdown 文本")],
    check_links: Annotated[bool, Field(description="是否检查链接格式（http(s) 与裸域名）；默认 true")] = True,
) -> ToolResult:
    """检查 Markdown 结构问题：标题层级跳跃、缺 H1、空链接、表格列数不一致。

    【何时使用】提交文档前的格式自检、批量校验知识库条目、CI 中检查 README 结构。
    【何时不用】需要文风润色请用写作类提示词；本工具不校验代码块内部内容。
    【输入口径】按行解析；标题层级以 # 数量计；表格以含 | 的行判定并比较相邻行列数。
    【输出结构】ok=true -> data={issues: object[], issue_count: int, headings: int}；ok=false -> error.code ∈ {INVALID_INPUT, TOO_LARGE}。
    【限制】只做结构检查，不判断内容质量；代码块内内容不解析；幂等。
    【示例】{"text": "## A\\n### B"} -> issues 含标题层级跳跃
    """
    err = _check_input(text)
    if err:
        return err
    issues: list[dict] = []
    in_code = False
    prev_level = 0
    prev_table_cols: int | None = None
    headings = 0
    lines = text.splitlines()
    for i, line in enumerate(lines, 1):
        if line.strip().startswith("```"):
            in_code = not in_code
            continue
        if in_code:
            continue
        stripped = line.strip()
        if stripped.startswith("#"):
            level = len(stripped) - len(stripped.lstrip("#"))
            if level > 6:
                issues.append({"line": i, "type": "heading_level", "message": "标题层级超过 6 级"})
            headings += 1
            if prev_level == 0 and level != 1:
                issues.append({"line": i, "type": "missing_h1", "message": "文档缺少一级标题"})
            elif prev_level and level > prev_level + 1:
                issues.append({"line": i, "type": "heading_jump",
                               "message": f"标题层级从 H{prev_level} 跳到 H{level}"})
            prev_level = level
        if check_links:
            for m in re.finditer(r"\[[^\]]*\]\(([^)]*)\)", stripped):
                target = m.group(1).strip()
                if not target:
                    issues.append({"line": i, "type": "empty_link", "message": "链接目标为空"})
        if "|" in stripped and stripped.count("|") >= 2:
            cols = stripped.strip("|").count("|") + 1
            if prev_table_cols is not None and cols != prev_table_cols:
                issues.append({"line": i, "type": "table_columns",
                               "message": f"表格列数不一致（{prev_table_cols} -> {cols}）"})
            prev_table_cols = cols
        elif not stripped.startswith("|"):
            prev_table_cols = None
    return ok({"issues": issues, "issue_count": len(issues), "headings": headings})
