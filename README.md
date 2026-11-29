# vibe coding

先把想法或做到一半的项目问清楚，再做成能运行、能交接、能发布的软件。`vibe-coding` 是一套给 Agent 用的技能：你确认范围和取舍，Agent 负责方案、实现和验证。

默认按六个阶段推进：grill → design → plan → build → review → release。需求、设计和计划需你确认后，Agent 再按计划开发；能不能交付，看实际运行结果和独立审查。这些记录写在项目文档里，换会话或换 Agent 时可以从已有进度继续。

适合从零做应用、网站、工具或游戏，给现有产品加较大的功能，或接手做到一半的项目。纯问答、需求已经明确且不改变产品行为的一次性小修复，以及非软件交付任务，不必走这套流程。

## 安装

把完整的 `vibe/` 目录放进你的 Agent 会扫描的技能目录。常见位置有用户级 `~/.agents/skills/vibe`，以及项目级 `.agents/skills/vibe` 或 `.cursor/skills/vibe`。具体位置按客户端的技能加载方式选择。 [客户端接入说明](references/compatibility.md#加载)

克隆地址和安装目录目前仍使用 `shenkkjj/vibe` 与 `vibe/`，与尚未改名的 GitHub 仓库一致。加载后的技能 id 是 `vibe-coding`。

在 Bash 或 Zsh 中，用 Git 安装到用户目录。

```bash
git clone https://github.com/shenkkjj/vibe.git ~/.agents/skills/vibe
```

在 Windows PowerShell 中运行以下命令。

```powershell
git clone https://github.com/shenkkjj/vibe.git "$env:USERPROFILE\.agents\skills\vibe"
```

## 使用

在要开发的项目目录打开 Agent，在对话中点名 `vibe-coding`。也可以请 Agent 读取安装目录下的 `SKILL.md`，再按其中的相对路径加载当前阶段。

### 从一个想法开始

> 用 vibe-coding 做一个本地 CSV 合并工具。输入一个目录，按文件名顺序合并里面表头相同的 CSV，输出只保留一行表头。发现表头不一致时，报出文件名并停止。先和我确认这版的范围和验收条件。

这条需求可以用两组文件验收。第一组使用相同表头，核对合并后的行顺序和表头数量。第二组混入表头不同的文件，核对提示中的文件名和停止行为。

### 接手现有项目

> 用 vibe-coding 接手这个项目。先看看代码和现有文档，告诉我现在做到哪一步，再从那一步继续。

换会话时也可以用这条提示。Agent 会核对项目文件，从 `docs/STATUS.md` 或等价记录中找出当前阶段、已确认版本、待审事项和下一步。已有等价的需求、设计和计划文档可以沿用。 [接续记录模板](templates/status-fields.md)

## 六个阶段

| 阶段 | 你会看到什么 |
|---|---|
| [grill](skills/grill/SKILL.md) | 要解决的问题、本次范围和可观察的验收条件，通常写入 `docs/PRD.md`。Agent 先查仓库和环境，再把需要你拍板的问题拿出来讨论。 |
| [design](skills/design/SKILL.md) | 页面、关键状态或调用方式，以及影响使用的设计取舍，通常写入 `docs/DESIGN.md`。 |
| [plan](skills/plan/SKILL.md) | 实施顺序、各阶段能验证的结果和检查方法，通常写入 `docs/PLAN.md`。 |
| [build](skills/build/SKILL.md) | 可运行的实现和自检结果。先跑通一条最小的真实使用流程，再补齐本阶段的其他行为。 |
| [review](skills/review/SKILL.md) | 独立审查结果，包括与已确认需求或设计的差异、实际运行证据和待修问题。单人项目可用新会话做审查。 |
| [release](skills/release/SKILL.md) | 发布渠道、费用和发布结果。获得你的授权后发布，再从目标用户的入口实测。 |

交付时，Agent 要对同一个交付版本核实三件事。必过验收全部通过，约定的目标环境实测通过，独立审查发现的阻断问题已经解决。 [技能入口](SKILL.md) · [独立审查交接模板](templates/review-handoff.md)

## 节奏和账本

- **默认节奏 `standard`**。分别确认需求、设计和计划。每个开发阶段做独立审查，全部开发结束后再做一次全量复核。
- **轻量节奏 `lite`**。采用文档模式、至多三个开发阶段的低风险单人小工具、脚本或单功能增量，可一次确认需求、设计和计划。开发时逐段自检，交付前集中做一次独立复核。 [适用范围和切换条件](SKILL.md#轻量节奏pacelite小体量项目可选)

项目默认用自己的 Markdown 文档推进。需要登记大量证据、检查多执行者的写入冲突或频繁交接时，可以按需启用 `.vibe-flow` 机器账本。已启用账本的项目沿用现有账本和校验流程。 [账本说明](references/engine.md)

## 仓库结构

| 位置 | 内容 |
|---|---|
| [`SKILL.md`](SKILL.md)、[`skills/`](skills/) | 根入口和六个阶段的操作规则 |
| [`references/`](references/)、[`templates/`](templates/) | 按需加载的参考说明，以及项目文档和审查交接模板 |
| [`scripts/`](scripts/) | 账本校验、登记和会话接续工具 |
| [`tests/`](tests/)、[`evals/`](evals/) | 自动化回归测试和独立的 Agent 行为评测场景 |

版本变化和在做项目的接续说明见 [变更记录](CHANGELOG.md)。

## 测试

在技能仓库根目录用 Python 3.10 或更新版本运行测试。只需标准库。

```bash
python -B -m unittest discover -s tests
```

## 许可证

[MIT License](LICENSE)
