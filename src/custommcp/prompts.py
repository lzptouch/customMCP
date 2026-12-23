"""提示词模板资产：YAML 定义、加载校验、动态注册为 MCP prompt。

YAML 格式（每文件可含多条）：

    - name: writing/summary/v1
      description: 一句话说明（出现在 prompts/list）
      arguments:
        - name: text
          description: 待总结文本
          required: true
      template: |
        请对以下文本做三点式总结...
        文本：{{text}}

模板内 {{参数名}} 在 prompts/get 时替换。
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

import yaml

TEMPLATE_DIR = Path(__file__).parent / "templates"

_VAR_RE = re.compile(r"\{\{\s*([a-zA-Z_][a-zA-Z0-9_]*)\s*\}\}")

_MAX_ARG_CHARS = 20_000


@dataclass
class PromptArg:
    name: str
    description: str = ""
    required: bool = True


@dataclass
class PromptTemplate:
    name: str
    description: str
    arguments: list[PromptArg] = field(default_factory=list)
    template: str = ""


class PromptLintError(Exception):
    pass


def _lint(p: PromptTemplate) -> None:
    if not re.fullmatch(r"[a-z0-9][a-z0-9_/-]*(v\d+)?", p.name):
        raise PromptLintError(f"prompt 命名不规范（小写字母/数字/斜杠/下划线，结尾可带版本）: {p.name!r}")
    seen = set()
    for a in p.arguments:
        if a.name in seen:
            raise PromptLintError(f"{p.name}: 参数重名 {a.name}")
        seen.add(a.name)
    if not p.template.strip():
        raise PromptLintError(f"{p.name}: template 为空")
    undeclared = set(_VAR_RE.findall(p.template)) - seen
    if undeclared:
        raise PromptLintError(f"{p.name}: 模板引用了未声明参数 {sorted(undeclared)}")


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
                arguments=args,
                template=item.get("template", ""),
            )
            _lint(p)
            prompts.append(p)
    names = [p.name for p in prompts]
    dup = {n for n in names if names.count(n) > 1}
    if dup:
        raise PromptLintError(f"prompt 命名冲突: {sorted(dup)}")
    return prompts


def render_prompt(p: PromptTemplate, **kwargs: str) -> str:
    """替换 {{参数}}；必填缺失或超长抛 ValueError。"""
    out = p.template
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
