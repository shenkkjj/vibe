# 协议 CLI（版本 1）

> **何时读：**已启用 `.vibe-flow`，需要查 `harness.py` / `workflow.py` / `continuity.py` / `task_packet.py` 的命令、参数、输出与退出码时。
> **何时不读：**只需查 JSON 字段（见 [protocol-schema](protocol-schema.md)）、只需断点/异常恢复语义（见 [protocol-recovery](protocol-recovery.md)）、或尚未也不打算初始化机器账本时。
>
> 总索引：[protocol.md](protocol.md)。脚本需要 Python 3.10+，仅用标准库；不运行项目命令、不调用模型、不证明身份。入口总览也可先看 [engine](engine.md)。

## 运行约定

- **命令形态：**`python <VIBE_ROOT>/scripts/<脚本>.py [--project <PROJECT_ROOT>] <命令>`。四个脚本的 `--project` 均默认当前工作目录 `.`；`<VIBE_ROOT>` 是本技能的实际安装目录，`<PROJECT_ROOT>` 是当前项目根；路径含空格时加引号。Windows 上 `python3` 可能只是应用商店的占位程序，改用 `python` 或 `py -3`。
- **输出：**每次调用向 stdout 打印一个 JSON 文档，编码固定为 UTF-8，与控制台代码页无关；读取方按 UTF-8 解码。Windows PowerShell 5.1 用管道或变量接收输出前，先执行 `[Console]::OutputEncoding = [System.Text.Encoding]::UTF8`，否则中文会乱码。
- **退出码：**0=成功；2=待办、缺证或门槛不满足；3=协议、文件、摘要或路径错误；4=revision 或项目并发冲突。参数写错时 argparse 在 stderr 报告用法，同样退出 2，此时 stdout 没有 JSON。

## harness.py

六阶段入口：先核对断点，再把完整门槛交给 `workflow.py`；它不保存状态，也不放行任何门槛。接续、检查和推进用它，登记、快照和诊断用 `workflow.py`。

- `status`：只读，合并 `continuity.py show` 与 `workflow.py status`。顶层 `next_skill` 已换成六阶段名，`scope:"full"` 表示全量复核；`workflow` 与 `continuity` 两个键保留原始输出，其中的 `next_skill` 仍是旧名。
- `check --task T1` 或 `check --delivery`：预检通过后执行 `workflow.py` 的同名检查，只读。
- `advance --task T1 --expect-revision N` 或 `advance --delivery --expect-revision N`：预检通过后交给 `workflow.py` 推进；写入前在同一把锁内再核一次断点与文档，期间有变化按冲突退出 4。

**预检：**三个命令都先读断点。`continuity.py show` 报告未就绪（例如 checkpoint 缺失、`read_first` 引用的文件已变），或 checkpoint 的 `read_first` 没有列全 `docs/PRD.md`、`docs/DESIGN.md`、`docs/PLAN.md`、`docs/STATUS.md`、`AGENTS.md`、`README.md` 时，返回 `error:"continuity_not_ready"` 并退出 2，`missing` 逐条列出缺口。这六个路径写死在脚本里，不读 AGENTS.md 中的路径映射。grill、design 阶段后面的文档还不存在，出现这类缺口属于正常，`status` 此时仍会给出 `next_skill`；不要为了消除提示建空文件。

| `workflow.py` 输出与 `state.json` 中的 `next_skill` | 六阶段 |
|---|---|
| `vibe-interview` | grill |
| `vibe-design` | design |
| `vibe-plan` | plan |
| `vibe-build` | build |
| `vibe-review` | review |
| `vibe-verify` | review 全量复核（`scope:"full"`） |

旧名是兼容字段，不是 skill 路径。checkpoint 的 `stage` 同理：`requirements` 对应 grill，`verify` 对应 review 全量复核，其余同名。

## workflow.py

底层内核：登记、快照、诊断和门槛检查都在这里。

- init：状态不存在时初始化；已有项目先盘点。拒绝重置已有状态。
- snapshot：只读返回 {ok,context,files,policy,diagnostics,pending_attempts,gate_eligible}；context={source,requirements,design,plan} 为四摘要。未登记合同为 null，未知或损坏输入如实进入 diagnostics；ok=true 只表示取得快照，不代表门槛通过。用于异常恢复时尤其要核对 gate_eligible=false 与诊断，不得拿 null/假值补齐验收。
- status：只读返回 {ok,revision?,next_skill,reason,missing,task_id?,inspection_required?}。task_id 是按计划顺序找到的首个建议任务，不是独占锁或完整就绪队列；脚本不创建并行执行者。当前交付完成时 next_skill=null；现场待核验时也可能为 null，但 ok=false、inspection_required=true。这里的 `next_skill` 是旧名（如 `vibe-interview`），按 [harness.py 的对照表](#harnesspy)换成六阶段名。
- diagnose：只读列出可发现的协议、摘要、未登记原文问题与 pending_attempts，附当前 status；有诊断时 gate_eligible=false。结构已损坏到无法解析的 state 仍报错，不覆盖。
- impact：只读解释当前确认、任务历史与交付回执为何仍有效或失效；需要可读的三合同。它不是预测所有产品影响，也不会更改范围、跳过审核或写通过。
- register --manifest .vibe-flow/registrations/M1.json --expect-revision N：按 [原子登记规范](protocol-recovery.md#原子登记与异常审核恢复) 原子登记，计算引用摘要并保存历史；manifest 字段见 [protocol-schema](protocol-schema.md#登记-manifest-字段)。
- check --task T1 或 check --delivery：只读检查。成功 {ok:true,scope,gate,revision}，不会写通过。
- advance --task T1 --expect-revision N 或 advance --delivery --expect-revision N：重新检查后原子记录回执并增加 revision。

退出码见[运行约定](#运行约定)。`status` 仅在交付完成时退出 0；它返回 2 表示还有待办，不等于工具故障。脚本只报告，不执行修复。

## continuity.py

[每一步接续](continuity.md) 使用独立 `continuity.py` 管理 `.vibe-flow/working/checkpoint.json`；原 state 协议版本不变。

- `save --input <项目相对JSON> --expect-revision N`：原子保存当前事实。
- `show`：只读报告断点、原始文件变化、实际工作流状态及待处理清理。
- `discard --path <明确文件> --reason <原因> --expect-revision N`：仅清理 working/drafts 中无永久引用的生成草稿。

N 是 checkpoint 自身 revision，和 state.revision 独立；两种写入共用 state.lock，不能并发覆盖。清理先持久化意图，中断后保持待处理，重试须使用 show 返回的当前版本。工作区内容是可修改的当前材料，不能作为永久 ref，正式定稿后另存 working 外的新版本再登记。

输入字段见 [checkpoint 模板](../templates/checkpoint.json)：stage 为 requirements/design/plan/build/verify；step/summary/next_action 非空；read_first 是实际存在的项目相对文件数组；open_questions 为尚未解决的问题数组，waiting_for 为 none/user/resource；可选 task_id、decisions、completed。摘要和步骤不是通过证据，不能覆盖正式路由或原始结果。连续性工具不会运行项目命令、认证会话身份、清除活动操作或修改任何通过记录。

断点恢复与草稿保全语义见 [protocol-recovery](protocol-recovery.md#阶段内接续与草稿) 与 [continuity](continuity.md)。

## task_packet.py

`prepare --task T1 --output .vibe-flow/handoffs/T1-v1.json` 从当前记录生成新且不可覆盖的开工包；`validate --packet .vibe-flow/handoffs/T1-v1.json` 在派工或恢复时重核。输出 JSON 与有效性结果；退出码 0 表示该检查成功，2 表示未就绪/过期，3 表示输入损坏或不合法，4 表示并发变化（如实际检测到）。两者不运行项目命令、不修改状态、不申请权限、不创建 reviewer；`readiness: file_level_only` 不替代真实环境检查或正式通过。

prepare 要求有效确认、前置历史通过、设计检查、项目规范及执行说明。task.execution={scope:[项目相对文件/目录],prerequisites:[条件字符串],checks:[{acceptance:[id],action,expected,failure_signal}]}；scope 非空、路径安全且明确，prerequisites 可空，checks 非空、编号只引用该任务验收且完整覆盖。outcome/run 也须真实非空。此字段由任务包工具校验，旧 workflow 合同继续可读；开始新派工前补齐实际内容并另存当前计划，不伪造旧任务历史。

包包含当前项目身份、四摘要、任务对象与原始资料入口。校验重新读取当前现场，不信包里的就绪布尔；过期包需重建，普通 revision 增长不单独构成内容过期。主 Agent 通过已有操作记录关联包路径；不将它当第二份状态或正式验收。原始资料不可被包内文字覆盖，已通过任务也无需再生成包重复开发。prepare 仍要求现行全局活动门槛满足，小批次派工先备齐/核验各包再登记操作。validate 可在已登记操作期间只读核查原包，显式返回 active_operations 与 dispatch_ready=false，并继续核对其他门槛；不能据此清活动项、自动开新任务或绕过 check/advance。
