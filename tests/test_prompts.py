"""提示词资产门禁：模板 v2 结构、域覆盖、渲染与参数校验。"""

from __future__ import annotations

import re

import pytest

from custommcp.prompts import DOMAINS, PromptLintError, _lint, load_prompts, render_prompt


@pytest.fixture(scope="module")
def prompts():
    return load_prompts()


def test_prompt_count_at_least_45(prompts):
    assert len(prompts) >= 45, f"提示词不足 45 条：当前 {len(prompts)}"


def test_every_domain_has_prompts(prompts):
    domains = {p.name.split("/", 1)[0] for p in prompts}
    assert set(DOMAINS) == domains, f"域覆盖不全，缺少: {set(DOMAINS) - domains}"


def test_prompt_names_are_versioned(prompts):
    for p in prompts:
        assert re.fullmatch(r"[a-z0-9][a-z0-9-]*/[a-z0-9][a-z0-9-]*/v\d+", p.name), p.name


def test_prompt_has_role_contract_and_do_not(prompts):
    for p in prompts:
        assert p.role.strip(), f"{p.name} 缺少 role"
        assert p.output_contract.strip(), f"{p.name} 缺少 output_contract"
        assert isinstance(p.do_not, list), f"{p.name} 缺少 do_not 列表"


def test_prompt_arguments_have_description(prompts):
    for p in prompts:
        for a in p.arguments:
            assert a.description.strip(), f"{p.name}.{a.name} 缺少 description"


def test_render_includes_role_contract_and_do_not(prompts):
    p = next(x for x in prompts if x.name == "writing/summary/v2")
    out = render_prompt(p, text="一段很长的文本")
    assert out.startswith("【角色】")
    assert "【输出要求】" in out
    assert "【禁止事项】" in out
    assert "一段很长的文本" in out


def test_render_replaces_all_arguments(prompts):
    p = next(x for x in prompts if x.name == "writing/polish/v2")
    out = render_prompt(p, text="原文", tone="亲切")
    assert "{{text}}" not in out and "{{tone}}" not in out
    assert "原文" in out and "亲切" in out


def test_render_missing_required_raises(prompts):
    p = next(x for x in prompts if x.name == "writing/summary/v2")
    with pytest.raises(ValueError):
        render_prompt(p, text="")


def test_lint_rejects_missing_role(prompts):
    p = next(x for x in prompts if x.name == "writing/summary/v2")
    broken = type(p)(name=p.name, description=p.description, role="", template=p.template,
                     output_contract=p.output_contract)
    with pytest.raises(PromptLintError):
        _lint(broken)


def test_lint_rejects_unknown_domain(prompts):
    p = next(x for x in prompts if x.name == "writing/summary/v2")
    broken = type(p)(name="nosuch/prompt/v1", description=p.description, role=p.role,
                     template=p.template, output_contract=p.output_contract)
    with pytest.raises(PromptLintError):
        _lint(broken)


def test_lint_rejects_undeclared_variable(prompts):
    p = next(x for x in prompts if x.name == "writing/summary/v2")
    broken = type(p)(name=p.name, description=p.description, role=p.role,
                     template=p.template + "{{unknown}}", output_contract=p.output_contract)
    with pytest.raises(PromptLintError):
        _lint(broken)
