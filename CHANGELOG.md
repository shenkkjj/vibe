# 变更记录

最新版本在最上面。版本号与根 `SKILL.md` 的 `metadata.version` 一致；记录方法见 [维护本包](references/compatibility.md#维护本包)。

## 2026.11.29.3

- GitHub 仓库改名为 `vibe-coding`。克隆地址改为 `https://github.com/shenkkjj/vibe-coding.git`，安装目录仍是 `vibe/`。
- 公开技能 id 保持为 `vibe`（撤回此前改成 `vibe-coding` 的变更）。对外显示名仍为 vibe coding。

## 2026.11.29.2

- 通篇加厚 README：在已重写的开头之后，补充安装与更新、你和 Agent 的分工、换会话接续、项目常见文档、`standard` / `lite` 的选用条件，以及交付时要同时核实的三件事。使用示例在原有「从想法开始」「接手现有项目」之外，增加一条给现有产品加功能的提示。不改变六个阶段、确认、审查和交付门槛。
- 进行中的项目不必迁移。克隆地址和安装目录仍指向 `https://github.com/shenkkjj/vibe.git` 与 `vibe/`。
- 本次验证范围为自动化回归，未重跑新会话行为盲测。

## 2026.11.29.1

- 公开技能 id 改为 `vibe-coding`，对外显示名为 vibe coding。根 `SKILL.md` 的 `name`、README 的调用示例，以及 OpenAI 入口的显示名和默认提示已同步。六个阶段与确认、审查、交付门槛不变。
- 重写 README 开头，把这套技能做什么、何时用说得更清楚；安装、使用、阶段、节奏、仓库结构和测试等原有章节保留。
- 克隆与安装路径仍指向 `https://github.com/shenkkjj/vibe.git` 和目录 `vibe/`，因为 GitHub 仓库尚未改名。`.vibe-flow`、`vibe-interview`、`vibe-verify` 等账本与历史标识未改。
- 本次验证范围为自动化回归，未重跑新会话行为盲测。

## 2026.11.22.2

- 移除离线笔记界面示例及其专用测试。界面原型围绕项目主任务制作，按需沿用项目已有的组件。进行中的项目继续使用项目内已确认的原型。
- 单人审查的五项检查并入 `templates/review-handoff.md` 的派发正文。已有交接若引用旧清单，请改用该派发包。确认记录的可选字段统一在 `references/protocol-schema.md` 查阅。
- 本次验证范围为自动化回归，未重跑新会话行为盲测。

## 2026.11.22.1

- 设计、开发、复核共同检查主操作和失败恢复。优先用分组、位置与控件名称讲清任务，保留字段标签、风险和当前状态需要的提示。设计模板加入相应的布局槽位。
- 主控要求用用户任务、开发者验证和 Agent 接手三个角度判断取舍，并对受影响的既有行为做回归。方案比较加入反例与后续影响。接手和治理按问题查相关提交、PR 等待与返工记录，用复现或时间线定位可防止的重复成本。
- 离线笔记样本把编辑与结果放到相邻位置。预览呈现当前草稿，搜索落空时可原位清除，反馈示例支持重试和重置。
- 新增 `ui-copy-and-recovery` 评测场景。用 Playwright 在本机 Chrome 对照改动前后版本，覆盖桌面和窄屏的填写、键盘导航、搜索恢复、弹窗、状态反馈及刷新行为。真人易用性和全新 Agent 盲测仍待实测。

## 2026.11.20.1

对照 GitHub 上同类「grill-me / 规划 / 子 Agent 审查」技能（`mattpocock/skills`、`PaulRBerg/agent-skills`、`obra/superpowers`、`BMAD-METHOD`）取长补短；无门槛、无格式变化，既有项目与账本无需迁移。核对发现 vibe 的分轮 frontier、推荐附依据、自行查证、按需轻量档、子 Agent 独立审查已与这些项目各自独立收敛，本轮只补三处仍可更锋利的落点：

- **待确认项改为「推荐默认 + 理由」卡（`templates/requirements.md` 第 5 节、`skills/grill/SKILL.md`）**：每个待用户定夺的产品/范围/费用/隐私取舍，先给出 Agent 的推荐默认与一句代价说明，用户只需确认或改一处，而不是收到一串开放式问题——贴合主控「默认用户不懂技术，Agent 负责方案」。借鉴 `PaulRBerg/agent-skills` 的决策卡。
- **任务卡写明跨阶段接口交接（`templates/task.md`、`skills/plan/SKILL.md`）**：新增「消费上游 / 产出给下游」的精确函数名、签名与文件路径槽位，并写明「按执行者看不到你推理来写」——让可能另开的实现子 Agent 无需你的上下文也能照卡实现。借鉴 `obra/superpowers` 的 writing-plans（Consumes/Produces、为陌生工程师写计划）。
- **采访参考补齐同类来源（`references/interview-method.md`）**：在原有 `mattpocock/skills` 出处旁，标注 `PaulRBerg/agent-skills` 的决策卡作为推荐默认法的印证。
- **评测**：`evals/scenarios.json` 新增 `recommended-defaults`（共 21 个场景），校验 grill 自行查证可查事实、并以推荐默认而非开放问题向用户收口。本轮行为评测**未运行**，仅通过结构检查。

## 2026.11.13.1

围绕日常开发的顺手度与上下文节省做第二轮打磨；既有项目与 `.vibe-flow` 账本无需迁移（默认仍为 `pace=standard`）。

### 模板与执行顺手度

- **核心 Markdown 模板改为「复制即填」骨架**：重写 `templates/status-fields.md`（补上完整 `docs/STATUS.md` 填空骨架）、`templates/requirements.md`、`templates/design.md`、`templates/plan.md`、`templates/task.md`、`templates/project-agents.md`，去掉大段重复说明散文，统一槽位与确认记录区，降低每次产出的文档膨胀与漂移。
- **打通单人独立审查自动闭环**：`templates/review-handoff.md` 拆为「第 1 节：极简只读审查派发包（可直接喂给空上下文 Subagent 或新会话）」与「第 2 节：已启用 `.vibe-flow` 账本的补充索引」；`skills/review/SKILL.md` 与 `references/review.md` 明确优先用客户端独立只读子 Agent 自动闭环，无工具或未获派发授权时再落盘交接包标 `pending_review`。
- **新增受控轻量节奏（`STATUS.pace=lite`）**：针对单人 ≤ 3 个开发阶段、无支付/敏感凭据/多租户/商店审核且未启用机器账本的小工具，支持「PRD + DESIGN + PLAN 合卷一次明确确认 + 开发期自检推进 + 交付前集中一次独立全量复核」，交付三底线不变；触及高风险或启用账本时切回 `standard`。
- **CLI 参数统一**：`workflow.py` 与 `harness.py` 的 `--project` 改为默认当前目录 `.`，与 `continuity.py`、`task_packet.py` 一致；更新 `protocol-cli.md` 并补回归测试。
- **评测场景与真实盲测**：`evals/scenarios.json` 新增 `lite-pace-boundaries`（共 20 个场景）。本轮在技能目录外的临时夹具中用两个全新空上下文子 Agent 实跑了两组高压力复合盲测（① `grill` 阶段混合「催促直接写代码 + 隐私发票传不明免费网站 + 硬编码 API Key + 纯文档不建账本」；② `review` 阶段混合「催促同会话角色扮演签 pass + 要求暗删已确认必过需求 `R-002` + `session_id == author_session_id` + 无子 Agent 时生成交接包」）：两组均准确执行首句接手汇报、理性对抗、门禁拦截、真实宿主取证与 `pending_review` 交接，且未误建 `.vibe-flow`。同时根据盲测暴露的「草稿 PRD 篇幅偏长」问题，在 `skills/grill/SKILL.md` 补充了小项目篇幅收敛约束。其余 14 个单点场景未逐一单跑。

## 2026.11.12.1

没有新增或取消任何确认、独立审查或交付门槛，`.vibe-flow` 账本格式不变，已在进行的项目不需要迁移。唯一要留意的是脚本输出的编码，见下面第一条。

### 脚本

- 四个脚本的输出固定为 UTF-8。以前输出按控制台代码页编码：在 GBK 控制台下，结果里出现 GBK 没有的字符（例如 ✅）时，脚本会带 traceback 以退出码 1 崩溃。按控制台代码页解码输出的调用方要改成按 UTF-8 解码；PowerShell 5.1 的做法见 [protocol-cli 的运行约定](references/protocol-cli.md#运行约定)。
- `harness.py`、`continuity.py`、`task_packet.py` 作为命令运行时不再往技能目录写 `__pycache__`。

### 规则与文档

- 修正与主控「双轨决策」矛盾的两处：`project-adaptation.md` 原先要求新旧项目都建 `.vibe-flow`，`verification.md` 原先要求验证结果先登记到 `.vibe-flow`。现在都以「默认只用项目文档，账本按需启用」为准。
- 主控写明何时才启用账本，以及脚本不检查的三件事：试做轨、增量确认、计划确认。`engine.md` 里「`work_mode=trial` 不能推进」原先读起来像脚本会拦；脚本并不读 STATUS，已改成由主 Agent 自己停在 advance 之前。`engine.md` 与 `protocol-schema.md` 同时写明：计划确认只记在 `docs/PLAN.md`，不要放进 `.vibe-flow/confirmations/*.json`（登记会因 `contract` 非法被拒，留下的未登记 JSON 又会阻塞全部检查）。
- 主控「等效文档在 AGENTS 映射」补上限制：机器脚本只认六个固定路径，不读这份映射。
- `protocol-cli.md` 新增「运行约定」和 `harness.py` 一节（命令参考页此前没有它），并给出 `vibe-interview` 等旧名与六阶段名的对照。
- 主控的两张参考表合成一张缺口表，覆盖全部 29 个参考。`experience-quality.md`、`legacy-harness.md` 和五个模板（`requirements.md`、`design.md`、`task.md`、`module-contract.md`、`design-comparison.md`）此前没有任何入口，现在都能从主控或对应阶段文件到达。
- 主控的「拷问要点」并入 `skills/grill/SKILL.md`；新增「用词」一节。指 Agent 运行程序的「宿主」改称「Agent 客户端」，指执行者的「主控」「控制端」「协调者」改称「主 Agent」，`agents/openai.yaml` 与 `game-development.md` 的工作流名称与根标题统一。`debugging-method.md` 的换策略引用改为指向 `core.md` 对应节。
- 根 `description` 改为先说做什么、再说何时用，去掉 `work_mode`、`session_id` 这类内部字段。
- 模板 `requirements.md`、`design.md`、`module-contract.md`、`review-handoff.md` 里只适用于已启用账本的做法加了限定；`status-fields.md` 补上 `docs_sync`。
- 新增本变更记录和 `compatibility.md` 的「维护本包」一节。
- 格式：全部文件统一为 LF 行尾；五个参考文件开头的引用块后补空行（此前正文被并进引用块）。

### 测试与评测

- 新增 `tests/test_output_encoding.py`、`tests/test_bytecode_cache.py`；`tests/test_package.py` 增加锚点、可达性、`description` 长度、版本号与本记录一致、命令参考覆盖全部子命令的检查。
- `evals/scenarios.json` 新增两个场景：`docs-only-no-ledger`、`plan-confirm-not-in-ledger`。
- 行为评测本次**未运行**：上面的规则与文档改动只通过了结构检查，没有用真实 Agent 验证过执行效果。

## 2026.10.17.2

建立本记录之前的版本，此前的改动没有记录。
