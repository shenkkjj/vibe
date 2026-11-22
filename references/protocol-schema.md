# 协议字段与账本结构（版本 1）

> **何时读：**已启用 `.vibe-flow`，需要查 state/合同/证据/审核/manifest 的 JSON 字段与约束时。
> **何时不读：**只需跑命令（见 [protocol-cli](protocol-cli.md)）、只需断点/异常恢复流程（见 [protocol-recovery](protocol-recovery.md)）、或尚未也不打算初始化机器账本时。
>
> 总索引：[protocol.md](protocol.md)。本页是阶段技能的 JSON 字段规范之一；模板占位值不是有效证据。项目 JSON 使用 UTF-8（可带 BOM），拒绝重复键。

`requirements/design/plan/build/verify` 五个 stage 值为兼容字段，不能删改；用户入口分别由 `grill/design/plan/build/review` 承担，`review` 同时负责 `verify` 的完整交付复核。`next_skill` 是主控导航提示，不是新的技能名或额外审批。

## 文件、引用与历史

项目根下 .vibe-flow/state.json 是进度索引，技能安装目录与项目分离。所有 ref 为 {"path":".vibe-flow/evidence/E1.json","sha256":"64位小写SHA-256"}，路径相对项目根。拒绝绝对路径、上跳、指向根外的符号链接；重新读取字节核对摘要。不要记录密钥、令牌或不必要个人数据。

已进入正式登记的需求、设计、计划、确认、证据、审核与附件使用版本化文件名，例如 contracts/requirements-v1.json、requirements-v2.json；state 指当前版本，所有已被引用旧版本保留。**禁止原地覆盖旧合同、审核或证据**，否则历史引用失效并阻断恢复。校验器不能阻止同权限操作者伪造整个文件历史；独立审核负责核查真实性。

## 状态和合同

[state 模板](../templates/state.json)：{schema_version:1,revision:0,contracts:{},confirmations:[],evidence:[],reviews:[],task_passes:[],delivery:null,active_operations:[],reroute:null}。

contracts 仅含 requirements/design/plan 当前 ref。confirmations/evidence/reviews 按产生顺序追加 ref，每类 id 与路径唯一。原始审核、证据和确认 JSON 分别直接放在 .vibe-flow/reviews/、evidence/、confirmations/，辅助原文与日志放子目录或用非 JSON 扩展名；每份原始记录都须登记；结构无效审核原文按下节登记为 review_attempts，不能作为有效审核或直接丢弃。存在未登记记录时先核查补登记，不能删除索引来隐藏阻断、失败或用户拒绝。task_passes/delivery 只由 advance 写；手写 passed=true 无效。next_skill 只是提示，status 重新判定。可增加待决策、限制和下一步元数据，但不能替代证据。

主 Agent 单独通过 register 写状态；审核者只写独立报告，由主 Agent 登记。register 和 advance 使用独占 state.lock、读取时原始字节比较与写前输入复核。遇到锁/冲突先核查实际进程与文件；不要盲删锁、重置状态或覆盖新版。合同与记录先写版本化文件，然后登记；原文写出、登记前中断，可重用同一原文和 manifest 恢复。

active_operations 每项至少 {id,description}，非空就阻止推进；Agent 核查进程、迁移、审核的实际结果，将处置证据写历史后移除活动项。脚本不会猜命令是否完成。显式 reroute={stage:"requirements|design|plan|build|verify",reason,evidence:ref} 优先旧断点，处理完成且证据支持后清除。

各合同必含 document:ref 绑定正文，可含 attachments:[ref] 绑定原型/附件；正文变化需要新版本合同。

- [requirements](../templates/requirements.json)：acceptance:[{id,required:boolean}]，至少一个 required；hosts:[{id,acceptance?:[id]}] 至少一个承诺宿主；省略宿主 acceptance 时覆盖全部 required，显式映射须非空、为无重复字符串且只引用已知 required 项，所有宿主的有效验收集合须联合覆盖全部 required。映射属于需求合同，变更须新版本及确认，并使旧证据失效；source_excludes:[] 为可选额外排除。正文说明用户、场景、范围、逐项预期、交付方式和宿主定义。
- [design](../templates/design.json)：requirements_sha256 绑定当前需求；正文/附件描述交互、运行时和 UI 产品约定。纯内部技术笔记单独保存，不把没有产品影响的技术更新当产品合同变化。
- [plan](../templates/plan.json)：requirements_sha256/design_sha256 绑定当前上游；tasks:[{id,document:ref,depends_on:[id],acceptance:[id],…}] 非空。任务 id 唯一，验收非空且引用已知项，依赖无重复、自依赖或环，全部 required 验收覆盖。每个 task.document 必须绑定独立版本任务卡，例如 .vibe-flow/tasks/T1-v1.md；边界、运行步骤、预期和其他执行必要内容写此卡并与任务对象一致。plan.document 仅为顺序与概要，不作为额外的隐含任务要求；改变任务卡须新版本 document ref，使该任务待重验。追加任务时原有未变任务对象及任务卡保持原样。

### 设计对照与项目规范绑定

为保持既有项目可恢复，下列扩展字段在旧合同中可缺省；本版本建立的新设计与计划按 [设计一致性](design-conformance.md) 和 [项目规范](project-governance.md) 填写实际适用内容。旧数据可读不等于设计已验证，禁止为了过门槛删除现有检查或规范绑定。

- `design.checks`：存在时非空，条目为 `{id,acceptance:[id],kind:"visual|behavior",reference:ref}`。ID 唯一，验收列表非空、无重复且引用已知需求项；reference 必须精确等于 design.document 或 attachments 中一项。约定、允许差异与实际验证条件在该基准原文中说明。原型/图片等原始产物也逐个绑定附件，不能只对含有外链的说明取摘要。
- 启用 design.checks 后，所有 `plan.tasks[].design_checks` 须为明确数组，未涉及的任务可为 `[]`。引用已知且无重复的检查 ID，每个映射检查的验收与任务验收有交集；全部任务联合覆盖全部设计检查。遗漏回计划，不以最终审核一句“看过 UI”替代任务覆盖。
- `plan.project_rules`：存在时非空，条目为 `{path:"AGENTS.md",snapshot:ref}`，也可绑定实际适用的嵌套规则或用户指定等效规则。path 是唯一的项目相对 live 路径；snapshot 指向不同路径的不可变、非空 UTF-8 规则副本。首次建立/合并规则由 Agent 根据项目事实完成，脚本不会生成规范内容。
- 当前 check/advance 与正常路由核对 live 规则仍存在、字节匹配 snapshot 且未被排除在源码快照之外；缺失、改变或被排除须恢复实际规则与有效绑定，必要时按原协议修订合同，不能忽略。历史合同及其规则副本保留，历史任务不拿今天的规则文件替换当时副本。只调整规范无需新增产品审批；改变已确认产品行为仍走原确认机制。

设计检查的字段本身也参与合同摘要。为旧设计补 checks 须另存合同并取得该版本真实确认，不能把旧确认换个摘要继续使用；原方向未变时可展示原基准与新增对照清单，无须重做方案。计划和证据随后按新合同正常登记，旧历史不得覆盖。

[confirmation](../templates/confirmation.json)：{id,contract:"requirements|design",contract_sha256,decision:"approved|rejected",actor:"user",evidence:ref}。计划确认记录在 `docs/PLAN.md`，不能写成 `.vibe-flow/confirmations/*.json`（`contract` 不接受 `plan`，未登记的 JSON 留在目录里还会阻塞全部检查）。evidence 是实际用户原话/会话原始导出，说明所确认版本；脚本不认证 actor。当前版本最新确认须 approved。沉默、AI 推断和旧版本许可不能当新确认。`confirmation_kind` 可填 `full` 或 `delta`，`confirmed_base` 可填原确认 ID 或合同摘要。读取方应忽略不识别的可选字段。增量确认时由 Agent 核对基线，脚本仍按 `contract_sha256` 和 `decision` 检查确认。纯文档项目在 STATUS 记录即可。

## 登记 manifest 字段

[register 模板](../templates/register.json) 是最小追加证据例子。manifest 必含唯一 `id`，其余只填本次必要操作。登记步骤、幂等与异常审核恢复见 [protocol-recovery](protocol-recovery.md#原子登记与异常审核恢复)。

| 字段 | 内容 |
|---|---|
| contracts | `{requirements:路径, design:路径, plan:路径}` 的任意必要子集；路径指已写好的新合同 |
| confirmations / evidence / reviews | 按产生顺序排列的项目相对 JSON 路径数组；追加、不替换历史 |
| review_attempts | `[{id,path,scope,task_id?,reason}]`；原始结构无效审核的路径、范围与异常原因 |
| attempt_dispositions | `[{attempt_id,review_id}]`；只登记新 reviewer 已在报告中明确完成的处置 |
| source_archives | 旧报告源码引用的不可变保存，见下文“历史源码输入的不可变保存”；只处理明确列出的源码 |
| operations | `{start:[{id,description}],finish:[{id,reason,evidence:路径}]}`；外部操作开始意图与现场结果 |
| reroute | `{stage,reason,evidence:路径}`，设置分层回流 |
| clear_reroute | `{reason,evidence:路径}`，核实根因已处理后清除；不能与 reroute 同事务 |

state 可含 `review_attempts`、`attempt_dispositions`、`transactions`、`contract_history`、`operation_history`、`reroute_history`、`source_archives` 数组；旧版本缺失按空数组读取，register 自动追加。manifest 不允许手写 task_passes/delivery、删除记录或整份替换 state。历史合同和 manifest 的文件、正文与附件保留。既有 v1 项目直接接续，无须重置。

## 输入指纹与失效

snapshot 遍历真实文件，包含配置、锁文件、相关未跟踪文件和未提交改动，无需 Git。源码摘要绑定排序文件清单、排除策略及需求摘要。默认排除清单以 snapshot.policy 为准：只默认排除明确的依赖/缓存与工作流目录。build/dist/target/coverage 等可能包含源码的目录默认纳入，包含生成产物时在需求阶段识别并用 source_excludes 明确排除，不能改共享脚本或默默漏掉运行输入。自定义 source_excludes 相对根，支持 glob/目录前缀，绑定需求合同及 source 摘要，缩小范围使旧确认/证据失效。目录符号链接不得默默漏扫。

证据与审核使用 snapshot 四摘要，最终不得拼不同版本。构建产物通常不入 source；实际包或部署清单另用 ref 绑定，包变动使 ref 校验失败。

任务历史表示当时版本已通过，后续任务改变 source 不要求全部旧任务重做，但最终验证必须覆盖当前版本。v1 对 requirements/design 合同变化保守要求任务重新自检/审核（无需重写正确实现）；计划追加任务不废弃未变任务，任务对象变化使自身旧通过无效。历史审核中原计划任务对象必须与当前任务一致，不能改回执 task_spec 复用旧通过。

### 历史源码输入的不可变保存

报告 `inputs` 应引用版本化、不可变的证据。reviewer 必须亲读当前源码，但持久引用用与候选快照一致的源码副本；`state.json`、`state.lock`、顶层 `state-*.tmp` 及其路径别名不能作为任何持久 ref，必要时另存不可变快照。技术笔记也使用版本名；已被引用的旧 technical-notes.md 保留，后续另建 technical-notes-v2.md。

已有原始报告直接引用 note.py 等可变源码时，不改报告、不忽略 hash 错误。**在下一次修改源码前**：把被引用文件原字节复制到 `.vibe-flow/source-archives/<候选版本>/...`，保留完整 snapshot 输出，登记：

`source_archives:[{review_id:"R1",snapshot:".vibe-flow/snapshots/S1.json",archives:[{source:"src/main.py",archive:".vibe-flow/source-archives/S1/src/main.py"}]}]`

此字段属于 register manifest。脚本核实报告已登记（可同事务）、报告 context 与当前 snapshot 一致、原源码仍匹配报告 inputs 和 snapshot.files，副本字节摘要相同；绑定原报告 ref 和精确源码 ref。只能处理 snapshot 内的真实源码，不能把合同、用户确认、检查证据、审核或任意 `.vibe-flow/` 文件映射成可变输入。副本与快照也保持不可变。

存档按文件的实际用途判断：当前或历史合同、正文、原型附件、任务卡、确认原话、验收日志、finding/复验证据和登记记录，即使位于 `.vibe-flow` 外也不能作为源码映射。普通源码只因位于 docs/ 等目录不会被排除。

之后只有该旧报告的相应 `inputs` 可从已登记副本验证旧源码字节；其他 ref 仍直接校验，当前候选仍重算真实工作文件，新登记报告也不能凭旧存档伪装当前源码。源已变而未提前保存/登记时不能事后捏造历史；先恢复可验证原字节再登记，或处理实际缺证。存档损坏或缺失仍报错，不吞校验错误。此机制保留历史通过，不能让旧交付通过当前版本。

## 证据

[self-check](../templates/self-check.json)、[final-check](../templates/final-check.json)、[host-run](../templates/host-run.json) 共有：{id,kind,session_id,timestamp,environment,context,acceptance:[{id,result,command,expected,actual,artifact:ref}]}。timestamp 为带时区 ISO-8601；environment 描述实际 OS/运行时/设备/配置；command 可为实际操作步骤。result=pass/fail/blocked，说明不为空，日志 ref 必须匹配。可选 artifacts:[ref] 绑定更多产物。

- self_check 有 task_id，覆盖任务全部验收。
- final_check 覆盖全部 required 验收及必要完整回归，不仅 build。
- host_run 有 host_id、installation:{method,clean_environment:boolean,artifact:ref,package?:ref}、launch:{action,artifact:ref}、非空 actions:[{action,artifact:ref}]。clean_environment=true 才通过，代表相应交付的干净安装或新用户环境。installation.artifact 是安装/部署原始日志；包交付必须提供 package 为实际安装包 ref，远程部署以 artifacts 引用带部署版本/摘要的记录。真实启动与用户核心路径有原始证据。

每个承诺 host 都须提供真实安装、启动和用户路径的 host_run，并通过该宿主有效验收集合中的全部项；省略 acceptance 的宿主仍须覆盖全部 required。可在需求中明确不同宿主的验收映射，例如 Web 对应 A1、服务端对应 A2；不能用空映射、遗漏必选项或缺设备删宿主绕过交付。final_check 及任务计划仍须覆盖全部 required。历史审核与阻断关闭按其绑定的历史需求合同选择宿主证据。每个 kind+task/host+context 选最新完整证据，不能用旧 pass 掩盖新 fail，也不拼多个不完整记录凑通过。

### 设计检查的原始证据

`self_check`、`final_check`、`host_run` 可含 `design_checks:[{id,result,command,expected,actual,reference,artifact,observed:[ref]}]`；所有实际提供的条目均校验结构与引用。result 同样为 pass/fail/blocked；command/expected/actual 非空，reference 精确指向该设计检查的基准，artifact 为本次对照报告，observed 非空并逐一引用实际截图、操作或调用日志等原始产物。

任务门槛要求最新同候选自检覆盖其 task.design_checks；最终检查覆盖全部 design.checks；每个宿主覆盖其有效验收集合与设计检查 acceptance 有交集的条目。每份只列当前 scope 适用的设计检查，未知或超范围条目不能混入。所有适用条目必须 pass、基准匹配且引用有效；observed 不得直接引用设计正文或附件充当实际输出，脚本会拒绝相同原始引用。不能拼不同记录或用功能验收通过补齐缺失的设计证据。历史回执、finding 关闭与异常审核处置依照它们绑定的原合同/任务映射核对，不套用后来的检查清单。

脚本不判断图像或体验语义，也不证明日志真实；独立 reviewer 必须直接查看基准与 observed 原始材料。未知、失败和缺证必须如实记录，模板默认 blocked；对照报告里的结论不能替代证据或独立审核。

## 审核与 finding

[review](../templates/review.json) 与[审核规则](review.md)：{id,session_id,author_session_id,timestamp,scope:"task|delivery",task_id?,context,inputs:[ref],completed:boolean,verdict:"pass|fail|blocked",findings:[],resolutions:[]}。

每次初审/复验都是真实新独立会话，session_id 在所有审核及可解析原始 attempt 的会话历史中唯一，不能等于本项目任何已登记证据生产/操作会话，包括历史任务实现者；**同会话自签（`session_id` 与 `author_session_id` 相同）不得当作有效通过登记**，应标 pending_review。已充当 reviewer 的会话（包括可解析的无效原文）不能随后转为同项目证据生产者。同一事务不能同时新建该会话的审核尝试与证据。已经存在的合法生产证据不会因实现者后来误交自审原文而反向失效；原错误仍须由全新 reviewer 处置。旧 attempt 缺少 evidence_count 时脚本从不可变登记顺序核对，有实际身份冲突但无法证明顺序时保留诊断，不猜测放行。author_session_id 标识该范围一个证据生产会话。不同字符串不能证明真实隔离。inputs 至少含当时三合同和所采用全部验收证据。历史任务可绑定旧计划，原任务内容须等于当前。

任务 scope=task 且有 task_id，全量 scope=delivery。最新同范围同context报告须 completed=true/verdict=pass；空 findings 不等于完成。审核者不修改实现/验收/旧记录。

finding={id,severity:"blocker|suggestion",requirement,evidence:[ref],impact,fix,retest,route:"requirements|design|plan|build|verify"}。所有说明非空、证据非空。requirement 写约定编号及违反内容；定位与证据可复现；impact 写对象/场景/后果；fix 给可执行方向；retest 写步骤与预期；route 按根因回流，个人偏好不能阻断。

新独立报告 resolutions=[{review_id,finding_id,decision:"closed|dismissed",reason,evidence:[ref]}]，必须引用之前登记的同范围finding，inputs 含原审核 ref，证据含修复后重验。只有 completed 且非 blocked 的新报告能应用关闭，并须用与普通门槛相同的校验核验该报告自身版本绑定的三合同、对应用户确认、任务卡及 scope 完整自检或最终/宿主证据。必须先从该范围和候选全部登记记录选择最新证据，再要求 inputs 包含它，不能挑旧成功。无效或后来过期的关闭报告保留为历史但不关闭任何 finding，应由新 reviewer 基于有效证据重新复验；全零上下文、空合同、缺输入或实现者自签均不能关闭。整个范围仍需有效 pass。主Agent“已修复”不是关闭依据，不得删finding或降级制造清零。
