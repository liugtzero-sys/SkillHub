# 新同事安装、API 配置与自检

适用于 Agent Native 项目。以下示例按 macOS、zsh 和示例工具链编写。Windows 请使用同一运行环境内的可执行文件和路径，避免把 macOS 路径直接搬进 Windows 或 WSL。版本是示例基线，安装时遵循公司的软件来源和版本要求。

## 先选需要的能力

主会话负责串行取证，不需要配置并行服务。先检查源码、IDEA Debug 和 MuMu 测试环境。独立复核在取证后进行，单独核对可用模型与资料授权。

| 要做的事 | 安装或开通什么 | 没有时能确认什么 |
|---|---|---|
| 阅读项目、Astra 主答 | 可访问仓库的 Codex、Git、Astra 6.3 High | 只能分析已提供的材料 |
| 自动定界与增量知识 | macOS 或 Linux、Python 3.11+、Git；可选本地 CodeGraph，见[地图配置](project-map.md#4-部署与维护) | 无图时以源码检索补位，不替代双端实测 |
| DeepSeek 双轮核验 | Python 3.11+、Codex CLI、已获批准的网关和两个模型的权限 | 仍可主答，标为待复核 |
| 查 Apollo 已发布的业务开关和阈值 | [只读 MCP](apollo.md)、Python 3.11+、Portal 读取权限 | 可核对源码默认值或同次运行证据，缺少发布对照 |
| 查动态提示词、会话和任务 | DBX Desktop、单独启用的 dbx-mcp、测试 MySQL 只读连接 | 不能证明测试库当前配置或落库结果 |
| 查测试集群请求 | Node.js、Elasticsearch MCP、ES 只读 API Key | 可查本机日志，不能宣称集群已验证 |
| 查公司背景、业务指标 | 飞书 CLI、公司应用和个人文档授权，按需申请 BI 看板访问 | 用代码和已有材料，标清缺口 |
| 启动服务、造数和复现 | JDK 21、仓库 Maven Wrapper、IntelliJ IDEA 和隔离测试环境、MuMu 安卓速境 App、获准的 STP MCP | 仅能复核历史样本或分析源码 |

DBX 和 Elasticsearch 是两个独立的本机 MCP 服务。Codex 用 stdio 启动它们。MySQL、ES 集群和模型网关由公司提供，不需要在同事电脑上再部署。这里的配置归 Codex 使用，和 Java 服务自己的 `mcp-servers.yml`、Spring AI、Apollo 配置分别管理。不要把 MCP、网关或飞书凭据放进代码、压缩包、聊天或日志。

## 1. 装入 Skill 与基础工具

1. 优先核对个人安装 `${CODEX_HOME:-$HOME/.codex}/skills/agent-native-pm-qa`。若需项目安装，才把同名技能目录放入 [Codex 标准仓库技能目录](https://developers.openai.com/codex/skills/) `.agents/skills/`。若当前客户端已能发现本项目的 `.codex/skills/`，也可沿用该位置。选一个可被当前客户端发现的位置，避免重复安装。确认目录下直接有 `SKILL.md`。重新打开项目，在新会话里选择 `$agent-native-pm-qa`。
2. 已有 Codex 客户端时先检查终端能否执行 `codex --version`。复核脚本按 PATH 查找 CLI。若桌面端已带 CLI，优先用配套版本。缺少工具时从公司软件中心安装 Git、Python 3.11+ 和受支持的 Node.js LTS（含 npm），或在已配置 Homebrew 的 macOS 上按需执行下面的命令。仅部署纯代码答疑时可跳过不相关项。
3. 在负责启动 Codex 的同一用户环境检查路径。Node.js 同时供 ES MCP 与飞书 CLI 安装使用。复核脚本仅依赖 Python 标准库。

```bash
# 按需安装，已有可用版本时跳过
brew install git python node
npm install -g @openai/codex

git --version
python3 -c 'import sys, tomllib; print(sys.version)'
node --version
npm --version
codex --version
command -v node
command -v codex
```

示例以项目根为当前目录。在后续命令中复用下面的变量，按实际安装位置调整。

```bash
SKILL_DIR="${CODEX_HOME:-$HOME/.codex}/skills/agent-native-pm-qa"
if [ ! -f "$SKILL_DIR/SKILL.md" ]; then SKILL_DIR="$PWD/.agents/skills/agent-native-pm-qa"; fi
if [ ! -f "$SKILL_DIR/SKILL.md" ]; then
  SKILL_DIR="$PWD/.codex/skills/agent-native-pm-qa"
fi
PYTHON="$(command -v python3)"
if ! "$PYTHON" -c 'import tomllib' 2>/dev/null && [ -x "$HOME/.local/bin/python3" ]; then PYTHON="$HOME/.local/bin/python3"; fi
"$PYTHON" -c 'import tomllib'  # 未通过时先换用本机 Python 3.11+ 再继续
CONFIG_HOME="${CODEX_HOME:-$HOME/.codex}"
test -f "$SKILL_DIR/SKILL.md"
"$PYTHON" -B "$SKILL_DIR/scripts/review.py" --help
```

### 脚本因 Python 版本过旧无法运行：先升级工具版本，不回避

地图定位、沉淀、复核与短答检查脚本均要求 Python 3.11+。运行时报 `No module named 'tomllib'`、`datetime.UTC` 不存在等版本错误时，升级本机 Python 后重跑原命令，不要跳过脚本，也不要改用口述代替 `record` 或复核。

```bash
# 1. 已有 Homebrew 的 macOS：
brew install python            # 或 brew install python@3.12
# 2. 没有 Homebrew 时，可用 uv 安装独立 Python：
#    从 https://github.com/astral-sh/uv/releases 下载 aarch64-apple-darwin 压缩包，
#    解压后把 uv 放入 ~/.local/bin，然后执行：
~/.local/bin/uv python install 3.12
# 3. 用新解释器重建 skill 虚拟环境（已有旧 venv 直接重建，venv 是可重建产物）：
~/.local/bin/uv venv --python 3.12 "$SKILL_DIR/.venv"
"$SKILL_DIR/.venv/bin/python" -c 'import tomllib, datetime; print(datetime.UTC)'
```

验证通过后，用同一解释器重跑刚才被阻塞的命令（`locate`、`record`、`review.py`、`check_conclusion.py`），并在交付中如实说明工具升级与补跑结果。系统自带旧版 Python（如 macOS 的 3.9）不能运行这些脚本，不能作为跳过步骤的理由。

## 2. 合并配置与保管凭据

打开 [config.example.toml](config.example.toml)，按需合并到 `$CONFIG_HOME/config.toml`，默认是 `~/.codex/config.toml`。先备份已有文件。可用编辑器对照修改。保留其他模型、MCP 和已有可用认证。顶层键必须在首个 `[表]` 前，同名表只能定义一次。替换模板中三处 `/ABSOLUTE/PATH/TO/...`，TOML 内不要依赖 `~` 或 `$HOME` 自动展开。不要直接复制他人的完整配置。参数含义参见 [Codex MCP 配置说明](https://developers.openai.com/codex/mcp/)。

| 连接 | 从哪里取得 | 在哪里配置 |
|---|---|---|
| 授权模型网关 | 向公司模型平台申请可用的个人凭据及 Astra、DeepSeek 权限 | 通过已批准的凭据管理方式让 Codex 进程获得 `PM_QA_API_KEY`，模板的 `env_key` 指向这个变量名 |
| 测试 MySQL | 向测试库负责人申请主机、端口、只读账号和必要的网络、TLS 或隧道信息 | 只在 DBX Desktop 的连接设置中填写 |
| Elasticsearch | 向日志平台管理员申请受限的个人 ES API Key | 让 Codex 进程获得 `ES_API_KEY`，模板用 `env_vars` 传给 ES MCP |
| 飞书 | 公司批准的飞书应用和个人 OAuth 授权 | 在 `lark-cli` 本地配置，详见第 6 节 |

模型和 ES 使用各自的凭据。若当前网关配置已能使用，沿用现有认证即可。模板采用环境变量，不附真实值。个人终端可用以下 zsh 命令临时输入所需密钥，输入不回显。只在自己的可信终端执行，不要求用户把密钥发给模型。

```zsh
read -rs 'PM_QA_API_KEY?输入个人网关密钥并回车 '
printf '\n'
export PM_QA_API_KEY
read -rs 'ES_API_KEY?输入 ES 编码后的 API Key 并回车 '
printf '\n'
export ES_API_KEY
```

仅在同一终端启动的子进程能继承上述临时变量。已打开的桌面端不会自动更新。桌面用户按公司方式注入到实际启动环境后重启 Codex，或从该终端启动 Codex CLI。不要把密钥写入命令参数。若测试资源要求公司网络或 VPN，先连通网络。

## 3. Astra 和 DeepSeek 网关

模板将 `model_provider` 指向 `custom`，把占位地址 `https://gateway.example.invalid/v1` 替换为获批的 HTTPS 网关地址，使用 `responses` 协议。主答用 `gpt-6.3-astra`、`high`，脚本自动选择 `deepseek-v4-pro`、`high`。网关是否开放这些 ID 以公司配置为准。这里不需要另填 DeepSeek 官方 API Key。顶层设置影响使用同一配置的其他会话，已有企业配置时先核对再合并。

先确认批准范围，用模拟数据试跑。下方命令中的 `gateway.example.invalid` 必须换成同一网关的小写主机名，不含协议、路径和端口。占位地址会被拒绝。脚本会自动在无项目资料的临时目录启动 CLI。下例会调用模型两次，可能产生用量。为便于从不同目录调用，以下沿用第 1 节的变量。

```bash
"$PYTHON" -B "$SKILL_DIR/scripts/review.py" --approved-host gateway.example.invalid <<'JSON'
{"question":"模拟题，结束一定送达吗？","evidence":{"E1":"甲已结束并送达","E2":"乙已结束但投递失败"},"claims":{"C1":"所有已结束任务都已送达"}}
JSON
```

预期有独立答案 `independent`、覆盖 C1 的 `checks` 及“需人工纠错”。只回问候、未覆盖 C1 或引用不存在均不算通过。脚本拒绝不匹配的网关、提供方或 CLI 标识。此时核对实际配置文件、模型开通情况、CLI 版本和 PATH。公司网关凭据不等于向下游发送项目资料的授权。脚本复核时禁用 MCP，由主会话先在批准范围内查证，再提供必要的脱敏证据。

## 4. DBX Desktop 与 DBX MCP

下方的 `demo_test`、`demo-app-*` 和所有 `.invalid` 域名都是占位符。使用前替换为本地获批配置。

1. 从公司软件中心或 [DBX 官方发布页](https://github.com/t8y2/dbx/releases) 获取与团队一致的 **DBX Desktop 数据库客户端**。示例版本为 0.6.81，包含“设置 → MCP”。避免安装同名的其他 CLI。
2. 在 DBX 新建 MySQL 连接，连接名和默认库均为 `demo_test`。使用第 2 节取得的连接参数，测试连接成功后保存。数据库侧只授予所需的只读范围。
3. 按 [DBX 官方 MCP 指南](https://dbxio.com/en/docs/mcp) 在“设置 → MCP”安装或启用本机服务，进入权限管理，选择仅允许指定连接，勾选 `demo_test`，限制为同名库和只读模式后应用。注意 DBX 端权限可能影响该用户的其他 MCP 客户端。采用页面提供的本机程序路径。macOS 可用以下命令检查常见路径。
4. 将模板的 `[mcp_servers.dbx]` 合并到个人配置。保留七个只读工具的白名单。DBX 管理数据库凭据，无需在 Codex 配置中重复填写密码或另配 DBX API Key。

```bash
# 优先使用 Desktop 设置页安装。若未安装，也可单独用 Homebrew 安装
# brew install t8y2/tap/dbx-mcp
# printf '%s\n' "$(brew --prefix)/bin/dbx-mcp"
test -x "$HOME/.dbx/bin/dbx-mcp" && printf '%s\n' "$HOME/.dbx/bin/dbx-mcp"
```

让 Codex 先用 `dbx_list_connections` 和 `dbx_list_databases` 检查范围，再用 `dbx_query` 发送以下参数。预期返回一行 `demo_test` 和 `1`。工具能启动但看不见连接时，回到 DBX 核对 MCP 导出的连接、库和授权用户。

```json
{"connection_name":"demo_test","database":"demo_test","sql":"SELECT DATABASE() AS current_db, 1 AS ok","max_rows":1}
```

## 5. Elasticsearch MCP

[Elastic 官方已将该独立服务标为弃用](https://github.com/elastic/mcp-server-elasticsearch)，仅保留关键安全更新。新环境先询问平台管理员有无获批的替代连接器。若需兼容本项目已有工具，按[对应的 Node.js 版说明](https://github.com/elastic/mcp-server-elasticsearch/tree/v0.3.1)使用 `@elastic/mcp-server-elasticsearch@0.3.1`。这个版本要求 Node.js 18 或更高版本，优先用公司支持的 LTS。只在允许使用该版本的测试环境部署。若团队改用其他连接器，请核对启动方式、认证方式及查询参数，勿直接套用此模板。

```bash
ES_MCP_DIR="$HOME/.local/share/agent-native/es-mcp"
mkdir -p "$ES_MCP_DIR"
npm install --prefix "$ES_MCP_DIR" --save-exact @elastic/mcp-server-elasticsearch@0.3.1
command -v node
ES_ENTRY="$ES_MCP_DIR/node_modules/@elastic/mcp-server-elasticsearch/dist/index.js"
test -f "$ES_ENTRY" && printf '%s\n' "$ES_ENTRY"
```

将 `command -v node` 输出填到 `command`，第二个绝对路径填到 `args`。合并模板中的 `[mcp_servers.elasticsearch]` 及其 `.env` 子表。将 ES 占位地址 `https://logs.example.invalid` 替换为本机获批的测试地址。按实际索引名申请 `demo-app-*` 索引的 `read` 和 `view_index_metadata` 权限。使用编码后的 API Key，不加 HTTP 头前缀。遇到企业 CA 问题按管理员提供的证书链配置，保留 TLS 校验。

在新会话中调用 `search`，参数如下。该查询只检查近五分钟，请求不返回日志正文。成功执行即可，即使这段时间没有日志。再用 `get_mappings` 核对实际日索引字段。若 `list_indices` 被禁止或缺少监控权限，直接使用已知日索引或时间窗聚合即可。

```json
{"index":"demo-app-*","queryBody":{"size":0,"query":{"range":{"@timestamp":{"gte":"now-5m","lt":"now"}}}}}
```

## 6. 飞书 CLI、BI 与其他可选工具

- **可选业务文档**：默认不启用。见[目录、篇名、类型与自动归类](handbook.md)。本地 Markdown、TXT 不依赖飞书；仅选飞书云文档时需个人 CLI 的目录列表、文档读写及共享设置读取权限。下面的只读搜索示例不等于具备写入权限。绑定只留本机，不能用表格权限代替文档权限。

- **飞书**。参阅[飞书 CLI 官方说明](https://github.com/larksuite/cli)。示例采用 `@larksuite/cli@1.0.101`。安装后使用公司已批准的应用。首次在个人终端运行 `lark-cli config init`，按提示选择已有应用并配置 App ID、App Secret。已有可用配置时跳过初始化。仅阅读文档时只申请搜索与所需文档阅读权限，以下是权限检查示例。完成浏览器中的个人授权，具体阅读权限按 CLI 和应用提示补齐。
- **BI**。使用团队看板、指标字典及本人有效的只读权限。这个 Skill 未绑定独立 BI API。没有权限时不得用测试库推算生产指标。
- **本地复现**。从公司软件中心或发行方安装 JDK 21 和 IntelliJ IDEA。配置公司 Maven 仓库及测试环境依赖，使用仓库自带的 Maven Wrapper。用 `java -version`、`sh ./mvnw -v` 核对环境。IDEA 打开根 `pom.xml`，选 JDK 21、项目的启动类 和 `test` profile。仅在主会话已自行定位范围且测试环境与操作获准时启动，核对实际服务端口。不要把生产凭证复制到测试环境。
- **MuMu**。见[安卓实测路线](mumu.md)。自检只核对本机可用工具、设备状态与版本，不发业务请求、不变更网络或登录状态。
- **STP 造数 MCP**。已有接入先自检。新设备按[个人令牌与 Codex 快速接入](stp-access.md)配置，使用平台生成的服务段。自检只核对工具和无业务数据的路由，不查账号或试写。实跑另按[造数指南](stp.md)核对权限。
- **飞书多维表格**。文档搜索权限不等于多维表格的读写权限。单独核对表、视图、字段和当前身份的授权；使用[单格写入规范](delivery.md)。授权不足不自动扩大权限，可用已有授权的记录详情。

```bash
npm install -g @larksuite/cli@1.0.101
lark-cli --version
# 仅首次配置时执行
lark-cli config init
lark-cli auth login --scope "search:docs:read docs:document.content:read docx:document:readonly"
lark-cli auth check --scope "search:docs:read docs:document.content:read docx:document:readonly"
lark-cli docs +search --as user --query '产品定位' --page-size 1
```

若报 `missing_scope`，先核对应用是否已开通相应权限，再按缺失项重新授权。阅读和搜索可以分别获准。有阅读权限但缺搜索权限时，可用已知文档地址执行 [项目走读里的读取命令](project-map.md)。不要在共享记录里打印登录码或账户资料。

## 7. 验收与故障排查

只核实所需 MCP 在工具清单中的可用性；如用 `codex mcp list`，只在本机筛选服务名和启用状态，不回显完整配置。列表只能确认已注册。新开会话做只读验证，可把下面这段交给 Codex。

> 请按 agent-native-pm-qa 的 setup.md 只做环境自检。检查命令是否可用和 MCP 工具是否可见，分别执行第 4 节的测试库只读查询、第 5 节不返回日志正文的查询，按需核对飞书文档搜索与表格权限、MuMu 设备和 STP 路由发现。只报告通过、缺失、失败原因和下一步。不要显示配置全文、凭据、个人数据或日志，不启动业务服务、不造数、不向复核模型发送代码。

| 现象 | 优先检查 |
|---|---|
| 找不到工具或启动超时 | 重启客户端，检查配置文件位置、程序绝对路径、执行权限、Node 入口与依赖，确认工具白名单 |
| 401、403 | 按报错系统分别核对凭据是否注入、有效期、模型或索引授权、网络来源限制。无需把密钥粘贴给 AI |
| 网络超时、证书错误 | 公司网络、VPN、DNS、TLS 信任链、数据库隧道 |
| 复核脚本报待复核 | 确认 Python 3.11+、Codex CLI、网关和模型权限。保留已确认部分，说明复核缺口 |
| 脚本报 Python 版本错误或缺少 tomllib | 按第 1 节升级本机 Python 3.11+ 并重建 venv 后重跑；不跳过脚本，不以口述代替沉淀或复核 |
| 有运行记录但 ES 无命中 | 检查索引日期、UTC 转换、采集位置。按[实测取证手册](evidence.md)区分本机和集群请求 |

模型执行普通问题时只检查该题需要的工具。若实跑受阻，说明具体缺口，不把已有材料当作本次实测。安装软件、变更个人配置、开通权限或调用付费服务按当前授权进行，不把安装作为所有问题的前置条件。
