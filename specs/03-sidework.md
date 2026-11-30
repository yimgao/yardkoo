# 第三阶段 · Sidework（手动审核闭环）

## 目标与用户路径

经理配置 Section 与任务模板 → 明确启用当天 Section → 班表成功发布后生成一次初次分配并保存 → 员工查看本人任务、标准与证据要求，手机上传照片/备注提交 → 经理在 Reviews 同屏审核通过或附理由退回 → 员工看到结果或重做。本期只交付**人工审核闭环**；AI 预筛/评分/排班建议、Owner 提醒与 Payroll 留待后续。

沿用现有 Django / SQLite / Session / 服务端权限 / 双语 / 左侧导航。不部署、不提交、不推送。

## 范围与排除项

包含：Section/任务模板增删改与停用；当天启用哪些 Section；发布后按已发布班次与实际覆盖时段生成初次分配；待处理项手动分配；未提交任务改派；版本化提交/重做/审核；照片服务端鉴权访问；全链路操作记录；英中界面与手机表单。

排除：每人 Section 数量上限（待决定）；已提交后的改派/撤销政策（待决定，本期锁定）；Owner 直接审核或改派（待决定，本期只读）；营业周/时区/时段窗口仍为开发配置；跨午夜班次；已发布班次修改；AI、Payroll、Overview、账户管理。

## 角色、服务端权限与记录归属

| 角色 | 读 | 写 |
|---|---|---|
| Employee | 仅本人的分配、标准、参考图、本人提交与审核结果；本人证据照片 | 本人照片上传、提交、重做 |
| Manager | 模板、当天配置、全店当日分配、全部提交与证据 | 模板、当天启用、生成/重试、待处理项分配、未提交任务改派、审核 |
| Owner | 全店 Sidework 进度与提交（只读） | 无 Sidework 写入；直接审核/改派待决定 |

每次读取/写入在服务端检查登录、角色、对象归属和状态。匿名 401，停用账号沿用登录限制，角色不符 403，他人记录详情 404，照片按用途与归属鉴权。POST 保留 CSRF。操作记录写明真实操作者、角色、动作、对象、结果、版本与前后值；与业务写入同事务，失败整体回滚。

## 数据规则与状态

### 模板与当天配置

- `SideworkSection(name, active, version)`：停用保留历史，不删除。
- `TaskTemplate(section, slot ∈ opening|midshift|closing, title, standard, evidence_requirement, reference_photo_ids, active, version)`：可编辑、停用；停用模板保留历史。同一 Section 同一时段仅保留一个模板（含停用记录），避免重跑时生成重复的同槽任务；停用后的替换/重新启用工作流待决定。Midshift 模板只有经理当天启用对应 Section/任务才纳入。
- `DaySections(date, sections M2M, version, updated_by)`：经理明确选择当天启用的 Section；每周各日独立。版本冲突返回 409，不覆盖另一会话的选择。

### 初次分配

- `Assignment(date, section, template, section_name/slot/title/standard/evidence_requirement/reference_photo_ids 快照, employee 可空, origin=auto|manual, version, source_schedule, source_version)`：唯一 `(date, template)`。快照使模板后续修改或停用不影响历史任务标准。
- `AssignmentRun(date, schedule, schedule_version, status=completed|failed, counts, error, actor)`：每次发布/重试按日期记录，唯一 `(date, schedule, schedule_version)`。
- 发布成功后按每个已发布班次日期、当天启用 Section 的启用模板生成。时段窗口来自开发配置 `SIDEWORK_SLOT_WINDOWS`（8–12 / 12–17 / 17–23；正式营业时间待确认），员工班次必须与该窗口**实际重叠**才是候选，因此早班不会自动覆盖打烊。
- 同一 Section 存在可覆盖其全部时段的员工时，优先把整段（Opening 与 Closing）分给同一人，并在候选人之间均衡随机；否则逐时段从在岗候选中随机选人。无候选（人手不足或覆盖不明）则建立 `employee=NULL` 的待处理分配，交经理手动分配。不设每人上限（待决定）。
- **幂等/恢复**：生成仅补齐缺失的 `(date, template)`，绝不覆盖已有 `employee`、经理调整或提交。重复发布、刷新、重试均安全。
  - `services.publish` 在发布事务提交**之后**调用 `sidework.after_publish`；分配异常被捕获并记为 failed，不影响已发布班表。
  - `already_published` 的重复发布同样触发一次幂等补齐，作为进程中断后的自动恢复路径。
  - 显式恢复：经理 Sidework 页面检测「已发布班次 + 当天已启用 Section + 无成功 run」时显示生成/重试入口，`POST /api/sidework/assign` 幂等补齐；员工仍能看到已发布班次。
  - run 的失败记录与成功业务写入分事务，失败不会回滚发布。

### 提交、重做、审核

- `Submission(assignment, version, note, employee, created_at)`：同一分配版本递增。当前无审核或已退回/待审时允许再次提交（生成新版本）；已通过锁定（409）。新版本使旧版本不可再被审核。
- `Review(submission, decision ∈ approved|returned, reason, reviewer, created_at)`：每提交版本最多一条。退回必须附理由。
- 旧审核页面用旧的 `submission_id/version` 调用审核时，服务端发现不是该分配的最新版本返回 409 `stale_submission`，不得覆盖新提交。
- 状态：`unassigned` / `assigned` / `submitted`（已提交·待经理审核）/ `returned`（退回待重做）/ `approved`。待审、未分配不算漏做。
- 未提交（`assigned`/`unassigned`）可手动分配或改派；有提交后改派返回 409 `submitted_locked`，保留提交与证据。
- `Photo(file, kind=reference|evidence, uploader, template/submission, ...)`：存于 `data/media`，经 `/api/sidework/photo/<id>` 鉴权读取；参考图仅授权给被分配到对应任务的员工与经理/Owner，证据图仅上传者、对应员工与经理/Owner 可读。

## UI 入口、空态、错误、重试与成功

- 左侧导航：Manager 增加 Sidework、Reviews；Owner 增加 Sidework、Reviews（只读）；Employee 增加 My Sidework。沿用深炭绿左栏、暖白工作区、手机折叠菜单。
- Sidework：日期选择、当天 Section 勾选、模板配置、分配列表（Section → 时段）、待处理项手动分配、失败横幅与重试、改派（未提交）。英中状态文字。
- Reviews：同屏显示员工、任务标准、参考图、证据照片、备注；通过/附理由退回；完成后进入下一项；旧版本冲突显示提示并可读取最新。窄屏单列。
- My Sidework：按日期列出本人任务，先标准后照片/备注；手机可选择照片、填写备注并提交；提交中禁用重复；服务端确认后显示「已提交 · 待经理审核」；失败保留输入可重试；审核结果显示通过/退回理由并可重做。
- 44px 触控、≥16px 输入、键盘焦点、双语、长文本不横向溢出；图片上传失败保留可恢复输入。

## 已批准决定与待确认

已批准：发布后生成一次分配；重复/失败/重试幂等且保留人工调整；跨进程中断恢复路径；未提交可改派、已提交锁定；人工审核闭环；Owner 只读进度。

待确认：每人 Section 上限；已提交后的改派/撤销归属；Owner 直接审核或改派；正式门店时区/营业周/营业时段；跨午夜班次归属；照片长期存储与清理策略；敏感读取日志粒度。

## 验收

| 场景 | 步骤与预期 | 实际结果 |
|---|---|---|
| 两人全天 | 两名全天员工、启用 A/B（仅 Opening+Closing）：每人负责一个 Section 的 Opening 与 Closing | PASS：`test_two_full_day_employees_each_own_one_section`；浏览器 4 项分配、每人整段 |
| 早晚换人 | 早班 08–14、晚班 16–22：Opening 给早班、Closing 给晚班 | PASS：`test_early_late_split_by_actual_coverage` |
| 人手不足 / 覆盖不明 | 只有早班或无班次：Closing 进入待处理，经理可手动分配 | PASS：`test_insufficient_staff_is_unassigned_then_manually_assigned` |
| 不启用 Midshift | 当天无 Midshift 模板/未启用：不生成 Midshift 任务；启用后生成 | PASS：`test_midshift_only_when_task_exists` |
| 幂等与恢复 | 重复发布/刷新/重试不重复分配、不覆盖经理调整或员工提交；失败时班表仍有效；进程中断后显式重试补齐 | PASS：`test_repeated_publish...`、`test_generation_failure...`、`test_process_interruption...`、`test_explicit_recovery...`；浏览器重复发布与显式重试 |
| 完整闭环 | 经理 + 两员工：分配 → 提交 → 退回 → 重做 → 通过；版本与审核一一对应；旧审核页不能覆盖新提交 | PASS：`test_submit_redo_stale_review_and_approval`；浏览器提交/退回/重做/版本 3 通过 |
| 权限隔离 | 员工无法读取对方任务/提交/照片，不能调用经理审核/改派；Owner 只读 | PASS：`test_employee_sees_only_own_tasks...`、`test_owner_is_read_only...`；浏览器独立会话拒绝 |
| 记录与回归 | 全操作记录含真实操作者；重跑排班 31 项、Availability 37 项后端及两套浏览器回归；实际 Chromium 检查英中经理审核页与员工手机提交页 | PASS：89 项后端测试；Phase 1 浏览器 16 项/33 图；Phase 2 浏览器 13 项/15 图；Sidework 浏览器 13 项/9 图（英中审核页、员工手机提交页） |

完成后更新 context/current-state.md，记录实际命令、结果、截图和未验证项。
