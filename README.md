# SkillHub

个人 Codex 技能集合。每个技能都有独立的同名目录，包含使用说明、`SKILL.md` 和所需的参考资料与脚本。

## 技能目录

| 技能 | 适用场景 | 使用指南 |
| --- | --- | --- |
| [agent-native-pm-qa](agent-native-pm-qa/README.md) | 解答速境 App 功能和 Agent 意图问题，审校产品答复，按授权回填飞书 | [答疑流程图](agent-native-pm-qa/README.md#答疑流程图) · [拆题示例](agent-native-pm-qa/references/decomposition.md) · [答复示例](agent-native-pm-qa/README.md#答复示例) · [工具配置](agent-native-pm-qa/references/setup.md) |

## 第一次使用

按技能的[快速开始](agent-native-pm-qa/README.md#快速开始)安装完整文件夹。重新打开目标项目，在 Codex 新会话中输入技能名和问题。

```text
$agent-native-pm-qa 为什么周三安排了下肢训练？没有登记器械的用户会收到器械课吗？
```

技能先用[本机业务地图](agent-native-pm-qa/references/project-map.md)和当前源码自行定位场景及终点，再把上例拆成“周三为什么排下肢训练”和“无器械时能否收到器械课”两个可独立验证的问题。简单题保留一问，比较题保留双方的关系。

多个子问可以共用一次操作的证据。技能在授权范围内按用例串行核对源码与配置，用 IDEA Debug 和 MuMu 速境 App 交叉验证，逐项复核后再合并成产品答复。回填前把结论归纳成纯文字要点，必要的图表内容写进对应条目。查看[验证方式](agent-native-pm-qa/README.md#验证方式)和[双模型复核](agent-native-pm-qa/README.md#双模型复核)。

[业务文档同步](agent-native-pm-qa/references/handbook.md)默认关闭。启用后，按主题把完整规则整理到指定的飞书云文档或本地文件。文档同步与表格回填分别授权，本机地图仅用于定位，不替代本次验证。

## 业务 Wiki

[记录饮食的测试与排查](agent-native-pm-qa/references/wiki/food.md)涵盖通用图片准备、意图核对、调试分流与保存回读。公开版只分享可复用的方法，项目原始资料和历史记录保留在本机。

## 维护

新增技能时，在仓库根目录创建与技能名相同的文件夹，添加技能说明并更新目录。保持各技能的相对引用可独立使用。公开示例使用虚构数据，凭据、内部地址和业务记录保留在仓库外。
