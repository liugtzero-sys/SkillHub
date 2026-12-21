# 速境造数平台 MCP（STP）

优先使用本机已接入的 `speediance_testing_platform`（工具前缀常见 `mcp__speediance_testing_platform`）。以下写工具短名；逐次以当前工具清单、参数定义和实际返回为准。**本页不是造数授权。** 主会话唯一操作；用户明确限制只读时不发新的平台业务请求。环境自检仅确认注册与无业务数据的路由发现，如 `stp_list_endpoints(keyword="data-generate", limit=2)`；发现工具不代表有具体账号权限或已完成造数。

## 1. 先确认是否需要

1. 明确要验证的条件、缺少的数据和最小对照。已有隔离样本足够，直接用；不要先批量造数或清理环境。用户只要求修改 Skill 时不跑业务。未获准操作账号时，先说明所需环境、账号别名、改动、潜在影响与恢复方案。
2. 锁定测试账号和范围：显式传 `env=test`（只有用户指定且获准才换 `dev` 或 `uat`），`host_type=CN` 用测试手机号，`UC` 用海外测试邮箱（`US` 兼容时仍优先用 `UC`）。匹配本次 App、目标区域与服务实际环境；不把相同 ID 当成跨环境同一人。DBX 某连接只读可见不代表它就是本次测试库。严禁生产。账号、手机号、邮箱、密码、令牌、原始健康数据和 OSS 链接都不写入 Skill、报告、飞书或复核材料。
3. 先记录目标状态和允许变更的字段、时间窗、恢复能力。若用户要求复用测试账号，创建新账号不是替代方案。不可回退或可能改变他人使用状态时优先选择可丢弃的专用测试账号。未获得相应范围授权就不执行。已有授权时只补缺失项，不能把“必要时可以造数”扩大为删除账号、改会员、重置目标、清全部缓存或发起外部 AI 排查。

## 2. 根据所需条件选择专用工具

| 目的 | 工具与关键参数 | 边界 |
|---|---|---|
| 核对目标账号 | `stp_check_mobile_account` 查注册，`stp_get_user_id` 查对应 ID | 只核获准账号。`stp_get_user_token` 会返回登录凭据，常规答疑不用；不要为方便而获取或披露令牌。 |
| 找已有样本 | `stp_find_users_by_device(device_type,limit)`：0 无设备、1 仅 Monster、2 仅 Pal、3 仅 VeloNix、4 多设备；`stp_goal_data_manage(action="list_users",goal_types=[…],list_length=…)` | 只在授权测试池按最小条数查；找到候选不代表可登录或修改。目标类型按工具定义核对，不将设备枚举当目标枚举。 |
| 新建隔离测试账号 | `stp_create_mobile_account`，按需 `enable_member/member_type`、`bind_device/device_types` | 仅有专门授权才创建；不要自动开会员或绑定设备。创建支持的设备与查询枚举不同。`stp_delete_mobile_account` 是注销，不是默认清理步骤。 |
| 会员及训练目标 | `stp_manage_membership(action,business_type)`；`stp_goal_data_manage(action="update_calorie" 或 "modify_creation_time")` | 核实会员业务类型、原状态、进行中目标、单位和回拨方向；切勿仅传账号依赖默认开通。变更前确认具体动作。 |
| 只缺一项健康指标 | `stp_health_metric_manage(metric,action="query",params=…)`，必要时 `generate`；`nutrition_score` 可 `profile` | 覆盖身体年龄、身体状态、夜间监测、训练状态、肌肉负荷、力量评分和营养评分。按指标核对日期、单位、来源、窗口和参数；`body_condition` 用 `user_id`。仅明示支持时才用 `dry_run`。`cleanup` 不是查询。 |
| 多模块一键造数 | `stp_data_generate_submit` → `stp_data_generate_status(env,job_id)` | 明确 `modules` 中 `health_upload`、`muscle_load`、`strength_score` 的布尔值，仅打开所需模块，并给对应配置。不要为了一个指标铺齐所有数据。 |
| 模拟上报而非直接填结果 | `stp_health_upload_submit(payload=…)` → `stp_health_upload_status(env,job_id)` | 确认数据源、类型、绝对日期、天数与时区；保持同一个账号标识，别把上报受理当成计算完成。 |
| 压力评分 | `stp_stress_score_manage` 的 `available_dates`、`mongo_available_dates`、`mongo_query` 用于核对；`calculate`、`upload` 会触发业务 | 先检查已有日期和来源；未经批准不上传文件或触发计算。 |
| 复现缓存或频控 | `stp_goal_cache_cleanup(cache_type=…)`、`stp_survey_freq_cleanup(identifiers=…)` | 仅限问题确需且用户授权的最小对象；前者不要依赖默认 `both`，后者可能连记录一起清除。不能为了方便重复触发而清理。 |
| 长尾接口或排查 | `stp_list_endpoints` 先查定义；已核实路径、权限和副作用后才考虑 `stp_call_endpoint`。已有排查可用 `stp_log_rca_get_report`，新建 `stp_log_rca_create` 需额外核实数据共享与成本 | 优先专用工具；不得用通用接口绕过权限或推测路径。AI 排查报告只作线索，回到原始证据。`stp_skill_search`、`stp_skill_get_detail` 仅查平台技能资料，不等于业务运行证据，也不自动签发安装链接。 |

## 3. 执行与回读

- 最小示例：要验证“已有肌肉负荷是否影响推荐”，先按获准测试 ID 查询 `metric=muscle_load` 的已有结果。若已有满足条件的对照，不再造数。否则确认目标日期与允许预设，按同一指标 `generate` 最小造数，再 `query` 核对。除目标变量外尽量保持版本、账号条件、设备、时区、训练输入相同。该示例不是默认动作或业务结论。
- 异步作业仅提交一次。保留 `env`、作业号、样本别名及起止时刻；用对应 `status` 退避查询（例如 2、5、10、20、30 秒，最多 5 次，遵循平台限速与用户时限）。终态立即停止；逐项核对模块成败、日期、条数和错误。同步返回直接核实业务结果。超时、部分成功或返回不明先查已有任务/业务状态，不自动重提；未能确认生效就标明阻塞。
- 至少经一次独立业务回读确认数据已对目标账号可见（专项查询、获准的只读 DBX 或 App）。平台任务成功不等于 App 已刷新，更不等于 Agent 使用了该项。回到 [MuMu](mumu.md) 和 [IDEA](evidence.md)，核实同一测试对象在本次请求中的实际取值及后续结果。
- 仅在授权范围内恢复本次改动并核验，不为恢复而扩大权限。无法安全还原时记录剩余影响和待处理动作，不假称已恢复。工具缺失时先读[自检指南](setup.md)，有授权才可使用原有平台页面；通道受阻时遵循主流程，不改生产、不绕过权限、不以造数或模拟结果替代真实验证。
