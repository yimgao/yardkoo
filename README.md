# Yardkoo · 排班 + Availability + Sidework + Overview + 照片预筛 + 运营摘要 + 排班体验升级

独立新项目；未读取、迁移或复用旧 Yardkoo / StorePulse 应用。

## 本地启动

在本目录执行：

```sh
uv sync --locked
uv run python manage.py migrate
uv run python manage.py seed_demo
# YARDKOO_SERVE_STATIC=1 让本地开发服务器继续托管静态文件（生产由反向代理负责）。
YARDKOO_SERVE_STATIC=1 uv run python manage.py runserver 127.0.0.1:8765 --noreload
```

访问 http://127.0.0.1:8765/login/ 。若该端口已有本项目服务，无需重复启动。若当前 shell 的 PATH 中没有 `uv`，可用项目内的 `.venv/bin/python` 执行下文同等命令。

示例账号：owner.demo（Owner）、manager.demo（Manager）、alex.demo 和 sam.demo（Employee）。
统一示例密码：`Yardkoo-demo-2026!`。仅供独立本地演示，禁止用于真实业务。
Owner 登录后默认进入 Overview；Manager 与 Employee 默认页不变。
seed_demo 只创建不存在的账号，不重置已有账号或密码。默认班表为空；经理选择周、员工、日期、班型并手填起止时间，添加班次，保存草稿，检查，再明确发布。
员工登录后进入本人班表；切换到同一周查看。Profile 可切换 English / 中文，默认英文。

## 选型与边界

Python 3.13（uv 管理）、Django 5.2、SQLite、服务端模板及原生 JavaScript/CSS。Django 提供密码散列、Session、CSRF 和服务端权限；SQLite 文件持久化和 IMMEDIATE 事务适合本地单门店切片。依赖固定于 uv.lock。
业务服务、HTTP 授权、模型、模板分开；响应式双语不依赖前端构建服务。Sidework 参考图/证据照片保存在 data/media，只通过鉴权视图读取，不暴露公开静态路由；未接入外部存储或异步服务。

默认数据在 data/yardkoo.sqlite3；UI 验收使用独立 data/ui-test.sqlite3。密钥首次运行生成于 .local-secret，不纳入版本控制。
发布在同一事务保存正式班次、状态、发布者、时间、审计；同一版本重复调用返回 already_published，不产生重复班次或成功事件。旧版本返回 409 stale_version。员工访问经理接口返回 403，他人班次详情返回 404（不泄露存在性）。

测试配置为 America/New_York、周一开始，可通过 YARDKOO_TIME_ZONE / YARDKOO_WEEK_START 设置（0=周一）。真实门店设置待确认。早班、晚班、全天仅为标签，不自动猜测起止时间。同日多段、跨午夜、DST 歧义时间和发布后变更尚未开放；这是本切片边界，不代表门店业务政策已决定。已发布周只读保留历史。
Availability 已按 specs/02-availability.md 实现（2026-11-29 政策更新）：员工在 My availability 页填报下周每日一段当天起止时间；未填写的日期按「不能上班」显示与对待（原规格「未填写不等于不可工作」已被负责人 2026-11-29 的决定取代，规格文件尚未改写）。经理/Owner 侧栏「Availability」为全员周可用时间表（切周、点姓名看单人整周）；排班工作区保留点格子/班次显示当天详情与点姓名弹窗。它仅供参考，不更改任何班表。截止、同日多段、跨午夜及正式门店设置仍待确认。

Sidework 已按 specs/03-sidework.md 实现：经理配置 Section/Opening/Midshift/Closing 模板与文字标准、参考图、证据要求，按营业日期明确启用；班表发布成功后按已发布班次生成一次分配并保存，重复发布/刷新/重试幂等补齐，不覆盖经理调整或员工提交；人手不足留下待处理项供手动分配；员工手机上传照片/备注提交，经理同屏查看标准、照片与备注并审核通过或附理由退回，员工可看到结果并重做。已提交任务的改派本期锁定；Owner 与经理同等拥有 Sidework 配置、分配、改派与审核权限（2026-11-28 起，见 schedule/sidework.py manager_actor 与回归测试）；每人 Section 上限、正式营业时段与照片留存策略待确认。AI 预筛、Payroll、账户管理、取消及停用工作流留待独立规格。

Owner Overview 已按 specs/04-owner-overview.md 实现：Owner 登录默认进入 Overview，按日期范围显示 Sidework 待分配、分配失败、待审核与退回待重做，每项可打开 Owner 有权查看的记录页；按员工汇总已发布班次的「排定工时」及构成明细（草稿不计入，非薪酬口径）；复用既有审计按日期/人员/动作筛选并分页，缺失历史不补造；Owner 可向选定经理发送站内提醒并关联原事项（同经理同事项唯一，重复提交不产生重复提醒），经理登录后查看、打开原记录并标记已读；已读仅代表看过，提醒不改变任何业务状态。邮件/短信、AI 自动提醒、已读后再次提醒与审计留存策略待决定（Owner 直接审核/改派已实现，见 Sidework 一节）。

运营摘要已按 specs/06-operations-summary.md 实现：Overview 顶部新增「运营摘要」，来源标注「系统摘要 · 只读」，复用页面日期范围、时区与统计口径；总结四类待办数量、已发布班次排定工时合计与构成、时段内可追溯关键操作总数及主要人工动作（发布/员工提交/审核/提醒）计数。总数基于完整授权查询（不受待办每类 100 条、审计每页 50 条的显示上限影响）；草稿不计入；仅呈现数量与日期，不推断原因、绩效或出勤，不点名员工；空范围显示明确空态。每条可打开对应待办分组、工时面板或按日期与动作筛选的操作记录（URL 参数 from/to/action）；服务端 Owner-only。Availability 纳入摘要、动作清单扩展与真实 AI 摘要待另立规格。

排班体验升级已按 specs/07-scheduling-ux.md 实现：侧栏底部头像整行成为「个人资料与设置／退出登录」菜单入口（键盘、Esc、焦点返回，桌面/iPad/手机折叠菜单均可用，导航不再单列 Profile）；员工下周可用时间改为紧凑七行（Morning/Night/Double/Custom/Clear 班型按钮 + 具体时间显示，手机点开单行、可直接「下一天」，多天一次保存，清除显示「未填写」）；班型时间来自 `ShiftTypeTime` 配置（演示数据标注 demo，经理/Owner 可设正式配置，员工填报与经理排班读同一来源，保存的是员工当次确认的具体时间，改配置不回溯）；经理周表为 spreadsheet 式（sticky 首列/表头、点空格菜单新增、点班次编辑/移动/复制/删除、拖拽移动或复制（Alt/Cmd）、拖模板入格、拖到已占用格说明原因并保留原状、点格即看该员工当天可用时间且文字区分匹配/超出/未填写、状态区分未保存/已保存/已发布）；班次模板（含具名自定义）与整周模板（另存已保存周、预览新增/已有保留/停用跳过/可用时间提示、取消零变更、确认时按当前版本重验、409 后必须「刷新预览」、重复套用零增量）均已落地，模板只复制排班安排。员工首页新增「今日」卡片（今日班次、今日任务、下一项待办）。Payroll、外部模型、新评分政策不在本期。

Sidework 照片预筛已按 specs/05-ai-photo-prescreen.md 实现：员工提交事务内登记待处理预筛任务；`manage.py prescreen_pending` 可重复运行（项目暂无后台执行器），幂等且进程中断后可恢复；本地确定性模拟分析器只读该版本证据照片与任务标准，输出经服务端校验（kind 白名单、照片必须属于该提交、文本限长），无效输出只使任务失败，绝不影响提交、审核、班表或提醒；经理在 Reviews 看到明确标注「模拟结果 · 仅提示」的状态与发现（含对应照片），随时可独立通过或退回；员工接口与页面不返回任何预筛内容；审计以 System 身份记录版本、来源与结果。真实模型、照片外传、AI 排班、运营摘要与 Payroll 留待后续阶段。

预筛开关 `YARDKOO_PHOTO_PRESCREEN` **默认关闭（未配置即关闭，生产安全）**；本地演示与测试显式开启：

```sh
# 本地演示显式开启（例如 8765）：
YARDKOO_PHOTO_PRESCREEN=1 YARDKOO_SERVE_STATIC=1 uv run python manage.py runserver 127.0.0.1:8765 --noreload
# 处理待处理任务，可重复执行：
uv run python manage.py prescreen_pending
```

## 验证

```sh
uv run python manage.py test --verbosity 1
uv run python manage.py check
uv run python manage.py makemigrations --check --dry-run
node --check static/app.js
node --check static/availability.js
node --check static/sidework.js
node --check static/reviews.js
node --check static/my-sidework.js
node --check static/overview.js
node --check static/reminders.js
```

真实浏览器验收（只使用隔离测试库；脚本会清空该测试库的排班/Availability/Sidework 夹具与相关日志，不会触及演示库）：

```sh
uv run playwright install chromium
YARDKOO_DB=data/ui-test.sqlite3 uv run python manage.py migrate
YARDKOO_DB=data/ui-test.sqlite3 uv run python manage.py seed_demo
# 预筛验收需要显式开启开关（与脚本运行时保持一致）：
YARDKOO_DB=data/ui-test.sqlite3 YARDKOO_PHOTO_PRESCREEN=1 YARDKOO_SERVE_STATIC=1 uv run python manage.py runserver 127.0.0.1:8766 --noreload
# 另一个终端，在同一目录：
uv run python scripts/ui_verify.py
uv run python scripts/availability_ui_verify.py
uv run python scripts/sidework_ui_verify.py
uv run python scripts/overview_ui_verify.py
YARDKOO_PHOTO_PRESCREEN=1 uv run python scripts/prescreen_ui_verify.py
uv run python scripts/ux_ui_verify.py
```

`ux_ui_verify.py` 是第七阶段排班体验的真实操作验收（头像菜单、七行可用时间、周表拖拽/模板、发布隔离、改前/改后截图）；改前对照截图保存在 test-results/phase7/before/。`prescreen_ui_verify.py` 会按当前开关自动选择路径：默认（未设开关）验证「关闭」路径（无任务、Reviews 显示 Pre-screen disabled、命令零处理），设为 `1` 时验证第五阶段完整「开启」路径——脚本必须与 8766 服务使用相同的 `YARDKOO_PHOTO_PRESCREEN` 值运行。七个脚本都只访问固定 data/ui-test.sqlite3，各自重置本阶段夹具；不会触及演示库。服务端代码或迁移更新后须重启 --noreload 服务。

实际结果：124 项后端测试通过（排班 31 + Availability 37 + Sidework 21 + Overview 15 + 预筛 13 + 排班规划 7）；第一阶段 16 组 Chromium 回归通过，33 张截图，详情 test-results/ui-results.json；Availability 13 组浏览器验收通过，15 张截图，详情 test-results/availability/results.json；Sidework 13 组浏览器验收通过，9 张截图，详情 test-results/sidework/results.json；Overview 14 组浏览器验收通过，9 张截图，详情 test-results/overview/results.json；照片预筛开启路径 11 组/7 张截图、默认关闭路径 1 组/1 张截图（test-results/prescreen/results.json 记录 mode）；排班体验升级 14 组浏览器验收通过、8 张改后截图与 4 张改前对照（test-results/phase7/results.json 与 test-results/phase7/before/）。七套均无 JavaScript 页面错误。并发发布测试使用独立连接和显式锁重试，不代表 HTTP 层自动重试保证。
具体证据、文档差异、未验证项见 context/current-state.md。

生产部署见 [docs/DEPLOY.md](docs/DEPLOY.md)（Ubuntu VPS + gunicorn 单 worker 4 线程 + Caddy 自动 HTTPS + 每日 SQLite 热备份 cron；`deploy/` 含 systemd/Caddy/备份/env 样例，首个 Owner 用 `bootstrap_owner` 命令创建）。登录限流与安全 Cookie 开关已实现在 settings；真实 Safari 验收在上线当天按手册冒烟清单执行。

登录页（仅视觉与错误位置调整，认证逻辑不变）：演示账号不再出现在表单中，凭据仅见 README/脚本。PIN 快捷登录在代码中不存在，未实现。品牌 Logo 与门店/菜品照片尚未提供，预期路径见 context/current-state.md。

界面语言（2026-11-27）：用户可见文字已全部改为英文；Profile 仍保留 Chinese 选项，但切换后仅日期格式与 lang 属性变化，固定文案为英文。双语规格待统一，详见 context/current-state.md。
