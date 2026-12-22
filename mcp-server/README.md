# skillhub-mcp：面向团队的轻量 SkillHub

通过一个零依赖的 stdio MCP 服务端，把本 GitHub 仓库中的技能实时暴露给团队成员的 Codex。

```
你在 GitHub 维护技能 ──push──▶ 成员本地的 skillhub-mcp 自动 git pull（TTL 缓存）
                                    └─▶ Codex 通过 MCP 工具直接使用最新技能（零重装）
```

## 成员接入（一次性，约 1 分钟）

前置条件：本机已安装 [Node.js](https://nodejs.org) ≥ 18 和 git。

### 方式一：命令行（推荐）

```bash
codex mcp add skillhub -- npx -y -p github:liugtzero-sys/SkillHub skillhub-mcp
```

### 方式二：手动编辑配置文件

编辑 `~/.codex/config.toml`，添加：

```toml
[mcp_servers.skillhub]
command = "npx"
args = ["-y", "-p", "github:liugtzero-sys/SkillHub", "skillhub-mcp"]
```

验证：`codex mcp list` 应能看到 `skillhub`。

## 使用方式

在 Codex 会话中直接说：

- 「用 skillhub 的 list_skills 看看有哪些技能」
- 「用 skillhub 的 get_skill 获取 agent-native-pm-qa 技能，并按它执行」

Codex 会自动调用 MCP 工具。三个工具：

| 工具 | 作用 |
| --- | --- |
| `list_skills` | 列出仓库中全部技能（名称 + 简介） |
| `get_skill(name)` | 返回指定技能的完整 SKILL.md 及目录内文件清单 |
| `read_skill_file(name, file)` | 读取技能目录内的参考资料/脚本（如 `references/xxx.md`） |

## 更新机制

- 作者在 GitHub 上更新技能并 push 后，成员**无需任何操作**。
- 成员每次调用 MCP 工具时，若距上次拉取超过 TTL（默认 300 秒），服务端自动 `git fetch + reset` 到最新提交；TTL 内的调用直接读本地缓存。
- 拉取失败时自动回退到本地缓存，并在结果中附加提示。

## 可选配置（环境变量）

在 `[mcp_servers.skillhub]` 下追加 `env` 段：

```toml
[mcp_servers.skillhub.env]
SKILLHUB_REFRESH_SECONDS = "60"      # 拉取间隔，默认 300 秒
SKILLHUB_REPO = "https://github.com/liugtzero-sys/SkillHub.git"  # 默认本仓库
SKILLHUB_BRANCH = "main"             # 默认 main
SKILLHUB_TOKEN = "<只读 PAT>"         # 仅私有仓库需要（见下）
```

### 私有仓库

如果技能仓库是私有的，请为成员生成一个**只读** fine-grained Personal Access Token（仅授予该仓库 Contents: Read），
让成员通过 `SKILLHUB_TOKEN` 环境变量传入。公开仓库无需任何凭据。

## 技能作者侧（本仓库维护规范）

- 每个技能 = 仓库根目录下的一个文件夹，内含 `SKILL.md`（带 YAML frontmatter，`name` 用 kebab-case、`description` 非空）。
- 技能的其他资料（如 `references/`、`scripts/`）随文件夹一起提交，成员可通过 `read_skill_file` 读取。
- push 即发布，无需任何额外步骤。

## 本机手动运行（调试用）

```bash
git clone https://github.com/liugtzero-sys/SkillHub.git
node SkillHub/mcp-server/index.js   # 从 stdin 读 JSON-RPC，向 stdout 写响应
```
