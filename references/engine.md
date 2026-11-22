# 六环节与机器校验

这是按需使用的工具手册，不是启动 Vibe 的前置条件。默认由 Agent 读取主控、当前阶段 skill、项目文档和原始证据逐步推进；确需自动关联大量证据、多执行者冲突检查，或频繁交接中的原子断点，且工具可用时再接入。一次小改、存在并行任务或阅读本页，不自动要求初始化账本。

已有 `.vibe-flow/state.json` 的项目继续遵守原机器门槛，不得重置、绕过或退回手写通过。启用后，本页的快照、登记与命令规则适用；其他项目仍须满足同样的用户确认、真实验收、独立审核和文档同步标准。工具不能证明日志真实、用户确实同意或 reviewer 真独立，原始来源与真实宿主操作仍必须核实。

grill、design、plan 各自成果展示后均须用户明确确认（**整版或增量**），才能进入下一环节；登记、检查通过或工具建议不代替这三次确认。增量须有变更清单证据，未改部分引用原 confirmation / 合同 sha；结构性变更仍须整版。Agent 从 PRD、DESIGN、PLAN 核对原话或来源、日期、成果版本和范围；计划确认留在原始 PLAN 记录中，不为此新增账本字段——**不要**把计划确认写成 JSON 放进 `.vibe-flow/confirmations/`（`confirmation.contract` 只接受 `requirements|design`，`register` 会拒绝，而留在该目录下的未登记 JSON 又会触发 `unregistered raw confirmations records` 让 `status`/`check`/`advance` 全部卡住；误放时先移出该目录到 `docs/` 或子目录，保留原件不丢弃）。已有有效确认覆盖未变成果时复用；泛化的“开始做吧”不批准尚未展示的成果，恢复也不能越过待确认环节。

### 试做与账本

`work_mode=trial` 时：不得将试做产出 **register** 为已确认合同，不得 **harness advance**，不得宣称 grill/design/plan/build/review 通过。试做结束进入 `trial_writeback` 回写文档；定稿经整版或增量正式确认后，再按原流程登记合同与推进。

**脚本不替你把这几道关：**四个脚本都不读取 `STATUS.work_mode`、`confirmed_base`、`delta`，也没有计划确认字段；`confirmation_kind`/`confirmed_base` 写进确认 JSON 只被保存、不被校验。试做期不 register/advance、增量确认是否成立、计划是否已确认，由主 Agent 在登记和推进前核对原件，reviewer 复核；工具通过不能当作这三项已满足的证据。

## 文档与账本各有一个职责

| 位置 | 职责 |
|---|---|
| `AGENTS.md`、`README.md`、`docs/PRD.md`、`docs/DESIGN.md`、`docs/PLAN.md`、`docs/STATUS.md` | 当前可读说明、当前方案和进度，按主控及时更新 |
| `.vibe-flow/contracts/`、`tasks/`、`confirmations/` | 已确认的产品约定和本次任务的不可变快照；包含原文、原型/资产及 SHA-256，不只摘要文字 |
| `.vibe-flow/evidence/`、`reviews/`、`registrations/` | 证据与独立审核的不可变记录和机器索引；原始报告/日志可在 `docs/evidence/`、`docs/reviews/` 的唯一版本路径，禁止覆写 |
| `.vibe-flow/state.json` | 唯一机器账本，由 `workflow.py register` 和 `harness.py advance` 更新，不手写通过 |
| `.vibe-flow/working/checkpoint.json` | 当前步骤、未答问题、当前文档摘要、待清理草稿；由 `continuity.py` 原子保存，可恢复到阶段内 |

PRD 的已确认需求与验收、DESIGN 的已确认体验、PLAN 的阶段范围分别生成产品/任务快照；进度、覆盖记录、`docs_sync` 和 Git 记录不写进产品快照。更新进度不用重新询问用户；真实范围变化才回 grill/design 并更新合同。只要旧原话完整覆盖不变的产品约定，可引用其真实原文并说明等价映射，不能替用户补答、改写旧确认或把新范围套入旧授权。

`docs/` 当前文档是工作副本，正式合同不要直接绑定经常改写的文件，须绑定内容对应的不可变快照。reviewer 逐项核对当前文档、快照、R-ID 和候选，避免主 Agent 把错误实现反写为需求。历史依据受保护；未选草案放 `.vibe-flow/working/drafts/`，拒绝后用 `discard` 清理并更新当前引用。

## 按阶段使用

命令中的 `<VIBE_ROOT>` 指本技能实际安装目录、`<PROJECT_ROOT>` 指当前项目；替换为已核实路径。下文省略前缀的命令，完整形态都是 `python <VIBE_ROOT>/scripts/<脚本>.py --project <PROJECT_ROOT> <命令>`；参数、输出、退出码和运行约定见 [协议 CLI](protocol-cli.md)。接入前核实 Python 运行时、文档布局及确认/验收原件是否可追溯。工具只依赖 Python 标准库，Agent 负责命令与环境准备；缺条件且尚无账本时继续按文档满足同等质量要求，不因此阻塞项目。

当前 `harness.py check/advance` 要求项目中真实存在 `AGENTS.md`、`README.md`、`docs/PRD.md`、`docs/DESIGN.md`、`docs/PLAN.md`、`docs/STATUS.md` 六个固定路径，AGENTS 中的其他路径映射不会被脚本自动识别。采用其他布局且只走文档流程时，无须为脚本迁移目录；决定接入后才有序迁移权威正文、更新引用并核实内容，不复制两份持续编辑的正文或建空文件凑检查。未解决布局兼容前不能声称工具通过；已有账本须修复缺口，不能绕过。

1. **接手或启用**：先读当前项目文档。已有账本时执行 `python <VIBE_ROOT>/scripts/harness.py --project <PROJECT_ROOT> status`；输出是建议与缺口，不能覆盖用户新意图。尚未启用时，只有当前工作确实需要上述机械检查才在盘点后用 `workflow.py --project <PROJECT_ROOT> init` 初始化；已有账本或损坏状态不能重置。启用只补齐可核实记录，不重做已确认采访，也不将旧的无证完成标记导入成通过。
2. **grill/design/plan**：依据当前原件建立真实版本快照和 JSON 索引，字段见 [协议字段](protocol-schema.md) 与包内模板；命令见 [协议 CLI](protocol-cli.md)；先写原件，再以 `workflow.py --project <PROJECT_ROOT> register --manifest <相对路径> --expect-revision N` 原子登记。`N` 从当前状态读取；模板里的假值绝不是批准或证据。
3. **每个有意义的步骤后**：更新当前工作文档，最后写 STATUS；将真实阶段/步骤、待答问题和下一动作写入 checkpoint 输入，以 `continuity.py --project <PROJECT_ROOT> save --input <相对JSON路径> --expect-revision N` 保存。`read_first` 至少包括已存在的当前文档和未完成工作稿；进入开发验收前必须包括六份基础文档（AGENTS、README、PRD、DESIGN、PLAN、STATUS）。有界面另列当前 HTML/资产。保存前必须真正核对文档，不能只刷新摘要抹掉漂移。
4. **派工**：以 `task_packet.py --project <PROJECT_ROOT> prepare --task T1 --output <相对新JSON路径>` 生成任务包；新执行者/恢复者先 `validate --packet <相对路径>`。它校验范围、依赖、设计映射、项目规范和版本；不创建工作区或 reviewer，也不证明运行环境就绪。按 [并行执行](parallel-execution.md) 核实完整就绪队列。
5. **每个开发阶段**：前三环节成果均经用户确认（整版或增量）后，保存机器自检、主 Agent 实际操作和 fresh reviewer 原始报告，登记 findings/复验。**fresh reviewer = 新 session**（`session_id != author_session_id`）；同会话改名无效，不得登记为通过。文档同步后用 `harness.py --project <PROJECT_ROOT> check --task T1`；通过后用 `advance --task T1 --expect-revision N` 记录。缺文档/过期 checkpoint/缺证据/阻断项时脚本拒绝推进；`work_mode=trial` 脚本查不出来，由主 Agent 自己停在 advance 之前。开发阶段通过后自动下一开发阶段，不等用户再发指令。
6. **全量复核**：`harness.py --project <PROJECT_ROOT> check --delivery` 同时检查当前完整验收、承诺宿主和独立全量审核；齐备才 `advance --delivery --expect-revision N`。全部开发通过不等于公开发布，release 仍按用户发布选择、授权和真实线上验证执行。

底层协议使用 `requirements/design/plan/build/verify` 和旧 `next_skill` 字符串以兼容历史数据；新版入口将其映射为 `grill/design/plan/build/review`，其中 verify 是 review 的全量模式。它们不增加第七个环节，也不用加载已删除的旧 skill 路径。逐项对照见 [协议 CLI 的 harness.py 一节](protocol-cli.md#harnesspy)；接手仍带旧字段的项目读 [旧字段映射](legacy-harness.md)。

## 变更、恢复与清理

- 源码摘要默认覆盖项目文件。明确把纯过程产物（如 `docs/STATUS.md`、`docs/evidence/**`、`docs/reviews/**`）纳入当前需求合同的 `source_excludes`，防止记录结果使候选自我失效；其不可变 ref 仍校验原件，checkpoint 仍校验当前文档。不要排除整个 `docs/**`，其中可能含运行代码/资源；AGENTS/项目规范不能被排除。
- PRD/DESIGN/PLAN 等文本变化默认会保守地触发候选重验。仅进度变化不破坏已冻结的产品快照；若为了降低重复检查而精确排除这些工作文档，须记录哪些语义另由不可变合同覆盖，并依靠 checkpoint 漂移检查、文档同步和独立审核防止过期映射。不能因脚本不懂语义而自动续用旧通过。
- 证据开始前同步本阶段文档、冻结候选；证据后只更新已明确排除的过程记录。PRD/设计/计划若随后发生实质修改，重建受影响合同和候选，再重验，不能拼接不同版本结果。
- `show`、`snapshot`、`diagnose`、`impact` 用于读取断点、缺证和影响；先核查遗留进程/迁移/外部结果，再收尾活动记录，不自动重复副作用。锁、revision冲突或异常原报告不得通过删除文件掩盖。
- 废案清理用 `continuity.py discard --path <draft文件> --reason <原因> --expect-revision N`，仅删除明确的未定稿自有文件，保留拒绝理由和有效证据。中断后核查 pending_cleanup，再按原路径重试；不强删仍被正式引用、已变更或越界文件。
- 机器账本和项目目录可一起复制接续；绝不把工具通过说成产品全自动安全保证。当前工具的实际回归测试在包内 `tests/`，不依赖聊天记忆；运行方法见 [维护本包](compatibility.md#维护本包)。
