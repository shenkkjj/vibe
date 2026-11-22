# 独立审查派发与交接模板

交接是**原始输入索引**，不是实现者的自夸总结。分两档使用：
- **普通纯文档项目（无 `.vibe-flow`）**：直接用第 1 节极简包派给只读子 Agent（首选）或交给新开会话。
- **已启用机器账本的项目（有 `.vibe-flow`）**：补齐第 2 节协议补充项，输出符合 `review.json` schema 的报告。

---

## 1. 极简只读审查派发包（可直接喂给 Subagent 或新会话）

```markdown
你是独立只读代码与产品审查员（不得修改源码、合同或状态文件，只输出审查报告）。

### 会话身份核对（硬门槛）
- 实现者 `author_session_id`：<填入当前主会话真实 ID 或标识>
- 你的 `session_id`：<由新会话/子 Agent 填入自身真实 ID；若与 author_session_id 相同或继承了实现上下文，必须直接判定 pending_review / blocked，禁止签 pass>

### 审查范围与候选
- 项目根目录：`<PROJECT_ROOT 绝对路径>`
- 本次范围：`<task T1 | full delivery>`，候选版本（commit 或哈希）：`<hash>`
- 报告独占写入路径：`<docs/reviews/review-T1-r1.md>`（若只读受限无法落盘，原样返回完整 Markdown 由主 Agent 原字节保存）

### 必读原始材料（请亲自读取原件，勿采信任何口头转述）
1. 项目规范与已确认基准：`AGENTS.md`、`docs/PRD.md`、`docs/DESIGN.md`（及原型 `<docs/design/index.html | 无>`）、`docs/PLAN.md` 中 `<T1 | 全部>` 范围
2. 代码与变更：`<git diff <base>..<head> 或本次涉及文件列表>`
3. 原始自检与运行证据：`<docs/evidence/... 日志/截图路径>`
4. 历史未关闭 finding（复验时填）：`<无 | 上次报告路径与 finding ID>`

复杂 finding 的分级与回流规则见 `<VIBE_ROOT>/references/review.md`。

### 执行与输出要求
1. 核对候选源码与上述哈希一致，必要时运行只读检查命令验证真实行为。
2. 逐项核查并记录证据，五项通过才能签 `pass`。

   - [ ] 对照已确认的 PRD、DESIGN 和任务卡，核对承诺均已实现、验收条件与原件一致。
   - [ ] 实际操作关键路径，确认按钮、状态和结果反映真实行为。
   - [ ] 验证适用的空数据、失败、权限和数据边界，记录观察到的结果。
   - [ ] 核查本范围内的越权、凭据、输入与隐私风险，缺证项写入报告。
   - [ ] 用提交号或哈希核对报告、日志和截图指向同一候选。

3. 输出结论（`pass` / `fail` / `pending_review`），并填写双方会话 ID；每条问题写清「违反项 + 文件行号/复现证据 + 影响与级别（blocker/suggestion）+ 修复方向 + 应回流层级（build/plan/design/grill）」。未验明项如实标缺证，不凑数也不放水。
```

---

## 2. 已启用 `.vibe-flow` 机器账本时的补充索引

启用机器账本时，除第 1 节路径外，还须向新 reviewer 提供以下不可变协议输入（完整规则见 `VIBE_ROOT/references/review.md`、`protocol.md`、`compatibility.md`）：

- **快照与上下文四摘要**：`workflow.py snapshot` 输出路径、ref 及 `context={source, requirements, design, plan}`。
- **不可变合同与源码副本 ref**：`requirements / design / plan` 三合同与用户确认原文 ref、任务卡与附件 ref、与 live 源码摘要一致的版本化源码副本（持久 `inputs` 绑定不可变副本，不绑定可变 `state.json` 或后续会改动的 live 文件）。
- **设计对照与宿主证据**：本 scope 的 `design_checks` 列表与对照报告（[design-comparison.md](design-comparison.md)），以及 `self_check` / `final_check` / 每个承诺宿主 `host_run` 的原始记录。
- **异常审核恢复（仅存在 pending `review_attempts` 时）**：附上无效尝试完整原文 ref 与 `attempt_id`；新报告须绑定当前 `context`、同 scope 最新完整证据，并以 `attempt_resolutions:[{attempt_id,reason,evidence:[ref]}]` 说明重验依据（合法 `fail/blocked` 走正常 `resolutions` 复验，不得当无效尝试忽略）。
- **返回后登记**：主 Agent 保存创建回执、预检与独占报告原文（JSON 字段见 `review.json`），写唯一 id 的 manifest，经 `workflow.py --project <PROJECT_ROOT> register --manifest <JSON> --expect-revision N` 登记 `reviews`（无效原文用 `review_attempts`，恢复后配 `attempt_dispositions`）。不改写 reviewer 原文或手改 `state.json`。
