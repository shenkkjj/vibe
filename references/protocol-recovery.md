# 协议恢复与接续（版本 1）

> **何时读：**已启用 `.vibe-flow`，需要阶段内断点、草稿保全、register 原子登记、无效审核 attempt 处置或交付路由恢复时。
> **何时不读：**只需查字段定义（见 [protocol-schema](protocol-schema.md)）、只需查命令用法（见 [protocol-cli](protocol-cli.md)）、或尚未也不打算初始化机器账本时。
>
> 总索引：[protocol.md](protocol.md)。文档级接续习惯见 [continuity](continuity.md)；发布侧恢复见 [release-recovery](release-recovery.md)。

## 阶段内接续与草稿

[每一步接续](continuity.md) 使用独立 `continuity.py` 管理 `.vibe-flow/working/checkpoint.json`；原 state 协议版本不变。工作区内容是可修改的当前材料，不能作为永久 ref，正式定稿后另存 working 外的新版本再登记。`save --input <项目相对JSON> --expect-revision N` 原子保存当前事实；`show` 只读报告断点、原始文件变化、实际工作流状态及待处理清理；`discard --path <明确文件> --reason <原因> --expect-revision N` 仅清理 working/drafts 中无永久引用的生成草稿。N 是 checkpoint 自身 revision，和 state.revision 独立；两种写入共用 state.lock，不能并发覆盖。清理先持久化意图，中断后保持待处理，重试须使用 show 返回的当前版本。

输入字段见 [checkpoint 模板](../templates/checkpoint.json)：stage 为 requirements/design/plan/build/verify；step/summary/next_action 非空；read_first 是实际存在的项目相对文件数组；open_questions 为尚未解决的问题数组，waiting_for 为 none/user/resource；可选 task_id、decisions、completed。摘要和步骤不是通过证据，不能覆盖正式路由或原始结果。连续性工具不会运行项目命令、认证会话身份、清除活动操作或修改任何通过记录。

命令形态与退出语义摘要见 [protocol-cli](protocol-cli.md#continuitypy)。

## 原子登记与异常审核恢复

[register 模板](../templates/register.json) 是最小追加证据例子。manifest 必含唯一 `id`，其余只填本次必要操作；字段表见 [protocol-schema](protocol-schema.md#登记-manifest-字段)：

| 字段 | 内容 |
|---|---|
| contracts | `{requirements:路径, design:路径, plan:路径}` 的任意必要子集；路径指已写好的新合同 |
| confirmations / evidence / reviews | 按产生顺序排列的项目相对 JSON 路径数组；追加、不替换历史 |
| review_attempts | `[{id,path,scope,task_id?,reason}]`；原始结构无效审核的路径、范围与异常原因 |
| attempt_dispositions | `[{attempt_id,review_id}]`；只登记新 reviewer 已在报告中明确完成的处置 |
| source_archives | 旧报告源码引用的不可变保存，见 [历史源码输入的不可变保存](protocol-schema.md#历史源码输入的不可变保存)；只处理明确列出的源码 |
| operations | `{start:[{id,description}],finish:[{id,reason,evidence:路径}]}`；外部操作开始意图与现场结果 |
| reroute | `{stage,reason,evidence:路径}`，设置分层回流 |
| clear_reroute | `{reason,evidence:路径}`，核实根因已处理后清除；不能与 reroute 同事务 |

例：先将 E1 原始自检放 evidence/E1.json，再保存 registrations/M1.json 为 `{"id":"M1","evidence":[".vibe-flow/evidence/E1.json"]}`，读取最新 revision，运行 register。脚本计算 ref，校验后原子提交。manifest 也永久受摘要引用，不能放临时目录后删除。重复提交同 id、同原始 manifest 字节摘要返回 idempotent=true，不再次递增 revision；同 id 不同字节拒绝，包括修改空白。新事务 revision 过期返回4；先重新读取状态与实际结果，不能盲重试副作用。register 成功只表示登记成功，残余 diagnostics/其他缺证仍须处理，随后 status/check 决定流程。

state 可含 `review_attempts`、`attempt_dispositions`、`transactions`、`contract_history`、`operation_history`、`reroute_history`、`source_archives` 数组；旧版本缺失按空数组读取，register 自动追加。manifest 不允许手写 task_passes/delivery、删除记录或整份替换 state。历史合同和 manifest 的文件、正文与附件保留。既有 v1 项目直接接续，无须重置。

**无效原文与有效失败分开处理。** timestamp 缺失、截断 JSON 等结构无效审核可登记为 attempt，原始字节留在 reviews/ 的原位置，脚本生成 raw ref、validation_error、recorded_at、review_count、evidence_count。已有有效 fail/blocked、已有正常审核的篡改版不能转为 attempt。新原文因重复报告 ID 等集合约束无法登记时，也须完整保留为 attempt 并重新独立审核，不能改 ID/判定；可读取的 scope/task_id 不因其他字段错误丢失。能识别的原 task scope/task_id 必须一致；原文无法确定范围时按 delivery 处理，不能自行缩小。

未处置 attempt 不授予任何通过、不能关闭 finding，阻止任务/交付 advance，并使已有交付回到待验证；diagnose/snapshot 仍供排查。拿到能力后创建新独立 reviewer，交给它完整原文和当前版本原始材料。新报告须完成相同 scope 的当前最新完整审核并 pass，inputs 引用原 attempt，增加 `attempt_resolutions:[{attempt_id,reason,evidence:[ref]}]` 说明本次实际如何补全检查。然后可在同一 register 事务追加 reviews 和 attempt_dispositions。脚本重新检查当前合同、确认、最新验收/宿主证据、reviewer 隔离、原始阻断与处置声明。主 Agent 不能代写处置结论。delivery attempt 的处置每次都须匹配当前候选四摘要；源码或合同变化即重新待处理，由本来就需执行的新全量审核读取原文、显式处置。task attempt 可以保留有效的历史处置，后续新增任务改变源码不因此重复处理；但原候选出现更新失败、处置证据被破坏或同范围阻断未清时仍会重开。原文始终保留。

confirmation/evidence 的结构损坏目前没有隔离旁路：保留原文与诊断，恢复已知正确的原始字节或定位记录生成问题，不能丢弃失败或用户拒绝。同权限恶意重写全套历史不在文件摘要的安全保证内；独立 reviewer 必须核验原始会话与工具来源。

## 路由和交付

活动操作核查 → 显式回流 → 原始阻断最早问题层 → 需求确认 → 设计确认 → 有效计划 → 可执行任务 → 最终验证。status 按计划顺序报告首个依赖已通过的任务；主 Agent 可按 [并行执行](parallel-execution.md) 核实其他就绪任务并行实现，但正式 check / advance 仍逐项检查依赖与全部全局门槛。自检有证据但缺审核时由 `review` 技能创建新独立 reviewer；审核有效而未推进回 `build` 执行 advance。所有任务历史有效后仍由 `review` 承担 verify 全量复核；已交付 source 变化也返回全量复核，不继续显示完成。

最终重读任务原始自检/审核及原任务合同，当前完整机器验收，每台宿主真实安装启动与路径，当前全量审核，所有历史阻断独立关闭。全部宿主真机通过、全部必过验收通过、全量审核阻断清零必须同一候选版本同时成立。状态布尔、身份字符串、样例或模拟执行不能替代真实证据。
