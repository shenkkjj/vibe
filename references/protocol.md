# Vibe 文件协议（版本 1）

> **何时读：**项目已启用或正在接入 `.vibe-flow`；需要 JSON 字段、CLI、register/advance 或断点恢复规范时——先看本索引，再只打开下方对应分册。
> **何时不读：**默认 docs 流程、尚未也不打算初始化机器账本时。

本页仅在项目已启用或正在接入 [机器工具](engine.md) 时读取和执行；默认文档流程无需初始化本协议。已有 `.vibe-flow/state.json` 必须保持其门槛与历史，不得用文档标记绕过。

协议是已启用项目的底层账本。`requirements/design/plan/build/verify` 五个 stage 值为兼容字段，不能删改；用户入口分别由 `grill/design/plan/build/review` 承担，`review` 同时负责 `verify` 的完整交付复核。`next_skill` 是主控导航提示，不是新的技能名或额外审批。

脚本需要 Python 3.10+，仅用标准库；不运行项目命令、不调用模型、不证明身份。字段与命令规范已拆到下列分册；模板占位值不是有效证据。项目 JSON 使用 UTF-8（可带 BOM），拒绝重复键。

## 分册

| 分册 | 何时读 | 何时不读 |
|---|---|---|
| [protocol-schema.md](protocol-schema.md) | 查 state/合同/证据/审核/manifest 字段与约束 | 只跑命令或只做恢复 |
| [protocol-cli.md](protocol-cli.md) | 查 workflow / continuity / task_packet 命令与退出码 | 只查字段定义或恢复语义 |
| [protocol-recovery.md](protocol-recovery.md) | 断点草稿、原子登记、无效审核 attempt、交付路由 | 只查字段或 CLI 语法 |

旧链接指向本页的入口仍有效：先读索引，再按需加载分册，避免一次灌入整份协议。

**确认与试做（短）：**前三确认支持整版或增量（增量须变更清单 + 原合同 sha）；试做不得 register 为已确认合同、不得 advance——细则见 [engine](engine.md#试做与账本)。同会话自签（`session_id == author_session_id`）不得当作有效通过——见 [protocol-schema](protocol-schema.md#审核与-finding)。
