# SkillHub

个人 Codex 技能集合。每个技能都有独立的同名目录，包含使用说明、`SKILL.md` 和所需的参考资料与脚本。

## 技能目录

| 技能 | 适用场景 | 使用指南 |
| --- | --- | --- |
| [agent-native-pm-qa](agent-native-pm-qa/README.md) | 解答速境 App 功能和 Agent 意图问题，审校产品答复，按授权回填飞书 | [答疑流程图](agent-native-pm-qa/README.md#答疑流程图) · [答复示例](agent-native-pm-qa/README.md#答复示例) · [工具配置](agent-native-pm-qa/references/setup.md) |

## 第一次使用

按技能的[快速开始](agent-native-pm-qa/README.md#快速开始)安装完整文件夹。重新打开目标项目，在 Codex 新会话中输入技能名和问题。

```text
$agent-native-pm-qa 为什么周三安排了下肢训练？没有登记器械的用户会收到器械课吗？
```

确认业务场景后，技能按用例串行核对源码、IDEA Debug 和 MuMu 速境 App 实际结果。回填前把结论归纳成纯文字要点，必要的图表内容写进对应条目。查看[验证方式](agent-native-pm-qa/README.md#验证方式)和[双模型复核](agent-native-pm-qa/README.md#双模型复核)。

## 维护

新增技能时，在仓库根目录创建与技能名相同的文件夹，添加技能说明并更新目录。保持各技能的相对引用可独立使用。公开示例使用虚构数据，凭据、内部地址和业务记录保留在仓库外。
