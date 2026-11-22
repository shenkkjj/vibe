# 旧 Vibe 项目接续

> **何时读：**项目已有 `.vibe-flow/state.json`，需要把旧字段映射到六环节时。
> **何时不读：**无机器账本、直接按 docs 接手的普通项目。

仅当项目已有 `.vibe-flow/state.json` 时读取本页。旧状态、原始确认和证据继续可读，不重置 `.vibe-flow`，不覆盖历史；按 [机器校验接入](engine.md) 继续原账本与门槛，入口映射到六环节。没有机器账本的项目直接按主控读取当前文档推进，不因接手旧代码而被迫初始化。

先从 `harness.py status`、`continuity.py show` 与实际项目现场定位未完步骤；保留旧合同/报告，按当前有效原文整理 `docs/PRD.md`、`docs/DESIGN.md`、`docs/PLAN.md`、`docs/STATUS.md`。缺失验收或来源标待验证，不把旧布尔记录换写为新通过。

旧机器字段名不等于 skill 路径：`vibe-interview` 对应 grill，`vibe-design` 对应 design，`vibe-plan` 对应 plan，`vibe-build` 对应 build，`vibe-review` 对应 review，`vibe-verify` 对应 review 全量模式；公开部署/分发才进入 release。无需旧六份阶段 skill 同时存在。

确认范围未变就沿用真实授权，新增或改变产品约定按主控复杂/简单迭代分流；字段/快照补齐由 Agent 完成，不新增技术审批。
