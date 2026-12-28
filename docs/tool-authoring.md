# 工具与提示词编写规范

新增工具或提示词时按本文执行，`tests/test_tool_contracts.py` 与 `tests/test_prompts.py` 会强制校验。

## 1. 工具描述：7 段式契约

工具函数的 docstring **整体**就是 MCP 工具描述（SDK 取 `description or fn.__doc__`），必须自包含，固定包含以下段落：

```
<一句话用途：动词开头>

【何时使用】<2-4 个具体触发场景>
【何时不用】<何时改用哪个具体工具；没有替代就写「无」>
【输入口径】<单位/时区/编码/格式/精度约定>
【输出结构】<ok=true 时 data 的关键字段；ok=false 时 error.code 列表与含义>
【限制】<字符上限/条数上限/默认行为/幂等性>
【示例】<一行最小调用示例>
```

硬性约束（由 lint 强制）：

- 长度 250–1600 字符；
- 禁止出现 `Args:` / `Returns:`（参数说明一律进 schema）；
- 必须包含上述 6 个标记；
- 只描述**已实现**的行为，禁止承诺未实现能力。

## 2. 参数契约

```python
from typing import Annotated, Literal
from pydantic import Field

def my_tool(
    mode: Annotated[Literal["a", "b"], Field(description="模式：a=甲、b=乙；默认 a")] = "a",
    size: Annotated[int, Field(ge=1, le=1000, description="上限 1000；默认 100")] = 100,
) -> ToolResult:
```

- 每个参数都要有 `description`（含义 + 单位/格式 + 默认值 + 边界）；
- 封闭取值集合用 `Literal[...]`（schema 会自动出现 `enum`）；开放取值保持 `str` 并在描述里列明允许值；
- 数值参数给 `ge` / `le`；
- 有默认值的参数必须带默认值（保持向后兼容）。

## 3. 输出契约

```python
from ..schemas import ToolResult

def my_tool(...) -> ToolResult:
    return ok({"field": value})
```

- 返回注解必须是**非泛型** `ToolResult`（`schemas.py`），SDK 才会发布 `outputSchema`；
- 用 `ok()` / `fail()` 构造返回值，不要自己拼 dict；
- `data` 的字段名一旦发布就是对外契约，修改需同步升级版本与文档。

## 4. 错误处理

- 业务错误不抛异常，返回 `fail(code, message, retryable)`；
- 错误码语义见 `docs/error-codes.md`；
- 新增错误码前先确认现有 5 个不能表达该情形。

## 5. 提示词模板 v2

```yaml
- name: engineering/code-review/v2
  description: 一句话说明（≤120 字符）
  role: 角色设定（模型扮演谁）
  tags: [engineering, review]
  arguments:
    - name: code
      description: 参数说明
      required: true
  template: |
    任务正文，使用 {{code}}
  output_contract: |
    输出必须满足的结构与粒度
  do_not:
    - 禁止事项（至少一条）
```

- 命名：`域/名/vN`，域必须在 `prompts.py::DOMAINS` 的 12 个受控域内；
- `role` / `output_contract` 必填；`do_not` 至少一条；
- 模板内 `{{参数}}` 必须与 `arguments` 一一对应（多一个或少一个都会 lint 失败）；
- 渲染时 `role`、`output_contract`、`do_not` 会自动拼进最终提示词，模型会同时看到「角色-任务-输出-禁止」四要素。

## 6. 注册与文档

新增工具后在 `server.py::TOOLS` 注册，格式 `(函数, 权限标签, 中文标题)`：

- 权限标签 `read`=只读幂等、`write`=沙箱内写（覆盖/追加）、`external`=出网；
- 中文标题会作为 `annotations.title` 展示给用户；
- 同时更新 `README.md` 的工具表与 `docs/tool-prompt-supplement-plan.md` 的覆盖矩阵。

## 7. 提交前自检

```bash
uv run pytest -q                 # 契约 lint + 行为单测
uv run python scripts/dump_tools.py > /tmp/tools.json   # 查看描述快照
```
