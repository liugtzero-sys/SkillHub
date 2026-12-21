# SkillHub

个人 Codex 技能集合。每个技能有独立的同名目录，包含使用说明、`SKILL.md` 和所需的参考资料与脚本。

## 技能目录

| 技能 | 分支 | 用途 |
| --- | --- | --- |
| [agent-native-pm-qa](agent-native-pm-qa/) | `main` | 解答产品功能与 Agent 意图问题，结合代码、数据库、日志和双模型复核 |
| [agent-native-pm-qa-sub-agent](https://github.com/liugtzero-sys/SkillHub/tree/sub-agent/agent-native-pm-qa-sub-agent) | `sub-agent` | 并行核对独立证据，保留用户确认、真实调试和独立复核 |

## 使用

打开表格中的技能，按该目录的 README 安装。只复制所需的技能目录到目标项目的 `.agents/skills/`，并确认 `SKILL.md` 位于技能目录第一层。两个版本可以分别安装。

```text
$agent-native-pm-qa 为什么周三安排了下肢训练？没有器械的用户会收到器械课吗？
```

## 维护

新增技能时，在仓库根目录创建与技能名相同的文件夹，添加技能说明并更新目录。保持各技能的相对引用可独立使用。公开示例使用虚构数据，凭据、内部地址和业务记录保留在仓库外。
