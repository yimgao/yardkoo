# 第四阶段 · Owner Overview（待办、排定工时、操作记录与站内提醒）

## 目标与用户路径

Owner 登录后默认进入 Overview，一次回答三个问题：哪些事项需要处理、每人排了多少小时、谁做了哪些关键操作。Owner 可对明确选定的经理发送站内提醒并关联原事项；经理登录后看到提醒、打开对应记录并标记已读。本期为纯人工流程；AI 辅助与 Payroll 留待后续阶段。

沿用现有 Django / SQLite / Session / 服务端权限 / 双语 / 左侧导航。不部署、不提交、不推送。

## 范围与排除项

包含：Owner 默认页 Overview（保留 Schedule、Sidework、Reviews 只读入口；Manager/Employee 默认页不变）；按日期范围列出 Sidework 待分配、分配失败、待审核、退回待重做，每项带状态并链接到 Owner 有权查看的记录页；按员工汇总已发布班次的「排定工时」及构成明细；复用既有审计记录，Owner 按日期、人员、动作筛选并分页查看；站内提醒（发送、接收、打开、已读）。

排除：邮件、短信、AI 自动发送；提醒改变任何班表、分配或审核状态（本期提醒仅自身记录）；补造缺失的历史事件或字段（对已有记录如实回显）；草稿计入工时；跨午夜班次；审计留存/清理策略；重新提醒（已读后再次提醒同一事项）政策待决定；Owner 直接审核或改派仍待决定，本期维持只读。

## 角色、服务端权限与记录归属

| 角色 | 读取 | 写入 |
|---|---|---|
| Owner | Overview 汇总、排定工时、全部审计筛选、已发提醒的结果标记 | 选择经理发送站内提醒（仅此一项；业务记录只读不变） |
| Manager | 本人收到的提醒及对应记录页 | 标记本人提醒已读 |
| Employee | 无 Overview/提醒入口；访问接口 403/重定向本人页面 | 无 |

每次读取与写入在服务端检查登录、角色与归属：匿名 401，角色不符 403，他人提醒详情 404（不泄露存在性），停用账号沿用登录限制，POST 保留 CSRF。审计列表使用有界分页；汇总查询限制日期范围长度并有界返回。

## 数据规则与状态

### 待办事项（派生，不落库）

- 四类派生自既有 Sidework 数据：`unassigned`（`Assignment.employee` 为空）、`failed`（`AssignmentRun.status=failed`）、`submitted`（最新提交无审核）、`returned`（最新审核为退回）。按日期范围过滤，按日期排序；每类有界返回（每类至多 100 条并给出总数）。
- 每项含状态文字、构成信息（日期、Section、时段、任务、员工）与链接：待分配/失败 → 当天 Sidework 页 `/sidework/?date=`；待审核/退回 → `/reviews/?assignment=`。链接仅指向 Owner 有权查看的页面。
- 范围默认当前营业周；起止均必填且跨度 ≤ 31 天，非法返回 400。

### 排定工时（派生，不落库）

- 仅统计已发布班次（`Shift` 属于 `status=published` 的班表）在日期范围内的墙钟分钟差；草稿不产生 `Shift`，因此天然排除。页面明示「排定工时 / Scheduled hours」，说明日期范围、时区（开发配置 `America/New_York`）、计算口径（门店本地 HH:MM、同日无跨午夜段），并注明它不是薪酬工时，Payroll 另行独立规格。
- 按员工汇总总分钟并支持展开构成明细（日期、起止、班型、分钟）。无班次的启用员工显示 0；已停用但有已发布班次的员工如实列出并标记停用。

### 操作记录（复用既有 Audit）

- 不新增业务事件，仅复用已写入的审计。Owner 可按日期范围、人员、动作筛选，固定每页 50 条倒序分页；空结果如实显示空态。
- 条目显示时间、操作者（姓名与角色）、动作、对象、结果与已记录的 `details`（含前后值），原样回显；历史记录缺失的字段不补造。响应同时给出可选动作与人员列表供筛选。
- 对象可识别为 `week:`/`day:`/`assignment:` 时提供「打开关联记录」链接，其余按文字显示；链接目标仍受各页面权限约束。

### 站内提醒（新增 `Reminder`）

- `Reminder(sender, recipient=Manager, item_type ∈ assignment|day, item_key, item_label 快照, created_at, read_at, read_by)`，唯一 `(recipient, item_type, item_key)`。
- 发送：Owner 明确选择一名启用经理；事项必须真实存在（assignment 存在；day 存在失败 run），否则 400。发送成功记录 `reminder_send` 审计（含接收者与事项）；同一经理同一事项重复提交（含已读后重发）不产生新行，返回 `already_exists` 并如实记 `duplicate` 审计。
- 接收：经理仅见本人提醒；标记已读写 `read_at/read_by` 并记 `reminder_read` 审计；重复标记返回 `already_read` 且不再记审计。已读只代表看过提醒，原事项状态由实际业务操作决定。
- 提醒不写任何班表、分配、提交或审核数据；`item_label` 为发送时快照，用于提醒列表展示，不回填或改写业务记录。

## UI 入口、空态、错误与成功

- Owner 登录成功后重定向 `/overview/`；左侧导航为 Overview（默认高亮）、Schedule、Sidework、Reviews、Profile。Manager 导航增加 Reminders；Employee 导航不变。直接访问 `/` 时 Owner 仍进入排班工作区。
- Overview：日期范围选择与应用；待办四类分组与状态文字；每项提供打开链接与「提醒经理」选择+发送，已提醒的经理如实显示；排定工时表与可展开明细；审计筛选、分页与空态。英中状态文字。
- Reminders（Manager）：未读在前，显示事项快照、发送者、时间、打开原事项链接与标记已读；空态明确「暂无提醒」。
- 错误恢复：非法范围/筛选返回 400 并保留已输入筛选；网络失败提示重试；提醒发送失败不改变任何显示状态。44px 触控、≥16px 输入、键盘焦点、长文本不溢出、桌面/手机布局。

## 已批准决定与待确认

已批准：Owner 默认页 Overview；待办/工时/审计全部只读派生；站内提醒闭环与防重复提交；已读仅代表看过；草稿不计入排定工时；审计复用不补造。

待确认：已读后再次提醒同一事项的政策；审计留存与清理；敏感读取日志粒度；正式门店时区/营业周/营业时段；跨午夜班次；邮件/短信渠道；Owner 直接审核或改派。

## 验收

| 场景 | 步骤与预期 | 实际结果 |
|---|---|---|
| 默认页与权限 | Owner 登录落在 Overview；Manager/Employee 默认页不变；Overview/汇总/审计/提醒接口对 Manager、Employee、匿名分别重定向/403/401 | PASS：`test_landing_pages_and_role_redirects`、`test_overview_api_permissions`；浏览器 4 角色真实登录与页面重定向 |
| 待办与链接 | 构造待分配、失败 run、待审核、退回各至少一项：分类、状态、链接正确且 Owner 可打开目标页；范围过滤与空态正确 | PASS：`test_todo_groups_links_and_range`、`test_todo_range_validation`、`test_todo_shows_existing_reminders_and_managers`；浏览器四组各 1 项并实际打开链接 |
| 排定工时 | 固定班次核对每人工时与明细；另一周只存草稿不发布，确认不计入；0 小时与停用员工如实显示 | PASS：`test_hours_counts_published_shifts_only`（草稿周不计入）、`test_hours_lists_zero_and_inactive_employees`；浏览器核对 21h/12h 与 3 段明细 |
| 审计筛选 | 按日期、人员、动作筛选正确；分页与空态正确；details 原样回显不补造 | PASS：`test_audit_filters_pagination_and_honest_details`、`test_inactive_actors_still_listed_and_filtered`；浏览器筛选/60 条分页/空态/打开关联记录 |
| 提醒闭环 | Owner 选定经理发送；重复提交不产生重复提醒；经理收到并可打开原事项、标记已读；其他经理与员工无法读取该提醒；提醒不改变任何业务状态 | PASS：`test_remind_send_dedup_and_item_validation`、`test_remind_day_item_uses_failed_run`、`test_reminder_visibility_read_and_isolation`；浏览器发送/重发不重复/经理已读/第二经理仅见本人/员工 403 |
| 记录 | `reminder_send`（sent/duplicate）、`reminder_read`（read/already_read）审计含真实操作者；与业务写入同事务 | PASS：上述测试断言审计操作者、接收者、事项与幂等；数据库读回验证 |
| 回归与界面 | 重跑前三阶段后端与三套浏览器回归；实际 Chromium 检查 Overview 与 Reminders 英中桌面及手机布局；截图如未人工查看则明确标注 | PASS：101 项后端测试（31+37+21+12）；Phase 1 16 组/33 图、Phase 2 13 组/15 图、Phase 3 13 组/9 图、Overview 11 组/7 图全部通过且无 JS 错误；英中桌面与手机截图已生成，**未做人工视觉检查，待视觉评审** |

完成后更新 context/current-state.md，记录实际命令、结果、截图和未验证项。

### 验证说明

- 浏览器验收中第三天的失败 `AssignmentRun` 为展示夹具（真实失败无法在运行中的服务进程内触发）；真实失败路径由第三阶段后端测试以异常注入覆盖。
- 第四阶段验证发现并修复一个第三阶段遗留缺陷：Owner 打开 Sidework 页面时前端脚本因 `#save-day` 仅存在于经理页面而崩溃，页面停留在加载态。该缺陷当时未被第三阶段浏览器脚本覆盖（Owner 从未实际打开该页）。
