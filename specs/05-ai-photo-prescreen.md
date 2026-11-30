# 第五阶段 · Sidework 照片预筛（本地模拟）

## 目标与用户路径

员工提交照片证据照常成功并立即进入「待经理审核」；提交事务内登记一条待处理的预筛任务；可重复运行的本地流程处理该任务；经理在 Reviews 看到针对**当前提交版本**的「模拟结果」提示（可观察问题或无法判断），提示附对应照片，相关标准同屏可见；经理随时可独立通过或退回。员工无感知，接口与页面均不返回任何预筛内容。

本期仅交付本地确定性模拟分析器；真实模型、员工照片外传、AI 排班、运营摘要、改进建议与 Payroll 留待后续阶段。预筛对提交、审核、班表、分配或提醒没有任何写入权。

沿用现有 Django / SQLite / Session / 服务端权限 / 双语 / 左导航 / 审计。不部署、不提交、不推送。

## 范围与排除项

包含：提交事务内登记预筛任务；可重复的 Django 管理命令 `prescreen_pending`（项目尚无后台执行器，README 写明运行方式）；结果绑定提交版本且重复执行不产生重复结果；写回前版本复核；进程中断后待处理任务可恢复；输出校验层（模拟器或未来模型的无效输出不得影响业务）；Reviews 经理界面显示状态与发现；系统审计。

排除：真实模型调用与外部传输；照片内容或原始字节写入日志；预筛失败阻止人工审核；预筛自动通过/退回/提醒/改派；Owner 端显示（本期仅经理可见，Owner 展示待政策确认）；员工端任何展示。

## 角色、服务端权限与结果归属

| 角色 | 读取 | 写入 |
|---|---|---|
| Employee | 无预筛内容（接口与页面均不返回） | 无 |
| Manager | Reviews 中当前提交版本的预筛状态与发现 | 无（预筛不产生业务写入） |
| Owner | 本期不显示预筛（只读提交照旧） | 无 |

后台命令以系统身份运行，审计操作者记为 `System`（`Audit.actor` 允许为空、`role=System`）。结果序列化仅在经理侧 `reviews` 接口附加 `prescreen` 字段；员工 `mine`、经理/Owner `day` 等其余接口保持不变。照片仍经既有鉴权视图 `/api/sidework/photo/<id>` 读取，不新增公开路由。

## 数据规则与状态

- 新增 `Prescreen(submission OneToOne, status ∈ pending|completed|failed|superseded, engine, source, findings, error, created_at, processed_at)`。每提交版本至多一条，重复执行不产生重复行。
- 员工 `submit` 成功的同一事务内 `get_or_create` 一条 `pending` 任务（功能开关 `PHOTO_PRESCREEN_ENABLED`，本地默认开、生产默认关，见 README）。开关关闭时不建任务，经理照常审核。
- 命令只处理 `pending`：分析→校验→写回三步；`failed` 为终态（不自动重试，人工审核照常）；写回前复核该提交仍是其分配的**最新版本**，否则记 `superseded`，绝不作为当前提示。
- Reviews 只显示最新提交绑定的预筛：员工重做后新版本有自己的待处理任务，旧版本结果不串显。
- 进程中断：`pending` 行持久化，下次运行命令即恢复，无需手工修补。

## 模拟分析器（确定性、可复现）

`analyze(submission)` 输入仅含该版本的证据照片、任务标准与证据要求；不含参考图、凭据或任何其他员工资料。同一输入永远得到同一输出：

1. 无证据照片 → `unverifiable`（界面显示「无法判断」）。
2. 照片文件名含 `blur` → `blurry`（「图片模糊」），附该照片。
3. 照片文件名含 `dark` → `dark`（「图片过暗」），附该照片。
4. 标准/证据要求含 `close-up` 或 `特写`，且无照片文件名含 `close` → `area_missing`（「标准要求的区域未入镜」），附首张照片。
5. 其余情况 → 无发现（界面显示「未提出问题」）。

## 输出校验层（模型输出视为不可信）

写回前逐条校验：`kind` 必须在白名单内；`photo` 若存在必须属于**该提交**的证据照片（不得引用其他提交）；`note` 为字符串且 ≤200；字段集合受限、列表 ≤20。任何违规 → 任务记 `failed`（含简短错误码），不写发现、不改任何业务对象、经理照常审核。分析器抛出异常同样记 `failed`。

## 界面与状态文字

- Reviews 每张待审卡片增加「模拟结果 · 仅提示」区块（en: *Simulated result · advisory*），状态区分：`off` 关闭（未启用）、`pending` 待处理、`completed` 完成（逐条显示发现；无发现显示「未提出问题」）、`failed` 失败（显示请人工审核）、`unverifiable` 发现显示「无法判断」。每条发现附对应照片链接；标准与证据要求已在卡片显示。
- 经理的通过/退回操作与预筛状态互不影响；预筛不出现按钮、不代填理由。
- 英中状态文字；手机单列布局；员工页面与接口断言不出现预筛文案。

## 审计

`action=prescreen`、`object=submission:<id>`、操作者系统（`actor=NULL, role=System`）、`result` 为 `completed|failed|superseded`；`details` 记提交版本、`engine`、`source`、发现 `kind` 列表、照片数量与提交人 ID（结果归属所需），不写入照片字节、文件内容、凭据或无关员工资料。Overview 审计列表把空操作者显示为「System/系统」。应用内只读，更正追加记录。

## 已批准决定与待确认

已批准：仅照片预筛；本地确定性模拟并明确标注「模拟结果」；生产默认关闭；提交与审核不依赖预筛完成；预筛无业务写权；重复执行幂等；版本绑定与复核；输出校验层；系统审计。

待确认：真实模型与外部传输；预筛失败重试策略；处理时效与超时阈值；Owner 是否可见预筛；员工是否可看到拒绝原因的 AI 提示；预筛结果的留存期限；生产开关默认值。

## 验收

| 场景 | 步骤与预期 | 实际结果 |
|---|---|---|
| 未运行预筛可审核 | 提交后不运行命令：经理 Reviews 正常通过/退回；界面显示待处理（模拟） | PASS：`test_manager_reviews_with_pending_and_completed_prescreen`；浏览器运行前退回成功并显示「Pre-screen pending · simulated analysis」 |
| 模拟完成与隔离 | 运行命令后经理看到带照片的发现与「模拟结果」标注；员工接口与页面无任何预筛内容；Owner 端不显示 | PASS：`test_only_managers_receive_prescreen`；浏览器发现行（图片模糊/区域未入镜/图片过暗/未提出问题）附照片链接，员工 API/页面与 Owner API/页面均无预筛内容 |
| 重做不串版本 | 员工重做后新版本待处理，旧版本发现不再显示为当前提示；命令复核后旧任务 `superseded` | PASS：`test_redo_gets_own_task_and_old_result_never_shows_as_current`、`test_stale_pending_task_is_marked_superseded_on_writeback`；浏览器重做后卡片仅显示待处理 |
| 幂等与恢复 | 重复运行命令不产生重复结果；提交后模拟进程中断（不运行命令）再运行可恢复 | PASS：`test_command_completes_once_and_is_repeatable`、`test_interruption_recovery`、`test_submit_registers_pending_task_in_transaction`（提交回滚不留孤儿任务）；浏览器重复运行为零增量 |
| 出错照常审核 | 分析器异常或返回无效字段（未知 kind、引用他人照片、超长文本）→ 任务 `failed`、无业务写入、经理仍可审核 | PASS：`test_invalid_analyzer_output_fails_the_task_without_business_impact`、`test_findings_never_reference_other_submission_photos`（含引擎崩溃后经理仍通过） |
| 无业务影响 | 模拟器输出任何内容均不触发提交/审核/班表/提醒变更 | PASS：上述测试断言 Submission/Review/Reminder/Assignment 不变；浏览器在显示模拟结果时经理实际通过 |
| 审计与回归 | `prescreen` 审计含版本、来源与状态，操作者为 System，不含照片内容；重跑前四阶段回归（含 Owner 实际打开 Sidework 用例）；Reviews 英中界面与手机布局检查；分别记录自动断言与人工视觉检查结果 | PASS：`test_prescreen_audit_is_system_scoped_and_minimal`；113 项后端测试（31+37+21+12+12）；前四阶段浏览器回归 16/33、13/15、13/9、11/7 全部通过；预筛浏览器验收 11 组/7 图（含 Owner 打开 Sidework、英中 Reviews 与手机布局）；**截图未做人工视觉检查，待视觉评审** |

### 验证说明

- 命令在本进程内对同一隔离数据库执行；分析器失败路径无法对运行中的服务进程注入，由后端测试以异常与无效输出注入覆盖。
- 预筛功能开关本地默认开启以便验收；生产部署必须默认关闭（`YARDKOO_PHOTO_PRESCREEN=0`），见 README。

完成后回填规格、README.md 和 context/current-state.md，给出实际命令、通过项、证据位置和未验证项。
