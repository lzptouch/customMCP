"""提示词模板资产：YAML 定义、加载校验、动态注册为 MCP prompt。

YAML 格式（每文件可含多条，模板 v2 schema）：

    - name: writing/summary/v2
      description: 三点式摘要：结论先行，提炼关键信息与行动项
      role: 资深编辑（擅长把复杂内容压缩成三句话）
      tags: [writing, summary]
      arguments:
        - name: text
          description: 待总结文本
          required: true
      template: |
        请对以下文本做三点式总结……
        文本：{{text}}
      output_contract: |
        1. 一句话结论；2. 三个关键要点（每点 ≤30 字）；3. 行动项列表。
      do_not:
        - 不得添加原文中不存在的信息

模板内 {{参数名}} 在 prompts/get 时替换；role / output_contract / do_not 会自动拼进最终提示词，
保证「角色 - 任务 - 输出结构 - 禁止项」四要素齐全。
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

import yaml

TEMPLATE_DIR = Path(__file__).parent / "templates"

_VAR_RE = re.compile(r"\{\{\s*([a-zA-Z_][a-zA-Z0-9_]*)\s*\}\}")
_NAME_RE = re.compile(r"^[a-z0-9][a-z0-9-]*/[a-z0-9][a-z0-9-]*/v\d+$")

_MAX_ARG_CHARS = 20_000
_MAX_TEMPLATE_CHARS = 4_000
_MAX_DESCRIPTION_CHARS = 120

# 受控的场景域（模板名前缀）
DOMAINS = [
    "writing", "translate", "engineering", "planning", "interview", "support",
    "data-analysis", "ops", "sales", "hr", "legal-risk", "edu",
]


@dataclass
class PromptArg:
    name: str
    description: str = ""
    required: bool = True


@dataclass
class PromptTemplate:
    name: str
    description: str
    role: str = ""
    tags: list[str] = field(default_factory=list)
    arguments: list[PromptArg] = field(default_factory=list)
    template: str = ""
    output_contract: str = ""
    do_not: list[str] = field(default_factory=list)


class PromptLintError(Exception):
    pass


def _lint(p: PromptTemplate) -> None:
    if not _NAME_RE.match(p.name):
        raise PromptLintError(
            f"prompt 命名不规范（应为 域/名/vN，域 ∈ {', '.join(DOMAINS)}）: {p.name!r}"
        )
    domain = p.name.split("/", 1)[0]
    if domain not in DOMAINS:
        raise PromptLintError(f"prompt 域不在白名单内: {domain!r}（允许: {', '.join(DOMAINS)}）")
    if not p.description.strip():
        raise PromptLintError(f"{p.name}: description 不能为空")
    if len(p.description) > _MAX_DESCRIPTION_CHARS:
        raise PromptLintError(f"{p.name}: description 超过 {_MAX_DESCRIPTION_CHARS} 字符")
    if not p.role.strip():
        raise PromptLintError(f"{p.name}: 缺少 role（角色设定）")
    if not p.output_contract.strip():
        raise PromptLintError(f"{p.name}: 缺少 output_contract（输出结构约定）")
    if len(p.template) > _MAX_TEMPLATE_CHARS:
        raise PromptLintError(f"{p.name}: template 超过 {_MAX_TEMPLATE_CHARS} 字符")
    if not p.template.strip():
        raise PromptLintError(f"{p.name}: template 为空")
    seen = set()
    for a in p.arguments:
        if a.name in seen:
            raise PromptLintError(f"{p.name}: 参数重名 {a.name}")
        seen.add(a.name)
        if not a.description.strip():
            raise PromptLintError(f"{p.name}: 参数 {a.name} 缺少 description")
    undeclared = set(_VAR_RE.findall(p.template)) - seen
    if undeclared:
        raise PromptLintError(f"{p.name}: 模板引用了未声明参数 {sorted(undeclared)}")
    unused = seen - set(_VAR_RE.findall(p.template))
    if unused:
        raise PromptLintError(f"{p.name}: 参数未在模板中使用 {sorted(unused)}")


def load_prompts(template_dir: Path = TEMPLATE_DIR) -> list[PromptTemplate]:
    """加载并校验全部 YAML 模板；命名冲突或 lint 失败抛 PromptLintError。"""
    prompts: list[PromptTemplate] = []
    for path in sorted(template_dir.glob("*.yaml")):
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
        if not isinstance(data, list):
            raise PromptLintError(f"{path.name}: 顶层必须是列表")
        for item in data:
            args = [PromptArg(**a) for a in item.get("arguments", [])]
            p = PromptTemplate(
                name=item["name"],
                description=item.get("description", ""),
                role=item.get("role", ""),
                tags=list(item.get("tags", [])),
                arguments=args,
                template=item.get("template", ""),
                output_contract=item.get("output_contract", ""),
                do_not=list(item.get("do_not", [])),
            )
            _lint(p)
            prompts.append(p)
    names = [p.name for p in prompts]
    dup = {n for n in names if names.count(n) > 1}
    if dup:
        raise PromptLintError(f"prompt 命名冲突: {sorted(dup)}")
    return prompts


def _compose(p: PromptTemplate) -> str:
    """把 role / template / output_contract / do_not 组合为最终提示词。"""
    parts = [f"【角色】{p.role.strip()}", p.template.strip()]
    if p.output_contract.strip():
        parts.append("【输出要求】\n" + p.output_contract.strip())
    if p.do_not:
        items = "\n".join(f"- {x}" for x in p.do_not)
        parts.append("【禁止事项】\n" + items)
    return "\n\n".join(parts)


def render_prompt(p: PromptTemplate, **kwargs: str) -> str:
    """替换 {{参数}}；必填缺失或超长抛 ValueError。"""
    out = _compose(p)
    for a in p.arguments:
        value = kwargs.get(a.name)
        if value is None or value == "":
            if a.required:
                raise ValueError(f"缺少必填参数: {a.name}")
            value = ""
        if len(value) > _MAX_ARG_CHARS:
            raise ValueError(f"参数 {a.name} 超过 {_MAX_ARG_CHARS} 字符上限")
        out = out.replace("{{" + a.name + "}}", value)
        out = re.sub(r"\{\{\s*" + re.escape(a.name) + r"\s*\}\}", value, out)
    return out.strip()
