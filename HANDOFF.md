# 从空白开始开发

先读 [AGENTS](AGENTS.md)。这套上下文定义新项目，依据当前对话中的产品决定。技术栈、代码目录、数据库和旧系统行为均未设为前置依赖。

| 开发顺序建议 | 交付完成条件 |
|---|---|
| 1. 角色和导航 + 排班闭环 | 经理保存草稿并发布，员工只能读本人班次。经理 Schedule 确定视觉样板 |
| 2. Availability | 员工填下周起止时间，经理在同一工作区读回，空白显示未填写 |
| 3. Sidework | 发布后初次分配，员工提交，经理审核，员工读回。失败重试不覆盖既有记录 |
| 4. Owner Overview | 可查排定工时、审计及待办，人工提醒可追溯。关键日志随各功能一起实现 |
| 5. AI 辅助 | 提案可检查、可追溯。模型失败时手动流程仍可完成 |

一致性入口：[产品](context/project-overview.md) 管范围，[架构](context/architecture.md) 管权限和业务规则，[UI](context/ui-context.md) 管导航与状态，[AI](context/ai-behavior.md) 管模型边界，[现状](context/current-state.md) 管验证证据。Payroll 从独立规格开始。

第一个开发切片可直接阅读 [排班闭环规格](specs/01-schedule.md)。
