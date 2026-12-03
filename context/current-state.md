# 当前状态

## 2026-11-27 · 员工周选择改为月历

- My schedule（员工）的日期框替换为「Open calendar」按钮，弹出周一开头的月历；选择任一天即选中所在的周（周一至周日），并沿用原有 `#week` change 流程。经理页面仍是原日期框。
- 实现：`static/week-calendar.js`（员工页面检测 `#app[data-manager=false]`，仅隐藏原 `#week` 输入框，不改 `app.js` 周切换逻辑）；样式为 `app.css` 末尾的 `.wc-*` 块。
- My availability 目前只显示下周（规格如此），没有日期框，因此未加日历；如需浏览其他周需先确认规格。
- 验收脚本：`set_week()` 辅助函数替代隐藏输入框的 `fill`；ux 增加一条真实点击日历的检查（打开、切月、点选，整周高亮）。
- 验证：ux 15/8、ui 16/33、availability 13/15、sidework 13/9，无 JS 错误；已看过日历截图。

## 2026-11-27 · 员工排班只显示有班的日子；班型时间更新

- My schedule（员工）只列出有已发布班次的日期；整周无班时显示「No published shift this week.」。经理视图仍显示整周七天。
- 日期与周范围统一英文（原先中文账户显示「11月23日周一」）。
- 班型时间（owner 确认）：Morning 11:30–17:00；Night 17:00–22:00；Double 12:00–22:00，周五/周六 12:00–23:00。通过 `planning.save_type` 写入两个数据库（审计记录；is_demo 清零）。
- 新增迁移 `0008_shifttype_fri_sat`：`ShiftTypeTime.fri_sat_start/fri_sat_end`（可空）。前端按日期取时间（Availability 与经理排班菜单/拖拽）。
- 已发布或草稿中已存在的班次时间不被改写。
- 验证：后端 124 项；ui 16/33、availability 13/15、ux 14/8、sidework 13/9，无 JS 错误。

## 2026-11-28 · 员工账户（新增与停用）

- 决定：首次密码由 Owner 或 Manager 设置，连同用户名交给员工；不新增认证方式。界面仅英文。
- 后端 `schedule/accounts.py`：列出员工、新增员工（Employee 角色）、停用/重新启用。用户名 3–30 位字母、数字、`._-`，大小写不敏感唯一；首次密码至少 10 位（全局 `AUTH_PASSWORD_VALIDATORS` 仍为空，未改动现有账号）。停用即 `is_active=False`，登录被拒绝；历史记录保留。审计记录 `account_create` / `account_deactivate` / `account_activate`，不含密码。
- 接口 `/api/accounts`（Owner、Manager；Employee 403）；页面 `/accounts/`，导航「Employees」位于 Reviews 之后。
- 未做：员工首次登录后强制改密码（当前没有改密码页面）；重设他人密码；编辑姓名；Owner/Manager 账户的管理。
- 验证：后端 133 项通过（新增 8 项账户测试）；浏览器流程：经理新增员工 → 新员工登录成功 → 停用后登录被拒绝 → 重新启用恢复。截图已生成，未做人工复核（布局已修正表单对齐）。

## 2026-12-02 · 登录页改版（方案 A：居中单栏）

- 布局：去掉左侧深绿分栏，全页居中单栏（桌面/手机统一）；背景米白 `#F6F4EE` + 顶部柔和墨绿/暖金径向微光；卡片上方品牌头（深绿圆角徽标「Y」+ Yardkoo 字标 + `Store Operations`）。
- 卡片：`max-width 420px`、白色、圆角 18px、浅边框 `rgba(32,42,36,.08)`、双层柔和阴影；标题保留 Welcome back，副标题改为 `Sign in to view your schedule and checklists.`
- 输入：边框 `#D4DBD0`、圆角 10px、高 46px；`:focus` 墨绿边框 + `0 0 0 3px rgba(47,82,40,.14)` 光晕（全局 `:focus-visible` 描边保留，不覆盖）。
- **自动填充修复**：`input:-webkit-autofill`（含 hover/focus）用 `box-shadow 0 0 0 1000px #FAFBF9 inset` + `-webkit-text-fill-color:#202A24` 覆盖 Chrome 浅蓝底。
- Password 显隐：新增 `static/login.js`（纯展示逻辑）——`#password-toggle` 文本按钮（Show/Hide），`aria-label`/`aria-pressed` 随状态切换；键盘可达（Tab 序 username → password → toggle → Sign in）。
- 底部文案：生产显示 `Need an account or password reset? Ask your manager.`；仅 `DEBUG` 时保留 Local demonstration 标注（视图传 `demo=settings.DEBUG`）。
- 认证、CSRF、限流、字段名与 DOM id（username/password/login-error）完全未动；`aria-invalid` 条件沿用 `error or throttled`。
- 修复：`.login-main` 需显式重置全局 `main` 的侧栏左边距，否则卡片偏右 116px。
- 版本：`app.css`/`login.js` → `login-9`（base.html 与 login.html 同步）。
- 验证：后端 170 项通过；`login_ui_verify.py` 14 组通过（新增密码显隐交互、样式表含 autofill 覆盖两条；桌面断言卡片居中、手机断言统一品牌头）。截图 `test-results/login/login-*-login9.png` 未做人工视觉复核，待评审。

## 2026-12-02 · 部署准备包（VPS + Caddy + gunicorn 单 worker）

- 决定：单台美东 VPS（Ubuntu + Caddy 自动 HTTPS + systemd + cron）；时区 America/New_York；周起始默认周一（上线前最后确认一次）；域名为占位，手册用 `ops.example.com`。
- 新增 `deploy/`：`env.example`（全部生产环境变量与注释）、`yardkoo.service`（gunicorn **--workers 1 --threads 4**，绑定 127.0.0.1:8000，EnvironmentFile 注入环境）、`Caddyfile.example`（自动 HTTPS，/static/* 直读磁盘，其余全部反代；data/ 永不暴露）、`backup.sh`（SQLite **热备份** `sqlite3 .backup`（无 sqlite3 时回退 Python backup API）+ `data/media` + 本地滚动 14 天 + 可选 rclone 异地副本，含 integrity_check 日志）、`cron.example`（每日 03:30 备份、04:15 purge_photos）。
- 新增 `docs/DEPLOY.md`：从服务器加固到恢复演练与 10 条冒烟清单的完整手册；明确单 worker 原因（进程内登录限流 + SQLite 单写者）。
- 新增 `manage.py bootstrap_owner`：生产空库创建首个 Owner（提示输两遍密码或 `--password-stdin`；审计记录为 System/bootstrap，密码不落日志）。**不运行 seed_demo，生产无演示账号。**
- 依赖新增 `gunicorn==27.0.1`。
- 备份脚本已在运行中的演示库实测：`integrity_check` ok、逐表行数与在用库一致、media 完整入档（4.8 MB 快照）。
- 后端 170 项通过（新增 bootstrap_owner 2 项：可登录+审计、重复/弱密码/非法用户名拒绝）。

## 2026-12-01 · 评审收尾（README 启动命令、ALLOWED_HOSTS、限流可达性）

- 评审发现三处收尾问题，已修复：
  1. README 三处启动/验收命令补 `YARDKOO_SERVE_STATIC=1` 并加说明（否则按文档启动静态文件 404）。
  2. `ALLOWED_HOSTS` 对每个 host 做 `.strip()`（原仅过滤空项，带空格的域名会 400）；带空格环境变量已实测。
  3. README Owner Overview 段落「Owner 直接审核/改派待决定」残留已改为与 Sidework 一节一致；`login.html` 限流提示时输入框同样 `aria-invalid` + `describedby`。
- 新增登录限流的真实浏览器检查（`login_ui_verify.py`，共 12 组）：每次运行用独立一次性用户名连续失败 10 次，第 11 次正确密码返回 429、显示 Too many attempts、两个字段 aria-invalid。注意点已注释：重渲染表单为空需重新填写；响应监听需保留至断言（提前移除会与最后一次 POST 的响应事件竞态）。
- 验证：后端 168 项通过；login 12/6、ui 16/33 通过，无 JS 错误。

## 2026-11-30 · 上线优化清单（P0–P3）

**P0 缺陷与并发加固**
- 周月历「今天」改用浏览器本地日期（原 UTC 跨天错位）。
- `purge_photos`：数据库行与审计先提交，磁盘文件改由 `transaction.on_commit` 删除（回滚不再产生孤儿记录）；测试用 `captureOnCommitCallbacks(execute=True)` 驱动。
- 删除 `activity.py` 不可达死代码（availability_reset 分支 return 后两行残留）。
- `services.save()` / `publish_committed()` 对 `Schedule` 加 `select_for_update()`（SQLite 下无操作，PostgreSQL 下生效）。

**P1 性能**
- `sidework.py` 批量序列化：新增 `serialize_assignments()`（提交、审核、照片、参考图、员工各一次查询组装全部任务）与 `_reference_map()`；`templates_data()` 用 `Prefetch` + 一次参考图查询。`assignment_data()` 保留单对象路径、返回结构逐字段不变。新增查询数测试：day/mine/reviews 在数据翻倍后查询数完全不变（ceiling 12/8/7）。
- `validate_rows()` 员工集合一次查询，替代逐行 `exists()`。
- 迁移 `0013_audit_shift_indexes`：Audit（at；object,-at；action,at）与 Shift（date；employee,date）索引，两库已应用。

**P2 生产配置（默认本地体验不变）**
- `ALLOWED_HOSTS` 读 `YARDKOO_ALLOWED_HOSTS`（逗号分隔，默认不变）。
- `YARDKOO_SECURE_COOKIES=1` 开启 Secure Cookie、HTTPS 重定向、一年 HSTS、代理 SSL 头。
- Django 托管静态文件仅在 `DEBUG` 或 `YARDKOO_SERVE_STATIC=1` 时挂载；验收服务已按后者启动。
- 登录限流：同 IP+用户名 15 分钟内失败 10 次 → 429（`login.html` 显示 Too many attempts）；成功登录清零计数；默认本地内存缓存（多进程部署需共享缓存后端）。新增 4 项测试（锁死正确密码、窗口过期恢复、成功清零、他人不受影响）。

**P3 一致性**
- 文档对齐 Owner Sidework 写权限（README、architecture.md、missing-features 1.4）；代码与测试未动。
- Profile 移除语言切换表单（纯英文界面），`profile` 视图改为只读 GET；`ui_verify` 语言矩阵改经 ORM 设置账户语言，`ux_ui_verify` 设置项检查保留头像菜单/Esc 焦点。

验证：后端 168 项通过（+1 查询数、+4 限流）；浏览器 login 11/5、ui 16/33、ux 17/8、availability 14/15、sidework 13/9、prescreen on 11/7、responsive 全过；`makemigrations --check` 无待生成；`node --check` 通过。

## 2026-11-30 · Availability 一周一交＋经理 Reset；三端响应式审计

- **政策（负责人 2026-11-30 决定）**：员工每周只能提交一次 Availability；首次保存即锁定（`Availability.locked`，迁移 0012 两库已应用）。员工页面显示「submitted」状态并只读（日期格、编辑区、保存全部禁用，Reload latest 保留）。
- **经理/Owner Reset**：`POST /api/availability/reset`（Manager/Owner；员工 403）。解锁该员工该周（版本 +1），员工可修改并再次提交，提交后再次锁定。无记录返回 404 `not_found`。全员看板每人显示 Locked/Open 状态胶囊，锁定行提供 Reset 按钮（确认后执行）；审计 `availability_reset`（含员工姓名），活动日志翻译为「reset …'s availability for the week of …」。
- 保存接口：锁定记录返回 409 `availability_locked`（优先于版本检查）。**行为变化**：原「两客户端乐观冲突（stale_version）」场景在新政策下表现为锁定拒绝——验收脚本已改为验证「迟到提交被锁定拒绝、本地输入保留」。
- 旧数据说明：迁移前已有的 Availability 记录 `locked=False`，员工仍可编辑，下一次保存起按新政策锁定（一次性过渡，正式上线用全新库无此问题）。
- **三端响应式审计**：新增 `scripts/responsive_check.py`——Owner/Manager/Employee × 全部页面 × 手机 390 / iPad 834 / 桌面 1440，检测页面横向滚动与越界元素（忽略移出屏幕的收起侧栏），54 张截图存 `test-results/responsive/`。两轮结果：全部通过，无溢出。员工周月历弹层单独检查通过。附带修复：排班周切换竞态同类问题在 Availability 看板页也存在（busy 吞掉切周），已同样改为排队执行。
- 验收脚本适配：`availability_ui_verify.py` 在多次保存之间调用经理 Reset（含页面刷新），新增两条检查（锁定+看板 Reset）；`times()` 改读日期格 aria-label（只读，兼容锁定页）；迟到提交检查改为锁定语义。`ux_ui_verify.py` 首次保存后断言 submitted/禁用，清除前经理 Reset；渲染检查改为只读断言。
- 验证：后端 163 项通过（新增锁定 2 项）；浏览器 availability 14/15、ux 17/8、sidework 13/9、ui 16/33、prescreen on 11/7 全部通过；responsive 全过；无 JS 错误。截图未做人工视觉复核（54 张响应式截图待人工评审）。
- 静态版本：`app.css`/`availability.js`/`availability-board.js`/`week-calendar.js` → `lock-1`。

## 2026-11-30 · Checklists 五项改进（负责人批准全部实施）

1. **照片内容校验**：上传必须通过 Pillow 解码校验（PNG/JPEG/GIF/WEBP），仅有图片签名的假文件返回 `invalid_photo`。新增依赖 `pillow==13.0.0`（uv add）。测试夹具全部改用真实 1×1 PNG。
2. **按天复制启用分区**：`/api/sidework/day-sections` 支持 `copy_from`（源日期需已有配置，否则 404 `source_not_configured`；沿用目标日版本冲突检查）。经理端「Copy enabled sections from」控件。审计记录 result=copied 与源日期。
3. **一个分区一个时段允许多个任务**：删除 `unique_section_slot_template` 约束（迁移 0010，两库已应用）。同一时段多任务在一次生成中归同一人；规格原「每槽仅一模板」按负责人决定作废。
4. **员工新任务角标**：`Account.checklists_seen_at`（迁移 0011）；上下文处理器 `schedule.context.checklists_new` 统计「上班日且 created_at 晚于已读水印」的分配数，侧栏 My checklists 显示红色数字角标；打开该页即标记已读。Assignment 原有 `created_at` 直接复用。邮件/短信渠道仍未做。
5. **证据照片保留期**：`YARDKOO_PHOTO_RETENTION_DAYS`（默认 90，0=禁用）；管理命令 `manage.py purge_photos [--days N]` 仅清理超期 evidence 照片（参考图保留），删除存储文件并记 `photo_purge` 审计（System）。无后台任务，需外部调度。
- 员工任务排序修正顺带完成：Opening → Midshift → Closing（原字母序打烊在前）。
- 前端提示更新；静态版本 `app.css`/`sidework.js`/`my-sidework.js` → `five-1`。
- 验证：后端 161 项通过（新增 5 项：假图拒绝、复制日、多任务、角标、清理命令）；浏览器 sidework 13/9、ux 17/8、availability 13/15、ui 16/33、prescreen on 11/7 全部通过，无 JS 错误；复制控件另做浏览器实测（2 个分区复制成功、未配置源被拒）。截图未做人工视觉复核。

## 2026-11-29 · Availability 独立页面；员工 checklist 仅显示当天上班且已分配的任务

- **Availability 独立页面**（接上一条）：`/availability/`（`templates/availability_board.html` + `static/availability-board.js`），Manager/Owner 导航「Availability」位于 Schedule 之后；全员 × 周一至周日周表、上一周/下一周与月历切周、点姓名弹窗、状态徽标「N of M provided」。排班工作区移除整周表，保留点格子/班次的当天参考与点姓名弹窗（回退单员工接口）。`week-calendar.js` 改为 `data-week-calendar="true"` 显式开启（员工页自动）。Employee 访问 `/availability/` 重定向到 `/my-availability/`。
- **员工 checklist 显示规则**（负责人决定）：`mine_data` 仅返回「当天有已发布班次（Shift.employee + schedule.status=published）且任务已分配给本人」的任务；否则页面为空。页面说明与空态文案已说明该规则。经理日视图不受影响；人工改派给当天没排班的员工仍被允许（该任务不会出现在员工端）——是否禁止该改派待确认。
- **切周竞态修复（应用缺陷）**：`load()` 的 busy 保护会吞掉与首次加载并发切周请求，随后完成的重渲染把日期框重置回旧周；网格停留旧周而输入框显示新周。`app.js` 现将并发切周目标排队（`queuedWeek`），当前加载完成后自动执行。此缺陷是历次「冷启动偶发失败」的根因。
- 验收脚本：`set_week`/`select_week` 改为校验 `#range` 渲染文本而非输入框的值（吞掉时值仍为设置值，不可信），最多重试 5 次；`sidework_ui_verify` 的 Owner 断言改为「可管理、重复审核 409」；`prescreen_ui_verify` 的 System 断言改为新文案「System photo pre-screen」，删除不再显示的 `submission:` 断言。
- 验证（2026-11-29）：后端 155 项通过（新增 board 页面角色 1 项、mine 显示规则 1 项）；浏览器全部通过——ux 17/8（新增独立页面与姓名弹窗检查）、availability 13/15、sidework 13/9、ui 16/33、prescreen on 11/7；无 JS 错误。截图未做人工视觉复核。清理了 ui-test 库中此前流程遗留的两个测试账号及其班次/审计。
- 静态版本：`app.js` → `board-2`，`week-calendar.js`/`availability-board.js`/`my-sidework.js` → 各自 `board-1`/`shiftgate-1`。

## 2026-11-29 · 全员周可用时间表；点姓名查看整周；未填写=不能上班

- **政策更新（负责人 2026-11-29 决定）**：未填写的日期按「不能上班」显示与对待，取代原「未填写不等于不可工作」（specs/02-availability.md 第 27 行附近及旧模板文案；规格文件尚未改写，README 已更新）。
- 后端 `schedule/availability.py::board`：Manager/Owner 一次读取全部在职员工的周可用时间（`/api/availability/board?week=`，Employee 403）。停用员工不列出。
- 排班工作区（Manager/Owner）：
  - `#availability-board`：全员 × 周一至周日表格，每格显示 `HH:MM – HH:MM` 或「Cannot work」，随周切换自动刷新（缓存每周边界 `loadBoard(true)`）。
  - 点排班表或周表中的员工姓名 → `#employee-week` 弹窗显示该员工整周每天的时间或「Cannot work」（周表数据直接取用；不在周表中的停用员工回退单员工接口）。
  - 点格子/班次的单日参考文字改为「Cannot work (no availability set)」。
- 员工端 `my_availability.html` 提示改为「Days without times count as not available to work.」
- 版本号：`app.css`/`app.js` → `board-1`。
- 验证：后端 153 项通过（新增 board 2 项）；ux 16/16（新增全员周表与姓名弹窗检查）、availability 13/13，无 JS 报错。截图 `test-results/calendar/availability-board(-dialog).png` 未做人工视觉复核，待评审。

## 2026-11-28 · 账户增删改查与 Owner 管理经理；老板活动日志

- 账户（`schedule/accounts.py`，页面 `/accounts/`，导航「Accounts」）：Owner 可新增、编辑、重设密码、停用/重新启用、删除 Manager 和 Employee；Manager 仅可管理 Employee。Owner 账号不在此页管理。
- 删除：只能删除已停用且没有任何历史记录（班次、提交、审计等外键均为 PROTECT）的账号；有历史返回 409 `has_history`，应保持停用。
- 重设密码会结束该员工已有的登录会话，并记录 `account_password_reset`（不含密码）。编辑记录 `account_update`，删除记录 `account_delete`。
- 未做：员工首次登录强制改密码；员工自行改密码页面；Owner 账号管理。
- 老板活动日志（Overview → Activity log）：`schedule/activity.py` 把每条审计记录翻译为英文句子（如「Jamie Park (Manager) published the schedule for the week of Nov 30, 2026」）；上方按人汇总（操作次数、最近时间），点击即筛选该人的全部操作；可按人、按动作筛选，日期沿用页面范围；原始细节仍可展开。系统记录显示为 System。
- 审计 API `/api/overview/audit` 的 `filters.actions` 改为 `{value, label}`，`entries` 新增 `summary`，并新增 `people`。
- 验证：后端 150 项通过（新增 test_activity 5 项、账户 Owner/Manager 权限与删除 6 项）；浏览器检查日志句子、按人筛选、无 JS 报错。截图已生成，未做人工视觉复核。
- 未验证：删除、重设密码的浏览器操作在本轮 UI 修改后未重新跑完整流程。

## 2026-11-27 · 证据照片可选／必填

- 任务模板与分配快照新增 `photo_policy`（`optional` / `required`，默认 `optional`，保持既有数据行为不变）。迁移 `0009_photo_policy` 已应用到两个数据库。
- 服务端：`/api/sidework/tasks` 保存时校验取值（非法返回 `invalid_photo_policy`）；`/api/sidework/submit` 在 `required` 且本次无照片时返回 `photo_required`（400），不产生提交记录。
- 经理端任务表单新增「Photo evidence」选择框（Optional / Required），任务列表显示「Photo required / Photo optional」。
- 员工端：证据行显示「Photo: required / optional」；上传区标题标明 required；必填且无照片时提交前即提示。
- 快照语义：修改模板只影响之后新生成的分配，已生成分配保持原要求（与证据文字一致）。
- 权限：仅 Manager 可编辑任务（既有规则）；Owner 仍为只读。若要 Owner 也能设置，需要确认并修改权限规则。
- 验证：后端 125 项通过（新增 `test_photo_policy_required_blocks_photo_less_submission_and_optional_allows_it`）；sidework 13/9 通过；浏览器检查员工必填提示正常。
- 已知问题（未修改）：上传接口仅校验 MIME/扩展名，未校验真实图片内容；测试数据中存在假图片文件，因此部分缩略图显示为破损。需要单独决定是否加图片内容校验。

## 2026-11-27 · My checklists 布局与动效

- 顶部新增进度条：「N of M approved」，宽度随已通过比例平滑过渡（`role=progressbar`）。
- 卡片：日期/班次/时段小字 + 任务标题 + 状态标签同一行对齐；标准、证据要求、参考图保持在左侧；备注、照片上传区（虚线框，点击即选图）、提交按钮在右侧。
- 动效仅 CSS：卡片错峰淡入；已通过卡片变淡；提交成功后卡片短暂高亮；提交中按钮显示「Submitting…」。系统开启「减少动画」时全部关闭。
- 接口、权限、版本冲突与验收文字未改；静态资源加版本号 `checklists-1`。
- 验证：sidework 13/13、prescreen on 11/7，无 JS 错误；已看过「已通过」状态截图，待提交状态的上传区未经图像复核。

## 2026-11-27 · Availability 独立页面 ＋ My checklists 改名

- 员工 Availability 从 My schedule 拆出，新页面 `/my-availability/`（`templates/my_availability.html`，`schedule/views.py::my_availability_page`，仅 Employee 可访问，其他角色重定向到 `/`）。侧栏员工导航顺序：My schedule → My availability → My checklists。
- My schedule 页面只保留经理侧的 Employee availability 参考说明，不再加载 `availability.js`。
- 「My sidework」改名为「My checklists」：侧栏、页面标题、员工今日卡片标题。路由 `/my-sidework/` 与接口 `/api/sidework/*` 未改名。
- 日期中的星期与月日改为英文（原先 zh 账户显示「周一」，违反英文界面约定）。
- 验证：后端 124 项通过；availability 13/15、ux 14/8、sidework 13/9，无 JS 错误。截图未做人工复核。

## 2026-11-27 · 员工 Availability 界面简化

问题（用户截图反馈）：每日卡片标题显示 "Not provided" 而缺少周几与日期；Start/End 标签与输入框错位；自定义时间框在每行常驻展开。

- 第二轮（用户反馈“不喜欢每日卡片”）：改为一周 7 个日期按钮的日历（`#availability-days`，每格显示周几、日期、已填时间与小圆点）。点击某一天，下方 `#availability-editor` 显示该天的编辑区：Morning/Night/Double 班型、Custom（展开 Start/End）、Clear。移除 “Use these times” 按钮，Custom 输入框改为上下排列的标签，修改即同步。保存仍是整周一次提交，同日一段，服务端校验与版本冲突不变。
- `static/availability.js`：`el()` 调用多传空字符串导致文字丢失（`app.js` 同类 5 处一并修复，全部 JS 已 `node --check`）。
- `static/app.css`：Availability 样式为末尾的 `.avail-*` 块（日历格、编辑区、移动端 7 格紧凑布局）。
- 验收脚本：`availability_ui_verify.py` 增加 `pick()`/`custom()`/`times()`；`ux_ui_verify.py` 改用 `.avail-day-tile` 与 `#availability-editor`，时间断言读取日历格的 `aria-label`。
- 验证（2026-11-27）：availability 13/15、ux 14/8，无 JS 错误；桌面截图已看过布局正常。移动端截图未人工复核。
- 注意：`base.html` 的 `app.css` 链接未带版本号，老用户可能仍看到旧样式，需强制刷新。
- 未改动：`schedule/availability.py` 业务与权限逻辑、接口契约。未提交、未推送、未部署。

## 2026-11-27 · 界面中文移除（仅用户可见文字）＋ 收尾验证

范围（用户确认）：只删模板与前端 JS 中用户可见的中文文字，全部改为英文；文档、规格与数据不动。

- `templates/*.html`：删除全部 `user.language == 'zh'` 分支与散落中文，固定英文；`login.html` 重写为纯英文。Profile 保留 en/zh 两个语言选项，zh 的显示名改为 `Chinese`（存储值不变）。
- `static/*.js`：365 处 `t(英文,中文)` 收敛为单参数英文（解析器逐条改写，非正则盲删）；残留两处手改。界面已无中文；`zh` 变量仅影响 `lang` 属性与日期本地化格式。
- `schedule/models.py`：语言选项显示名 `中文`→`Chinese`，迁移 0007，两库已应用。
- 8 个浏览器验收脚本同步改为英文断言（含登录按钮 `Sign in`）。
- **过程缺陷（已修复）**：清理脚本在 `profile.html` 的 zh-only 块上误删了 `<option>` 标签内部结构，随后恢复又叠加在坏文件上，导致「Save language」按钮消失、`ui_verify` 失败。已重写模板并全量回归。另确认：`--noreload` 下 Django 缓存编译模板，改模板必须重启服务，本次已按此重跑。
- 保留非界面中文：`prescreen.py` 分析关键词 `特写`（行为输入，删除会改变规则）与对应测试夹具；`scripts/` 与界面 JS 已零中文。
- **政策分歧待确认**：specs 01–07 与 `ui-context.md` 仍规定双语界面，现界面为英文为主；zh 选项保留但仅改变 `lang` 与日期格式。需决定：恢复双语 / 移除 zh 选项 / 更新规格。

验证（2026-11-27）：后端 124 项通过；浏览器全部通过——login 11 组/5 图、ui 16/33、availability 13/15、sidework 13/9、overview 14/9、prescreen off 1/1 + on 11/7、ux 14/8；无 JS 错误。截图未做人工视觉检查，待评审；非真机 Safari。

## 2026-11-23 · 登录页调整（仅登录页）

范围：只修改 `templates/login.html` 与 `static/app.css` 中登录页专属规则；未改动排班、Availability、Sidework、Overview、导航、视图或认证逻辑。

- 桌面：左侧深绿品牌面板（文字 Yardkoo 与既有「门店工作区」文案）+ 右侧登录卡片；背景 `#F8F6F0`（仅登录页）。手机：紧凑品牌 Header + 登录表单，390×844 首屏可见完整表单与按钮。
- 错误提示改为紧贴密码框下方并标记两个字段 `aria-invalid`，文案仍是通用错误（不泄露账号是否存在）。
- 自动填充属性 `autocomplete=username/current-password` 与 `name` 保留；不隐藏输入框。
- 预填核对：渲染 HTML 中用户名、密码输入框无 `value`，唯一 `value` 为每次请求的 CSRF 隐藏字段。截图里的 `alex.demo` 与已填密码来自浏览器自动填充，不是页面硬编码。
- 颜色：主色沿用项目 token `#305020`（全应用 16 处使用）。候选 `#354A21` 与白字对比 9.75:1，可用，但会分叉品牌主色，需全局统一决定后再改。输入框边框改为项目既有 `#66745f`（白底 4.97:1），原 `#aeb7aa` 仅 2.07:1。
- PIN 快捷登录：代码、模板与文档中均不存在该流程，未实现也未伪造切换入口。新增认证方式需单独批准。

素材：项目内没有已确认的官方 Logo 或真实门店/菜品照片（`static/` 无品牌资源；`data/media` 仅为 Sidework 测试上传，不可用于品牌）。左侧面板因此不放图片。预期路径：`static/brand/yardkoo-logo.svg`（官方授权 Logo）、`static/brand/login-hero.jpg`（已授权的真实门店或菜品照片，建议 ≥1600px 宽）。素材到位后在 `login.html` 左侧面板加一行即可。

验证：`scripts/login_ui_verify.py` 11 组通过、5 张截图（`test-results/login/`）；`ui_verify.py` 16/33 通过；后端 124 项通过；无 JS 错误。截图未做人工视觉检查，待评审。未在真机 Safari 验证。

## 2026-11-21 · 第七阶段 排班体验升级（头像菜单、七行可用时间、周表操作与模板、整体 UI 统一）

沿用现有 Django / SQLite / 服务端模板 / 原生 JS；未部署、提交或推送，项目目录当前不是 Git 仓库。前六阶段记录保留在下方，状态以本节为准。本轮基于用户提供的两张截图（侧栏账户区、员工 Availability 表单；本会话模型无法查看图像，已按其对应组件定位）重构真实页面。

### 规格与实现

- 规格：../specs/07-scheduling-ux.md。先写规格再实现；验收表与「验证说明」已按实际结果回填。
- 新增 0006 迁移：`ShiftTypeTime(kind, start, end, is_demo, updated_by)`、`ShiftTemplate(name, start, end, created_by, active)`、`WeekTemplate(name, rows=[day_offset,employee,kind,start,end], created_by, active)`；`Availability` 与既有表不变（本就保存具体时间，旧数据原样兼容）。`schedule/planning.py` + `/api/shift-types|shift-templates|week-templates`（写入 Manager/Owner；班型时间全员可读）；审计 `shift_type_save`/`shift_template_save`/`week_template_save`/`week_template_apply`。`seed_demo` 加入演示班型时间（early 07–15 / late 15–23 / full 08–20，`is_demo=true` 界面标注「demo/演示」，经理/Owner 修改后转正式且不回溯已填记录）。
- 头像即设置入口：`base.html` 账户行改为按钮+弹出菜单（个人资料与设置、退出登录），`shell.js` 增加键盘（Enter/方向键/Tab 循环/Esc）与焦点返回；导航移除单独的 Profile 项；三角色、桌面/iPad/手机折叠菜单均验证。
- 员工七行可用时间：`availability.js` 全部重写——行=星期+日期+班型+具体时间；Morning/Night/Double 一键按 `ShiftTypeTime` 填入具体时间，Custom 直接编辑（输入框为可见真相来源，收起的行回退已确认数据），Clear 显示「未填写」；手机点行展开并可「下一天」，多天统一保存；去掉自动大横幅，改为小状态与短暂成功提示。
- 经理周表 spreadsheet：`app.js` 全部重写——sticky 表头/首列；点空格=菜单新增（班型/具名班次模板/自定义）；点班次=编辑时间/移动到/复制到/删除；拖拽=移动（Alt/Cmd=复制），拖模板入格；拖到已占用格高亮为无效并说明原因、原状保留；点选格子即在 `#availability-reference` 显示该员工当天可用时间（已填且匹配/超出已填时间/尚无信息，仅提示不禁止）；状态徽章区分 Unsaved changes/Draft saved/Published（zh 对应）；触控等价=点班次→移动到/复制到→点目标，无确认弹窗。
- 模板：班次模板面板（早/晚/全天 chips + 具名自定义 + 停用）；整周模板另存**已保存**的周，套用预览列「将新增/目标格已有保留/已停用跳过/可用时间提示（仅供参考不禁止）」，取消零变更，确认按目标当前版本一次保存（409 需「刷新预览」重取），重复套用 no_additions 零版本变更；模板只复制排班安排，不触碰发布/Sidework/审核/提醒。
- 员工首页新增「今日」卡片（今日已发布班次、今日 Sidework 任务与状态、下一项待办）；页面开发说明与测试设置标注已移除，空间留给操作。

### 文档差异、缺陷修复与输入边界

- 班型时间来源核对结论：项目内早/晚/全天此前**没有**可信时间配置（旧 UI 明确「班型不自动填时间」）；Sidework Opening/Closing 窗口按用户要求未挪用；`ShiftTypeTime` 为新唯一来源，员工填报与经理周表同源读取，具体时间在保存时按所选日期做既有 DST 校验。
- 本轮修复的真实缺陷：`app.js` 顶层给经理页独有元素绑定事件导致员工页崩溃；菜单 `replaceChildren` 后外部点击误判（事件目标已脱离 DOM）；拖拽仅监听空格导致占用格无解释；手机多天编辑提交时收起行数据丢失（现输入框优先+回退）；预览冲突后无「刷新预览」入口。
- 前两阶段浏览器脚本按新交互更新（第一阶段：点格→Custom times→填时间→加入草稿，保存/发布断言口径不变；第二阶段：经理读可用时间改为格内上下文，员工表单选择器更新）；`overview` 脚本一处 `#editor` 引用同步更新。业务断言与既有边界（每天一段、草稿/发布隔离、版本冲突、员工隔离）全部保留。
- 演示班型时间为演示数据（界面标注），正式营业时段仍待确认；未配置时班型按钮禁用且 Custom 可用。

### 实际验证（2026-11-21，本机隔离数据库）

1. `.venv/bin/python manage.py test --verbosity 1`：**124 项通过**（31+37+21+15+13+新增 planning 7 项）。planning 覆盖：班型时间读写权限/演示标记清除/无效输入、班次模板增删与重名 409、整周模板快照（空周 409、员工 403）、预览分类（新增/已有/停用/可用时间）、取消零变更、套用合并不覆盖、重复 no_additions 零版本、版本 409、发布周 409、可用时间仅提示不阻止。
2. `manage.py check`/`makemigrations --check` 无问题；`node --check` 全部 9 个 JS 通过。演示库与隔离库均已应用 0006；8765/8766 以新代码运行（显式 `YARDKOO_PHOTO_PRESCREEN=1`）。
3. `scripts/ux_ui_verify.py`：**14 组真实 Chromium 验收通过、8 张改后截图 + 4 张改前对照（test-results/phase7/before/），无 JS 错误**。覆盖：员工手机选 Night/Custom/Double 保存读回、清除一天经理见「尚无信息」；经理格内上下文（匹配/未填写两种）、chip 新增、拖拽移动（原格清空单份）、菜单复制（来源保留）、菜单移动（触控等价）、拖到占用格提示且原状保留、iPad 视口点格新增；整周模板另存→预览（新增/已有保留/可用时间提示）→取消版本不变→套用合并（已有 09:00–17:00 保留）→重复 no_additions→他处改动后 409 且「刷新预览」后 no_additions；发布前两员工页面与 API 均空、发布后各只见本人班次、Sidework 生成一次且重复发布不重复；三角色头像→设置→中文→Esc 焦点返回、手机折叠菜单内可用、Owner 头像退出；Owner 手机 Overview 摘要锚点与 Sidework 页正常；中文周表与七行表单。
4. 回归：`ui_verify.py` 16/33、`availability_ui_verify.py` 13/15、`sidework_ui_verify.py` 13/9、`overview_ui_verify.py` 14/9、`prescreen_ui_verify.py`（on）11/7 全部通过，无 JS 错误。原登录、草稿保存/失败恢复、发布、权限隔离、Availability、Sidework、Overview/提醒、预筛完整路径未受影响。
5. 截图：改前 `before-employee-availability-mobile/before-manager-schedule-desktop/before-sidebar-account/before-owner-overview-mobile.png`；改后 `employee-availability-mobile-en/zh.png`、`manager-grid-desktop-en.png`、`manager-grid-zh-desktop.png`、`ipad-grid-add-en.png`、`week-preview-en.png`、`avatar-menu-zh-mobile.png`、`owner-overview-mobile-zh.png`。
6. 未在演示库 8765 创建测试数据；验收仅使用隔离 `data/ui-test.sqlite3` 与 8766 服务。

证据：../test-results/phase7/results.json 及上述各阶段 results.json。启动/复测见 ../README.md。

### 未验证与未实现

- 本次执行的模型无法查看图像，全部截图**未做人工视觉检查，待视觉评审**；真实 iPhone/iPad Safari、真实软键盘与拖拽手感、读屏与完整无障碍审计未验证（触控路径以点击菜单等价实现并经浏览器验证）。
- 待决定或未实现：正式班型时间（现为演示配置）；模板的跨店共享与删除策略；拖拽在真实触屏设备的原生手感；摘要纳入 Availability 状态；正式门店时区/营业周/营业时段；预筛真实模型与外传政策；后台定时执行；Payroll、账户管理、生产部署与安全加固不在本期范围。

## 2026-11-21 · 第六阶段 Owner 运营摘要（只读、确定性模板）＋ 预筛默认关闭修正

沿用现有 Django / SQLite / Session / 服务端权限 / 双语 / 左导航；未读取或复用旧 Yardkoo / StorePulse，未部署、提交或推送，项目目录当前不是 Git 仓库。前五阶段记录保留在下方，状态以本节为准。

### 规格与实现

- 规格：../specs/06-operations-summary.md。先写规格再实现；验收表与「验证说明」已按实际结果回填。本期只读摘要；员工照片、预筛详情、外部模型、AI 排班建议与 Payroll 排除在外。
- `schedule/overview.py` 新增 `operations_data`：复用 `/api/overview/summary` 的日期范围、时区与口径，随同一 Owner-only 响应返回 `operations` 字段（Manager/Employee/匿名沿用 403/401）。**总数基于完整授权查询**：四类待办用未截断的 `total`（明细每类 ≤100 条仅显示层）、工时合计为全范围已发布班次、操作总数为全范围审计计数（分页每页 50 条只影响列表）；草稿不计入；系统事件（prescreen）计入总数但不在人工动作清单（publish/sidework_submit/sidework_review/reminder_send）中单列。
- 摘要仅呈现数量、分钟、条数与日期；不推断员工原因、绩效或实际出勤，不点名员工（工时面板既有按人列表不变）。空范围返回 `empty=true`，界面显示明确空态，各条目 0 计数如实保留。
- Overview 页面新增「运营摘要」面板（`overview.html` + `overview.js::renderOperations`）：来源标注「系统摘要 · 只读」，头部写明统计日期、天数与门店时区；待办条目链接页内分组锚点（`#todo-<key>`），工时链接 `#hours`，操作条目链接 `#audit-list` 且每个动作计数链接到带 `from/to/action` URL 参数的记录页——`overview.js` 加载时识别这些参数并预选动作筛选。
- 预筛开关修正：`YARDKOO_PHOTO_PRESCREEN` 默认值由 `1` 改为 `0`（未配置即关闭，生产安全）；本地演示与测试显式 `=1`。`prescreen_ui_verify.py` 改为按当前开关自动选择路径（off：无任务、Reviews 显示 Pre-screen disabled、命令零处理；on：第五阶段完整流程），脚本须与服务使用相同开关值运行（README 写明两条命令）。

### 文档差异与输入边界

- `context/ai-behavior.md` 的运营摘要用例要求「可追溯的摘要和统计口径、排定工时明确标示」：本期以确定性模板逐条对应——每条可打开底层明细（锚点或筛选记录），排定工时标注「草稿不计入」且非薪酬口径；「真实业务与审计记录」即现有数据，不新增事实来源。
- 「待办超过每类 100 条」的验收用 ORM 批量构造 108 项未分配分配模拟规模化数据（后端测试内），如实说明为夹具；60 条审计超过每页 50 条为真实构造。
- 预筛两条路径的实际行为核对结果：原默认值 `1` 意味着未配置的生产环境会默认开启，不符合「生产默认关闭」要求，已改为 `0` 并双路径验证；第五阶段记录中的「本地默认开」表述由本节修正。
- 摘要不含 Availability 填报状态与账号/取消类动作，待确认后另立规格。

### 实际验证（2026-11-21，本机隔离数据库）

1. `.venv/bin/python manage.py test --verbosity 1`：**117 项通过**（排班 31 + Availability 37 + Sidework 21 + Overview 15 + 预筛 13；本期新增 Overview 3 项、预筛默认关闭 1 项）。新增覆盖：固定数据验算（待办 1/0/1/1、180 分钟、发布/提交/审核/提醒计数）、链接与统计窗口、空范围与日期边界、草稿不计入；60 条审计 vs 50 条列表、108 项待分配 vs ≤100 条明细的总数不受显示上限影响；Owner-only 权限；默认关闭路径（无任务、`off` 状态、命令零处理）。
2. `manage.py check` 与 `makemigrations --check --dry-run`：无问题、无变化（本期无迁移）；`node --check` 7 个 JS 全部通过。演示库 8765 以 `YARDKOO_PHOTO_PRESCREEN=1` 显式开启运行，隔离库 8766 同样显式开启。
3. 预筛两条路径浏览器验证：默认关闭（8766 无开关重启）→ `prescreen_ui_verify.py` off 模式 1 组/1 图通过（无任务、Pre-screen disabled、命令零处理，`test-results/prescreen/results.json` mode=off）；显式开启 → on 模式 11 组/7 图通过（第五阶段完整流程）。
4. `scripts/overview_ui_verify.py` 扩展后：**14 组真实 Chromium 检查通过、9 张截图、无 JS 错误**。新增覆盖：运营摘要统计日期与「system summary」来源行、四类待办计数 33h 0m（2 名员工 · 4 段班次）、草稿周不计入摘要、空范围明确空态与 0 计数、60+ 审计总数与 Publish 1/员工提交 2/审核 1/提醒 3 动作计数、待办与工时锚点实际打开、动作计数链接打开后筛选生效（1 条）、中文「运营摘要/统计日期/来源：系统摘要/合计 33 小时 0 分」及英中桌面与手机全页截图。
5. 回归：`scripts/ui_verify.py` 16 组/33 图、`scripts/availability_ui_verify.py` 13 组/15 图、`scripts/sidework_ui_verify.py` 13 组/9 图全部通过，无 JS 错误。原登录、排班、Availability、Sidework 闭环、Overview/提醒与预筛完整路径未受影响。
6. 英中截图：`../test-results/overview/owner-operations-en-desktop.png`、`owner-operations-zh-desktop.png`、`owner-overview-en-desktop.png`、`owner-overview-zh-desktop.png`、`owner-overview-zh-mobile.png`（全页含摘要面板）及 `../test-results/prescreen/manager-reviews-off-en-desktop.png`。浏览器断言覆盖状态文字、计数、锚点与无横向溢出。
7. 未在演示库 8765 创建测试数据；验收仅使用隔离 `data/ui-test.sqlite3` 与 8766 服务。

证据：../test-results/overview/results.json、../test-results/prescreen/results.json（含 mode 字段）及前述各阶段 results.json。启动/复测见 ../README.md。

### 未验证与未实现

- 本次执行的模型无法查看图像，新增截图已生成但**未做人工视觉检查，待视觉评审**；真实 iPhone/iPad Safari、真实软键盘、读屏与完整无障碍审计未验证。
- 待决定或未实现：摘要是否纳入 Availability 填报状态；关键动作清单扩展（账号、取消）；摘要自动刷新节奏；真实 AI 摘要另立规格。预筛生产开关默认关闭已满足，但真实模型、外传政策与失败重试仍待定；后台定时执行未实现（管理命令需人工或外部调度）。
- 摘要与预筛的并发负载未测；单进程浏览器与后端测试不等同生产并发保证。Payroll、账户管理、生产部署与安全加固不在本期范围。

## 2026-11-21 · 第五阶段 Sidework 照片预筛（本地模拟）

沿用现有 Django / SQLite / Session / 服务端权限 / 双语 / 左导航；未读取或复用旧 Yardkoo / StorePulse，未部署、提交或推送，项目目录当前不是 Git 仓库。前四阶段记录保留在下方，状态以本节为准。

### 规格与实现

- 规格：../specs/05-ai-photo-prescreen.md。先写规格再实现；验收表与「验证说明」已按实际结果回填。本期仅照片预筛；真实模型、员工照片外传、AI 排班、运营摘要、改进建议与 Payroll 排除在外。
- 新增 0005 迁移：`Prescreen(submission OneToOne, status, engine, source, findings, error, created_at, processed_at)`，并把 `Audit.actor` 改为可空以记录系统操作者（`role=System`）。
- 员工 `submit` 的同一事务内 `get_or_create` 一条 `pending` 任务（功能开关 `PHOTO_PRESCREEN_ENABLED`，环境变量 `YARDKOO_PHOTO_PRESCREEN`，本地默认开、生产必须默认关，README 已写明）；提交失败整体回滚不留孤儿任务。开关关闭时不建任务，经理照常审核。
- 管理命令 `prescreen_pending` 可重复运行：只处理 `pending`，`failed` 为终态不自动重试；写回前在事务内 `select_for_update` 复核任务仍为 pending 且该提交仍是分配的最新版本，否则记 `superseded`；重复执行零增量，进程中断后下次运行即恢复。
- 本地确定性模拟分析器 `schedule/prescreen.py::analyze`：输入仅该版本证据照片、任务标准与证据要求；规则为无照片→`unverifiable`、文件名含 `blur`→`blurry`、含 `dark`→`dark`、标准含 close-up/特写且无照片名含 `close`→`area_missing`、其余无发现。同一输入永远同一输出。
- 输出校验层：`kind` 白名单、`photo` 必须属于该提交（不得引用其他提交照片）、`note ≤200`、字段集合与条数受限；任何无效输出或分析器异常只把任务记 `failed`，不写发现、不改任何业务对象，经理照常审核。
- 经理 Reviews 显示「模拟结果 · 仅提示」区块：区分关闭/未生成/待处理/完成（逐条发现附照片链接，无发现显示「未提出问题」，`unverifiable` 显示「无法判断」）/失败；来源行标注 `mock-v1（模拟）`。序列化仅在经理侧 `reviews` 接口附加 `prescreen` 字段；员工 `mine` 与 Owner `reviews` 均不含该字段，员工页面与接口断言无预筛文案。
- 审计：`action=prescreen`、`object=submission:<id>`、操作者 System；`details` 含提交版本、assignment、提交人 ID、engine/source、发现 kind 列表与照片数量，不含照片字节、文件内容或凭据。Overview 审计列表把空操作者显示为「System/系统」。

### 文档差异与输入边界

- `context/ai-behavior.md` 规定 AI 预筛后台运行、仅经理可见、中断不影响人工流程、输入输出不可信并做服务端校验；本实现逐条对应，其中「处理超时/无 key/限流」在本期不存在外部调用，以分析器异常注入代替验证失败路径，如实记录。
- Owner 端预筛展示未在需求中授权，本期按「结果仅对获授权的经理可见」从 Owner 的 reviews 序列化中排除，作为待确认政策记录。
- 前三套浏览器脚本的夹具重置新增 `Prescreen.objects.all().delete()`（受保护外键依赖提交，先清预筛再清提交），行为不变；availability 脚本不涉及。
- 预筛浏览器验收中命令在本进程内对同一隔离库执行；分析器失败路径无法对运行中的服务进程注入，由后端测试覆盖并如实记录。

### 实际验证（2026-11-21，本机隔离数据库）

1. `.venv/bin/python manage.py test --verbosity 1`：**113 项通过**（排班 31 + Availability 37 + Sidework 21 + Overview 12 + 预筛 12）。预筛覆盖：提交事务登记与回滚、开关关闭返回 `off` 且零任务、命令完成且重复运行零增量、模拟规则确定性（blurry/dark/area_missing/unverifiable/无发现）、重做后新版本独立任务且旧发现不串显、滞留 pending 处理为 `superseded`、中断恢复、仅经理可见（员工与 Owner 均无）、无效输出与引擎崩溃只失败任务且经理仍可审核、发现不得引用其他提交照片、pending/completed 状态下经理均可审核、System 审计最小化且员工提交审计不受影响。
2. `manage.py check` 与 `makemigrations --check --dry-run`：无问题、无变化；`node --check` 检查 7 个 JS 文件全部通过。演示库与隔离 UI 库均已应用 0005 迁移；8765/8766 服务均以新代码运行。
3. `scripts/prescreen_ui_verify.py`：**11 组真实 Chromium 检查通过、7 张截图、无 JS 错误**。覆盖：三次真实提交登记三条 pending；运行命令前经理看到「Pre-screen pending · simulated analysis」并成功退回；命令运行后经理看到「Simulated result · advisory」与图片模糊/区域未入镜/图片过暗发现（附照片链接）及干净照片「未提出问题」，并在显示模拟结果时实际通过一条；员工页面/API 与 Owner 页面/API 均无预筛内容；Owner 实际打开 Sidework 页无错误（保留第四阶段用例）；员工重做后新版本仅显示 pending、旧发现不串显；重复运行零增量且审计数稳定；Overview 审计列表显示 System 的 prescreen 行；中文 Reviews 显示「模拟结果 · 仅提示」「图片过暗」「未提出问题」，员工中文页无提示；手机布局无溢出。
4. 回归：`scripts/ui_verify.py` 16 组/33 图、`scripts/availability_ui_verify.py` 13 组/15 图、`scripts/sidework_ui_verify.py` 13 组/9 图、`scripts/overview_ui_verify.py` 11 组/7 图全部通过，无 JS 错误。原登录、排班、Availability、Sidework 闭环与 Overview/提醒路径未受影响。
5. 英中截图：`../test-results/prescreen/manager-reviews-pending-en-desktop.png`、`manager-reviews-mock-en-desktop.png`、`manager-reviews-zh-desktop.png`、`manager-reviews-zh-mobile.png`、`employee-my-sidework-en-mobile.png`、`employee-my-sidework-zh-mobile.png`、`owner-sidework-en-desktop.png`。浏览器断言覆盖状态文字、发现内容、照片链接与无横向溢出。
6. 未在演示库 8765 创建预筛测试数据；验收仅使用隔离 `data/ui-test.sqlite3` 与 8766 服务。

证据：../test-results/prescreen/results.json 及上述各阶段 results.json。启动/复测见 ../README.md（含 `prescreen_pending` 运行方式与生产默认关闭说明）。

### 未验证与未实现

- 本次执行的模型无法查看图像，7 张截图已生成但**未做人工视觉检查，待视觉评审**；真实 iPhone/iPad Safari、真实软键盘、读屏与完整无障碍审计未验证。
- 真实模型调用、外部图片传输、模型费用、处理时效/超时阈值、预筛失败自动重试、Owner 是否可见预筛、员工是否可见 AI 提示、预筛留存期限与生产开关默认值均未决定或未实现。
- 后台定时执行未实现（当前为可重复管理命令，需人工或外部调度触发）；命令并发运行仅靠 `select_for_update` 与状态复核保证不重复，未做负载验证。AI 排班、运营摘要、改进建议、Payroll、账户管理、生产部署与安全加固不在本期范围。

## 2026-11-21 · 第四阶段 Owner Overview（待办、排定工时、操作记录与站内提醒）

沿用现有 Django / SQLite / Session / 服务端权限 / 双语 / 左导航；未读取或复用旧 Yardkoo / StorePulse，未部署、提交或推送，项目目录当前不是 Git 仓库。前三阶段记录保留在下方，状态以本节为准。

### 规格与实现

- 规格：../specs/04-owner-overview.md。先写规格再实现；验收表与「验证说明」已按实际结果回填。
- 新增 0004_reminder 迁移：`Reminder(sender, recipient=Manager, item_type ∈ assignment|day, item_key, item_label 快照, created_at, read_at, read_by)`，唯一 `(recipient, item_type, item_key)`，使同一经理同一事项永远只有一条提醒；重复提交返回 `already_exists` 并如实记 `duplicate` 审计。
- Owner 登录成功后重定向 `/overview/`（已登录者重新打开 `/login/` 同样按角色落地）；直接访问 `/` 仍是排班工作区。Manager 与 Employee 默认页不变。导航按角色重排：Owner 为 Overview/Schedule/Sidework/Reviews/Profile；Manager 增加 Reminders；Employee 不变。
- `schedule/overview.py`：全部业务数据只读派生——待办四类（待分配/失败 run/待审核/退回）按日期范围有界返回（每类 ≤100 条并给出总数）；「排定工时」仅统计已发布班次的门店本地分钟差并附构成明细（草稿不产生 Shift，天然排除；0 小时与停用员工如实列出）；审计复用既有记录，按日期范围/人员/动作筛选、每页 50 条倒序分页，`details` 原样回显不补造；日期范围必填且 ≤31 天，缺省为当前营业周。
- 提醒是 Overview 唯一可写操作：Owner 明确选择启用经理、事项必须真实存在（assignment 存在；day 存在失败 run），否则 400；`reminder_send`（sent/duplicate）与 `reminder_read`（read/already_read）审计含真实操作者、接收者与事项，与写入同事务。经理仅见本人提醒，他人提醒详情 404；已读仅代表看过，业务状态由实际操作决定。
- 待办与审计条目提供定位链接：`/sidework/?date=`、`/reviews/?assignment=`（审核页定位描边）、`/?week=`（排班页支持 week 查询参数）；链接目标仍受各页面权限约束。Manager 新增 `/reminders/` 页面（未读在前、打开原事项、标记已读）。

### 文档差异、缺陷修复与输入边界

- 发现并修复一个**第三阶段遗留缺陷**：`sidework.js` 无条件绑定仅经理页面存在的 `#save-day`，Owner 打开 Sidework 页面时脚本崩溃、页面停留加载态。第三阶段浏览器脚本从未让 Owner 实际打开该页，故未被发现；本期浏览器验收暴露后已修复并回归通过。规格「验证说明」如实记载。
- 本阶段交付内修复的前端缺陷：`reminders.js` 标记已读后因 busy 锁未刷新（与第三阶段两类同类缺陷）；`overview.js` 分页按钮在 finally 中被无条件重新启用导致禁用态失效；审计筛选下拉的“全部”选项缺少显式空 value；Overview 首次加载未带范围时服务端返回 400（改为缺省当前营业周并回填输入）。后端契约相应调整：`/api/overview/summary` 无参数时返回当前营业周。
- 浏览器验收的一处展示夹具如实说明：第三天的失败 `AssignmentRun` 为直接创建的夹具（真实失败无法在运行中的服务进程内触发，后端测试以异常注入覆盖真实路径）；审计时间戳统一改写至固定日期以便确定性筛选，脚本注释与规格均已标注。
- `scripts/ui_verify.py` 与 `scripts/sidework_ui_verify.py` 的登录预期按新默认页更新（Owner 登录落在 `/overview/`，再进入排班工作区完成原有检查）；availability 脚本显式导航 `/` 不受影响。
- 时区/营业周/时段窗口沿用开发配置；`uv` 不在本机 PATH，实际命令使用 `.venv/bin/python`（README 已注明回退方式）。

### 实际验证（2026-11-21，本机隔离数据库）

1. `.venv/bin/python manage.py test --verbosity 1`：**101 项通过**（排班 31 + Availability 37 + Sidework 21 + Overview 12）。Overview 覆盖：登录落地与页面/接口权限（Owner/Manager/Employee/匿名、405、CSRF 之外的非法输入）、待办四类分类与链接、范围校验（含 ≤31 天与缺省当周）、既有提醒回显与启用经理列表、排定工时（草稿周不计入、0 小时、停用员工）、审计筛选/分页/空态/原样回显/停用人员、提醒发送/去重/事项校验、day 型提醒、可见性隔离与已读幂等及审计操作者。
2. `manage.py check` 与 `makemigrations --check --dry-run`：无问题、无变化；`node --check` 检查 7 个 JS 文件（app、availability、sidework、reviews、my-sidework、overview、reminders）全部通过。演示库与隔离 UI 库均已应用 0004_reminder。
3. `scripts/overview_ui_verify.py`：**11 组真实 Chromium 检查通过、7 张截图、无 JS 页面错误**。覆盖：四角色真实登录与默认页/导航、真实 API 构造夹具（含失败 run 展示夹具）、Overview 四类待办各 1 项与每人工时（21h/12h）、草稿周不计入并展开 3 段明细、待办链接实际打开当天页与定位描边的审核记录、Owner 向两名经理发送提醒且重复提交不产生重复提醒、经理查看/打开原事项/标记已读、第二经理仅见本人提醒且无法标记他人的、员工接口 403 与页面重定向、审计按人员/动作筛选、60 条分页（50+10、边界禁用）、空态、打开 `day:` 关联记录、中文 Overview（手机 390px 与桌面）与经理提醒页。
4. 回归：`scripts/ui_verify.py` 16 组通过/33 张截图；`scripts/availability_ui_verify.py` 13 组通过/15 张截图；`scripts/sidework_ui_verify.py` 13 组通过/9 张截图；均无 JS 页面错误。原登录、草稿保存恢复、发布、权限隔离、Availability 与 Sidework 完整闭环未受影响。
5. 英中截图：`../test-results/overview/owner-overview-en-desktop.png`、`owner-overview-zh-desktop.png`、`owner-overview-zh-mobile.png`、`owner-remind-en-desktop.png`、`owner-audit-en-desktop.png`、`manager-reminders-en-desktop.png`、`manager-reminders-zh-desktop.png`。浏览器断言覆盖状态文字、数量、分页与无页面横向溢出。
6. 未在演示库 8765 创建 Overview 测试数据；验收仅使用隔离 `data/ui-test.sqlite3` 与 8766 服务。

证据：../test-results/overview/results.json、../test-results/ui-results.json、../test-results/availability/results.json、../test-results/sidework/results.json。启动/复测见 ../README.md。

### 未验证与未实现

- 本次执行的模型无法查看图像，7 张截图已生成但**未做人工视觉检查，待视觉评审**；文本、状态、数量与无溢出由浏览器断言覆盖。真实 iPhone/iPad Safari、真实软键盘、读屏与完整无障碍审计未验证。
- 待决定或未实现：已读后再次提醒同一事项的政策；审计留存与清理策略；敏感读取日志粒度；邮件/短信或 AI 自动提醒渠道；Owner 直接审核或改派；正式门店时区/营业周/营业时段；跨午夜班次；每人 Section 上限；提交后改派或撤销；照片留存策略。
- Overview/提醒未做多连接并发负载测试；提醒唯一性靠数据库约束保证，浏览器流程为单进程验证。AI 辅助、Payroll、账户管理、生产部署与安全加固不在本期范围。

## 2026-11-21 · 第三阶段 Sidework（手动审核闭环）

沿用现有 Django / SQLite / Session / 服务端权限 / 双语 / 左导航；未读取或复用旧 Yardkoo / StorePulse，未部署、提交或推送，项目目录当前不是 Git 仓库。第一阶段与第二阶段记录保留在下方，状态以本节为准。

### 规格与实现

- 规格：../specs/03-sidework.md。先写规格再实现；验收表已按实际结果回填。
- 新增 0003_sidework 迁移：`SideworkSection`、`TaskTemplate`、`DaySections`、`AssignmentRun`、`Assignment`、`Submission`、`Review`、`Photo`。照片写入 `data/media`，只经 `/api/sidework/photo/<id>` 鉴权读取，`MEDIA_URL` 仅为存储配置而非公开路由。
- 经理可增删改/停用 Section 与 Opening/Midshift/Closing 模板（文字标准、参考图、证据要求），按营业日期明确勾选启用的 Section；停用保留历史。模板快照写入分配，后续修改或停用不改变历史任务标准。
- 发布成功后 `services.publish` 在发布事务提交后调用 `sidework.after_publish`；生成仅补齐缺失的 `(date, template)`，不覆盖经理调整或员工提交。失败记为 `AssignmentRun.failed` 并单独记录，不回滚已发布班表；重复 `already_published` 补齐进程中断遗漏，页面也提供显式生成/重试。人手不足留下 `employee=NULL` 待处理项供手动分配。
- 员工手机端查看本人任务、标准、参考图，上传证据照片与备注提交；确认后显示「已提交 · 待经理审核」，失败保留输入。经理 Reviews 同屏显示员工/标准/照片/备注，通过或附理由退回；员工看到通过/退回结果并可重做，每次提交生成新版本。旧审核页审核旧版本返回 409 `stale_submission`。
- 未提交可手动分配/改派；有提交后改派返回 409 `submitted_locked`。Owner 对 Sidework 只读；每人 Section 上限与 Owner 直接审核/改派待决定，未实现。
- 所有写入记录真实操作者、角色、动作、对象、结果、版本/前后值，与业务写入同事务；所有读取与写入在服务端检查登录、角色、归属与状态。英中双语界面与左导航入口已完成。

### 文档差异与输入边界

- 实现初版按“当天班次最早/最晚时间三等分”推导时段，测试暴露短早班会覆盖所有时段的问题；已改为固定窗口配置 `SIDEWORK_SLOT_WINDOWS`（8–12 / 12–17 / 17–23，可在 settings 覆盖），只有与实际班次重叠才是候选，短早班因此留下待处理的 Closing。规格已同步。正式营业时段待确认，跨午夜班次不开放。
- 营业周与时区沿用 `America/New_York`、周一起始的开发配置（见第二阶段记录），不视为已批准门店政策。
- 第一阶段浏览器重置脚本原先直接删除 Schedule；新增 Sidework 的受保护外键后需先清理依赖行。已更新 `scripts/ui_verify.py` 夹具重置顺序，其他行为不变。
- 本机 shell 的 PATH 中没有 `uv`，实际命令使用项目内 `.venv/bin/python`；README 保留项目约定的 `uv run` 写法并注明该回退方式。

### 实际验证（2026-11-21，本机隔离数据库）

1. `.venv/bin/python manage.py test --verbosity 1`：89 项通过（排班 31 + Availability 37 + Sidework 21）。Sidework 覆盖模板 CRUD/版本冲突/停用历史、两名全天员工整段分配、早晚换人、人手不足与手动分配、不启用 Midshift、重复发布/刷新保留调整与提交、生成失败不回滚发布、进程中断与显式重试恢复、提交/重做/旧版本审核拒绝/通过锁定、照片绑定与归属、权限隔离、CSRF/方法/非法输入、审计失败整体回滚及操作者记录。
2. `.venv/bin/python manage.py check` 与 `makemigrations --check --dry-run`：无问题、无变化；`node --check` 检查 app.js、availability.js、sidework.js、reviews.js、my-sidework.js 全部通过。演示库及隔离 UI 库迁移成功。
3. `scripts/sidework_ui_verify.py`：13 组真实 Chromium 检查通过、9 张截图、无 JS 页面错误。覆盖经理真实登录创建两个 Section 与四个模板、勾选启用、发布生成四项分配且每人负责一个整段、重复发布保留改派、删除 run 后显式幂等重试、员工手机上传真实图片并提交显示「已提交 · 待经理审核」、经理 Reviews 同屏查看标准/照片/备注并附理由退回、员工重做版本升到 2、旧审核页拒绝覆盖版本 2 并在刷新后审核版本 3、第二员工与只读 Owner 的跨账号/写操作拒绝、英中界面渲染。
4. 回归：`scripts/ui_verify.py` 16 组通过/33 张截图；`scripts/availability_ui_verify.py` 13 组通过/15 张截图；均无 JS 页面错误。原登录、草稿保存恢复、发布、权限隔离、Availability 填报与读取路径未受影响。
5. 英中经理审核页与员工手机提交页截图：`../test-results/sidework/manager-review-en-desktop.png`、`manager-review-zh-desktop.png`、`employee-submit-en-mobile.png`、`employee-submit-zh-mobile.png`；另有英中 Sidework 页截图。浏览器断言覆盖状态文字、任务数量、图片加载与无页面横向溢出。
6. 未在演示库 8765 创建 Sidework 测试数据；验收仅使用隔离 `data/ui-test.sqlite3` 与 8766 服务。

证据：../test-results/sidework/results.json、../test-results/ui-results.json、../test-results/availability/results.json。启动/复测见 ../README.md。

### 未验证与未实现

- 本次执行的模型无法查看图像，截图已生成但未做人工视觉检查；文本、状态与布局无溢出由浏览器断言覆盖。真实 iPhone/iPad Safari、真实软键盘、读屏与完整无障碍审计未验证。
- 正式门店时区/营业周/营业时段、每人 Section 上限、提交后改派或撤销、Owner 直接审核/改派、跨午夜班次、照片留存与清理策略、敏感读取日志粒度均未决定或未实现。同一 Section 同一时段停用后的模板替换/重新启用未开放（避免已发布日重复生成同槽任务），工作流待决定。
- Sidework 多连接并发生成未做负载测试；失败恢复通过单进程异常注入验证，不等同生产并发保证。AI 预筛/评分/建议、提醒、Payroll、Overview、账户管理、生产部署与安全加固不在本期范围。

## 2026-11-21 · 第二阶段 Next Week Availability

沿用现有 Django / SQLite / Session / 服务端权限 / UI；未读取或复用旧应用，未部署、提交或推送。项目目录当前不是 Git 仓库。第一阶段记录保留在下方，状态以本节为准。

### 规格与实现

- 规格：../specs/02-availability.md。先写规格，再实现。
- 新增独立 Availability 模型与 0002_availability 迁移；员工每周唯一，版本冲突拒绝覆盖。保存、创建/修改/清除审计同事务，保存响应数据库读回。
- Employee 在 My Schedule 填写、刷新、修改、清除下周每日起止时间；空日明确未填写。错误保留输入；网络重试、旧版本冲突提示和重新读取入口。
- Manager/Owner 在同一排班工作区查看，排班员工/日期选择与可用时间参考面板同步，提供刷新。只读，不代填、不自动排班、不限制手动排班。
- 员工仅可读写本人；伪造查询/请求体员工身份拒绝。匿名/停用拒绝，POST 保留 CSRF。
- Schedule/Shift 完全独立；浏览器和后端均逐字段验证填报创建、修改、清除及失败不改变草稿或已发布班次。

### 文档差异与输入边界

architecture.md 第 17 行要求 Availability 前确定业务周和时区；本次用户明确允许沿用开发配置，因此继续 settings.TIME_ZONE / WEEK_START（默认 America/New_York、周一），页面持续标明正式门店设置待确认。不将开发配置视为门店政策。
本期每天零或一段 HH:MM，同日结束且结束晚于开始；跨午夜、同日多段、DST 不存在/歧义端点不开放。截止仍待定，无额外截止时间；仅当前计算的下周可写，旧周可读。清除/未填写是未知，不是不可工作。

### 实际验证（2026-11-21，本机隔离数据库）

1. 开始前重跑第一阶段后端：31 项通过；交付前完整 manage.py test：68 项通过（新增 Availability 37 项）。包括 Manager/Owner 只读、两个员工隔离、CSRF、旧版本、时间/日期/行结构、周配置/时区/DST、审计及注入失败整体回滚。
2. manage.py check 无问题；makemigrations --check --dry-run 无变化；两个 JS 文件 node --check 通过。演示库及独立 UI 库迁移成功。
3. scripts/ui_verify.py 第一阶段浏览器回归：16 组通过、33 张截图，无 JS 页面错误。原真实登录、草稿/发布、权限闭环继续通过。
4. scripts/availability_ui_verify.py：13 组通过、15 张截图，无 JS 页面错误。使用 Manager、Alex、Sam，另验证 Owner；浏览器会话由 Django 测试客户端建立，登录表单沿用第一阶段脚本实际验证。
5. 覆盖保存后刷新、修改/清除后经理读回、两员工 UI/API 隔离、未填日期、服务端无效时间拒绝后输入保留和修正、网络失败恢复、读取失败不伪装空数据、旧会话冲突保留输入、草稿/正式班次全字段不变、操作日志数据库读回。
6. 英中 × 员工/经理 × 桌面/iPad/手机均生成截图并断言无页面横向溢出。实际人工查看英中员工手机表单、英中经理桌面周表及中文经理手机；继承原布局，无页面跳转。
7. 演示及隔离测试服务 8765/8766 登录页 HTTP 200。未在演示库创建新的填报测试数据。

证据：../test-results/ui-results.json、../test-results/availability/results.json、../test-results/availability/。启动/复测见 ../README.md。

### 未验证与未实现

真实 iPhone/iPad Safari、真实软键盘和时间选择器、读屏/完整无障碍、生产并发/负载、备份恢复、跨数据库：未验证。Availability 多连接并发负载未测；旧版本冲突已测，不能替代负载验证。第一阶段并发发布显式锁重试的局限仍适用。正式业务周、截止、多段和跨午夜等政策未决定。Sidework、AI、Payroll、Overview 与生产安全加固未扩展。

## 2026-11-21 · 首个排班切片

版本：本地 greenfield 0.1.0（无 Git 提交）。独立从零实现，仅使用本目录需求文档；未读取、迁移或复用旧 Yardkoo / StorePulse。未部署、提交或推送。

### 已实现

- Django 5.2 / Python 3.13（uv）+ SQLite 持久化，模板 + 原生 JS/CSS。依赖锁文件 uv.lock；本地运行见 ../README.md。
- Owner、Manager、Employee 登录与角色导航；Owner/Manager 默认排班工作区，Employee 默认 My Schedule。Profile 保存中英语言偏好。
- 按周选择员工、日期、班型及手填起止时间，保存并读回草稿；版本检查、显式检查和确认发布。草稿与正式班次分离。
- 服务端逐请求检查登录、角色和本人记录归属；Session/CSRF；员工无法读取草稿、他人班次或经理日志。
- 发布、正式班次和成功审计在同一 SQLite IMMEDIATE 事务中写入；记录实际操作者、角色、时间、版本及结果。同版本重复发布无重复班次或成功事件。
- 草稿保存前后值日志、发布业务失败日志；已发布周只读。草稿空态、已发布、错误、保存失败保留输入及重试。
- 深炭绿左栏、暖白工作区；桌面/宽屏 iPad 周矩阵，手机日期列表和左上角折叠菜单。

### 文档差异及处理

- context/ui-context.md 第 7–9 行建议 Employee 默认 Today、Owner 默认 Overview；specs/01-schedule.md 第 7、13 行及本次用户要求指定 Employee 进入 My Schedule、Owner 使用排班工作区。本切片按规格及最新要求执行，完整产品导航留后续阶段。
- context/project-overview.md 第 3 行称“名称与技术选型待定”；本次明确使用 Yardkoo 并授权选型，因此使用 Yardkoo 文本名称和上述栈，不擅自添加官方 Logo。
- 产品文档包含 Availability、Sidework、AI、Overview 等整体目标，规格明确分期，这不是本切片需补齐的范围冲突。
- 原 current-state.md 的“没有代码或运行证据”已由本记录替代。未发现其他阻碍本切片的直接冲突。

### 测试设置与待定政策

仅测试配置 America/New_York、周一起始；真实门店时区、营业周待负责人确认。环境变量可配置。班型不自动填时间。
同日多段、跨午夜、DST 歧义时间、已发布修改/取消暂不开放，明确提示或返回错误；不把本切片限制当作批准的业务政策。取消/停用后续规则、账号管理、Availability、Sidework、AI、Payroll 和 Owner Overview 未实现，按独立规格推进。

### 实际执行与结果

环境：本机 macOS，uv 管理 Python 3.13，SQLite，本地 Django，Playwright Chromium；测试使用独立数据库。示例角色 owner.demo / manager.demo / alex.demo / sam.demo；密码及启动命令见 README。

1. `uv run python manage.py test --verbosity 1`：31 项通过。覆盖保存读回、员工隔离、Owner 发布、匿名/停用账号、CSRF、非法输入、旧版本、重复发布、审计内容、注入审计失败时整体回滚、重试及并发发布。
   并发测试为四个独立连接，锁冲突显式重试；断言仅一个 published、三个 already_published、一条正式班次及一个成功事件。不是 HTTP 自动重试/负载测试。
2. `uv run python manage.py check`：无问题。
3. `uv run python manage.py makemigrations --check --dry-run`：No changes detected。
4. `node --check static/app.js`：退出 0。
5. `uv run python scripts/ui_verify.py`：16 组通过，33 张截图，无浏览器 JS 错误。机器可读证据 ../test-results/ui-results.json。
   - 经理实际登录、添加班次、保存；刷新后草稿仍存在；模拟保存失败时输入保留，重试成功。
   - Alex、Sam 两个独立登录会话发布前均为空；经理检查并确认发布后 Alex 看到正式班次，Sam 仍为空；数据库及审计读回一致。
   - 员工直接访问他人班次和经理 API 被拒绝；重复发布无重复数据；非法时间、旧版本无部分发布。
   - Owner / Manager / Employee × 英文/中文 × 桌面/宽屏 iPad/手机尺寸渲染与页面溢出检查；手机菜单、中文发布确认、长姓名、失败恢复及缩短视口的软键盘近似检查。
6. 实际截图人工视觉检查：经理英文桌面草稿、中文手机草稿、宽屏 iPad、员工英文桌面与中文手机、中文发布确认及长姓名手机。已修复长姓名导致的手机横向溢出并重跑通过。

截图示例：../test-results/manager-draft-en-desktop.png、manager-draft-zh-mobile.png、manager-en-ipad.png、employee-en-desktop.png、employee-zh-mobile.png、manager-review-zh-mobile.png、manager-long-name-zh-mobile.png。

### 未验证 / 未交付

- 实际 iPhone / iPad Safari：未验证。Chromium 视口模拟不等于真机；缩短高度只是软键盘近似。
- 完整无障碍审计、读屏、真实 iOS 软键盘、生产高并发/性能、跨数据库兼容、备份恢复：未验证。
- 真实门店配置、真实员工数据、生产部署与安全加固：未验证且不在本次交付范围。
- 未接入任何外部 AI、照片存储、异步任务、Payroll 或自动 Sidework 分配。
