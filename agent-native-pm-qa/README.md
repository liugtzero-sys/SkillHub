# agent-native-pm-qa

帮助产品经理查清一项功能为什么这样表现、某句话触发了哪个 Agent，以及用户条件变化后结果是否不同。默认输出几个可直接转发的编号短问答，见[虚构排课案例](references/example.md)。

## 安装与使用

在目标项目根目录运行下面的命令。它会将 SkillHub 的 `main` 分支克隆到临时目录，只把 `agent-native-pm-qa` 复制到项目中。若已安装同名技能，请先保留本地修改，再按下方维护说明更新。

```bash
(
  set -e
  src="$(mktemp -d)"
  git clone --depth 1 --branch main --single-branch https://github.com/liugtzero-sys/SkillHub.git "$src/SkillHub"
  mkdir -p .agents/skills
  dest=".agents/skills/agent-native-pm-qa"
  if [ -e "$dest" ] || [ -L "$dest" ]; then
    echo "已有同名技能，请先检查 $dest"
    exit 1
  fi
  cp -R "$src/SkillHub/agent-native-pm-qa" "$dest"
)
```

按[安装与自检指南](references/setup.md)准备当前问题所需的工具。重新打开项目，在会话中输入技能名和问题。

```text
$agent-native-pm-qa 为什么周三安排了下肢训练？没有器械的用户会收到器械课吗？
```

## 两次确认

1. 先举一个项目中的例子，请你确认场景。比如“你问的是 Agent 创建训练计划后如何排课，还是用户主动修改计划时如何调整课程？”你可以直接说明操作。
2. 确认场景后，模型会说明建议和原因，再请你选择“用 IDEA Debug 实跑”或“只查代码、配置和已有记录”。两次都会等你答复，模型不会代选。若调试受阻，由你决定补齐条件还是改用只读。

## 工作方式

1. Astra 6.3 高思考模式先[熟悉项目](references/project-map.md)，追踪代码、配置和实际行为。你选择实跑并获授权时，通过 IDEA Debug、DBX 和 Elasticsearch [核对同一次请求](references/evidence.md)。
2. DeepSeek V4 Pro 先依据中性证据独立作答，再逐条核验原有结论。模型标识与协议取决于所用网关。缺少模型或证据时会标明待复核，重大分歧需人工纠错。
3. 按 [SKILL.md](SKILL.md) 的规则整理成简短问答，区分已验证样本、实现机制与尚未覆盖的情况。

## 配置与隐私

公开版使用虚构数据和[无密钥模板](references/config.example.toml)。请在仓库外保存个人配置、测试账号和证据。使用网关前确认下游接收范围。仅在获准的测试环境[准备测试数据](references/stp.md)。安装技能不会自动开通任何服务权限。

## 维护

在技能根目录使用 Python 3.11 或更高版本运行离线测试。测试采用模拟结果，不会连接模型、数据库或日志平台。

```bash
python3 -B -m unittest discover -s tests -v
```

维护时，在 SkillHub 仓库的对应分支执行 `git pull --ff-only`。安装到其他项目的副本需要单独同步。更新前先对比本地改动，避免覆盖内部配置或把仓库嵌套到技能目录。提交前检查暂存内容，排除本地配置、业务代码和真实样本。
