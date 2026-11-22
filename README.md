# vibe

把一个想法或已有仓库，一步步做成能运行、能交接、能发布的软件产品。

Agent 会按 grill → design → plan → build → review → release 推进：先问清需求、定设计、排计划（这三步都要你确认），再开发、独立复核、发布。全程用 PRD / DESIGN / PLAN / STATUS 记录，换会话或换 Agent 也能接着做。

适用于从零做应用、网站、工具或游戏，给现有产品加较大功能，或接手做到一半的项目。不用于纯问答、需求已清楚且不改变产品行为的一次性小修复，或非软件交付任务。

## 安装

把本目录放到 Agent 能加载的 skills 路径，例如：

- 用户级：`~/.agents/skills/vibe`
- 项目级：`.agents/skills/vibe` 或 `.cursor/skills/vibe`

用 Git 安装：

```bash
git clone https://github.com/shenkkjj/vibe.git ~/.agents/skills/vibe
```

在 Windows PowerShell 中运行以下命令。

```powershell
git clone https://github.com/shenkkjj/vibe.git "$env:USERPROFILE\.agents\skills\vibe"
```

## 使用

在项目目录打开已加载技能的 Agent，在对话里点名 `vibe`。

> 用 vibe 接手这个项目。先看看代码和现有文档，告诉我现在做到哪一步，再从那一步继续。

项目默认用自己的 Markdown 文档记录需求、设计、计划和进度。已启用 `.vibe-flow` 的项目可以沿用账本。查看[技能入口](SKILL.md)和[账本说明](references/engine.md)。

## 测试

在技能仓库根目录用 Python 3.10 或更新版本运行测试。只需标准库。

```bash
python -B -m unittest discover -s tests
```

## 许可证

[MIT License](LICENSE)
