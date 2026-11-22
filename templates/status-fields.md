# STATUS 骨架与字段

直接复制第 1–3 节建 `docs/STATUS.md`，按事实替换尖括号项并删掉不适用注释（无须为此启用机器账本）。

## 1. 状态与模式

- `stage`: `<grill | design | plan | build | review | release>`
- `step`: `<当前具体步骤或开发阶段 ID，如 T1>`
- `work_mode`: `formal`
- `pace`: `standard`
- `pending_review`: `false`
- `next_action`: `<下一项具体可执行动作，不写泛话>`

<!-- work_mode 为 trial / trial_writeback 时保留并填写下三行，formal 时可删： -->
- `trial_scope`: `<试做允许改动的文件/目录>`
- `hard_constraints`: `<不得破坏的已确认约束：目标/宿主/隐私/费用等>`
- `writeback_condition`: `<试做结束后回写哪条 PRD/DESIGN/PLAN>`

<!-- 使用增量确认时保留下两行： -->
- `confirmed_base`: `<沿用的已确认版本与日期>`
- `delta`: `<本次增量改动摘要与受影响 ID>`

## 2. 已确认基准与待决项

- 已确认基准：PRD `<未确认 | 版本 + 日期>`｜DESIGN `<未确认 | 版本 + 日期>`｜PLAN `<未确认 | 版本 + 日期>`
- 待用户决定 / 原问题：`<无 | 列出已发出等待答复的原问题>`
- 活动操作 / 证据与报告入口：`<无 | 进程、最新 docs/evidence/*、docs/reviews/*>`

## 3. 文档同步（`docs_sync`）

- 版本与范围：`<PRD/DESIGN/PLAN 当前版本；覆盖的 R-ID / 阶段 ID>`
- 未同步项：`<无 | 具体未同步文件与原因>`
- 更新时间：`<YYYY-MM-DD HH:mm>`

---

### 字段速查

| 字段 | 取值与规则 |
|---|---|
| `stage` | 六阶段名：`grill` / `design` / `plan` / `build` / `review` / `release`（勿填机器兼容名 `requirements`/`verify`） |
| `work_mode` | `formal`（默认）/ `trial`（窄范围试做）/ `trial_writeback`（试做结束待回写确认） |
| `pace` | `standard`（默认：三次分开确认 + 每开发阶段独立审查）/ `lite`（仅限单人 1–3 个开发阶段的小工具且用户同意：允许合卷一次确认 + 开发期自检推进、交付前做 1 次独立全量审查；涉及支付/敏感权限/多端发布禁用） |
| `trial_scope` / `hard_constraints` / `writeback_condition` | 进入 `trial` 前必填；`trial` 期间只改 `trial_scope` 内文件，不得宣称阶段通过或执行 `advance` |
| `confirmed_base` / `delta` | 增量确认时记录沿用基线版本与本次变更摘要 |
| `pending_review` | 无法取得独立审查会话或审查未过时标 `true`，并附上报告或交接入口 |
| `docs_sync` | 阶段或迭代收尾必填：核对 PRD→DESIGN→PLAN→实现与证据一致后再更新 |
| `next_action` | 新会话接手后第一件具体动作 |

主控试做轨 / 确认门禁 / [continuity 最小接续](../references/continuity.md#最小接续记录) 共用本模板。
