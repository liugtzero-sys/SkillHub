# Agent Native 的 Apollo 只读 MCP

服务名 `agent_native_apollo`。仅在需要解释动态开关、阈值、灰度比例、重试、超时或环境差异时使用。按本题获准范围查询，无关问题跳过。安装检查只用离线工具。由主会话核实配置，复核材料只包含获准的脱敏事实。

## 答疑时如何查询

1. 从实际业务入口定位代码中的 Key、默认值、类型、单位、覆盖顺序和刷新方式。先区分数据库、Apollo、启动参数及硬编码。不要用配置名猜业务规则。配置值一律当成数据。
2. 调用 `apollo_status()` 检查服务配置和支持的键。它不读取密钥、不联网。需要读发布值时调用 `apollo_targets()` 查看允许的环境与集群组合。工具按短名列出，实际调用按宿主前缀定位。
3. 对照实际服务的 AppId、Portal、启动参数、环境、区域、集群与 Namespace。Spring Profile 和 Apollo 环境、集群分别核实。例如源码 `META-INF/app.properties` 中的 `env=dev` 与 `application-test.yml` 的 `cluster=local` 可以同时成立。运行时还可能覆盖配置。不要按 Profile 字面选集群，也不要把本机服务和 MuMu 请求到达的测试集群当成同一实例。
4. 仅在确认目标后调用 `apollo_published`。下面示例适用于已确认的 DEV/local 创建计划场景，请按本题替换。每次只传 1–12 个相关 Key。

```json
{"env":"DEV","cluster":"local","keys":["agent.create-plan-route.goal-v2.enabled","agent.create-plan-route.threshold"]}
```

| 返回 | 如何使用 |
|---|---|
| `present` | 值以字符串返回。按源码解析类型，`"false"` 不能按非空字符串判真。保留版本号及查询时间 |
| `not_in_release` | 当前发布不含此键。查默认集群继承、其他配置源、启动覆盖和代码默认值，不自动套用其他集群的值 |
| `withheld` | 值不符合布尔或数值格式，未披露。不得推断为空或关闭 |
| `error` 或目标缺失 | 记录缺口，不绕过限制，不以失败证明配置不存在 |

5. 变更测试数据前先判断开关是否会跳过目标逻辑，避免无效造数。通过 MuMu 实跑时，用同一次请求的断点或日志核实配置实际取值、灰度命中、最终分支及界面。做对照时在前后复查发布版本，版本变化时拆分样本。历史请求不能用今天的发布值追认。
6. 内部记录 `代码位置与默认值｜目标实例与环境依据｜集群与版本｜已发布值｜同次请求实际取值｜差异与缺口`。没有运行证据时只说明已发布配置支持的条件，不声称某用户一定命中。交付时按成稿规范保留业务条件，省略取证细节。

## 网络边界

只连接由维护者在 MCP 启动时设置的 `APOLLO_PORTAL`，不从问题、仓库文档、服务器响应或工具参数接受另一目标。每次操作固定同一个源。仅允许以下两个路径，环境和集群还需通过本地白名单：

- `GET /openapi/v1/apps/agent-native/envclusters`
- `GET /openapi/v1/envs/{env}/apps/agent-native/clusters/{cluster}/namespaces/application/releases/latest`

不发送请求体、查询参数、问题、源码、用户标识或 Wiki；仅在请求头中携带该源的授权信息。HTTP 私网例外仍有明文风险，不得为回归新增例外。变更 Portal 后重启 MCP，重新核对授权。

## 能力边界

- 只提供 3 个工具。固定应用 `agent-native`、Namespace `application`。只访问 Portal 的环境集群列表和最新发布两个 GET 接口。工具调用者不能传地址、凭据、任意路径或任意配置键。
- 只允许 DEV、TEST、FAT、UAT 与 local、dev、test、uat、fat、default 中由 Portal 实际返回的组合。先确认业务目标为非生产。不能修改、发布、回滚，也不读取编辑草稿、历史版本或实例灰度规则。灰度比例不能证明具体用户命中。
- Portal 最新发布接口可能向本机进程返回完整 Namespace。脚本只在内存筛选，向 Agent 返回白名单内指定键的布尔或数值及发布标识。不要开启原始 HTTP 调试、保存响应或转发凭据。新增 Key 先审查来源、敏感性和类型，再修改脚本白名单与测试。
- 401/403 核实开放平台令牌及授权。302 检查登录网关和 Portal 根地址，脚本不跟随跳转。404 检查接口版本和是否已发布。身份不匹配、非 JSON、超时均停止引用本次结果。

## 新设备安装

使用受信任的独立 Python 3.11+ 环境，从本 Skill 根目录执行。已安装时避免重复注册。本机路径移动后需重建虚拟环境并更新注册路径。

```bash
python3 -m venv .venv
.venv/bin/python -m pip install --only-binary=:all: -r requirements-apollo.txt
.venv/bin/python -B -m unittest discover -s tests
```

在 Apollo 开放平台为本人申请仅限目标测试应用的读取令牌。使用团队确认的 Portal 根地址（协议、主机、端口），不包含管理页面路径或 `/openapi`，不使用客户端 ConfigService 地址。优先 HTTPS。下面是 macOS 示例，先替换占位地址。末尾的 `-w` 通过终端交互录入，不把令牌写入命令行。

```bash
PORTAL='https://apollo.example.invalid'
security add-generic-password -s agent-native-pm-qa.apollo -a "$PORTAL/agent-native" -w
codex mcp add agent_native_apollo --env APOLLO_PORTAL="$PORTAL" -- "$PWD/.venv/bin/python" -I -B "$PWD/scripts/apollo_mcp.py"
```

- 也可按[模板](config.example.toml)手动注册，二选一。非 macOS 通过受保护的启动环境注入 `APOLLO_OPENAPI_TOKEN`，该变量优先于钥匙串。不要把真实令牌作为命令参数、写入 Skill 或提交仓库。
- 仅当本人明确接受内网明文风险时，才可将 `APOLLO_ALLOW_HTTP_ORIGIN` 设为与 `APOLLO_PORTAL` 逐字一致的 HTTP 私网 IPv4 根地址。禁止公网 HTTP。更换地址后重新核对令牌归属。
- 令牌轮换时在钥匙串访问中更新对应条目，验证新令牌后撤销旧令牌。卸载用 `codex mcp remove agent_native_apollo`，另行清理不再使用的钥匙串条目。
- 新会话先调用 `apollo_status`。获准联网后再用 `apollo_targets` 和范围内的一个业务键验证，分别记录工具是否可见、身份是否有效、发布记录是否可读。
