# Sayso

**说出来，电脑就替你做。** Sayso 是一个开源语音助手，替你的手操作 Mac 或 Windows 电脑：按住一个键，说出要做的事，它就会移动鼠标、点击、打字。

[English](README.md)

> **状态：早期 alpha（v0.1）。** 核心循环、语音识别和悬浮窗已在 macOS 上运行；Windows 用的是同一套代码并有 CI 覆盖，但实机测试还很少。会有粗糙的地方，欢迎提 issue。

```
“打开微信，给张三发消息说我晚点到”        “把这个表格按金额从高到低排序”
“向下滚动”   “撤销”   “关闭标签页”        "Open Safari and find flights to Tokyo"
```

## 工作方式

1. **按住说话键**（macOS 是右 Option，Windows 是右 Ctrl）说话，或者在悬浮窗里打字。
2. 语音在**本机**转成文字（faster-whisper），音频不会上传。
3. Sayso 把你的请求和一张截图发给你选的模型，模型返回鼠标和键盘动作。
4. Sayso 在真实桌面上执行这些动作，再发回新的截图，直到任务完成。

你随时可以收回控制：

| 目的 | 操作 |
| --- | --- |
| 接管 | 动一下鼠标，或按任意键 |
| 停止 | 连按两次 `Esc`，或点 **Stop** |
| 打断并下新指令 | 按住说话键直接说 |

遇到难以撤回的操作（发消息、删除、付款、提交表单），Sayso 会先让你点 **Approve**。

## 为什么快

Sayso 受 OpenAI Skydive 启发。Skydive 证明了只要去掉“每一步都截图”的循环，电脑操控就不再显得慢。它的实时视频流管线没有公开 API，所以 Sayso 用另一组办法提速：

| 做法 | 省掉了什么 |
| --- | --- |
| **按住说话** | 不用等静音检测判断你说完了 |
| **本地语音识别** | 音频不走网络 |
| **本地快捷指令** | “向下滚动”“复制”“打开微信”直接执行，完全不调用模型 |
| **边生成边执行** | 每个动作一生成完就执行，模型同时还在写下一个 |
| **批量动作** | 点击、输入、回车在一次响应里返回，而不是三次 |
| **自动附带截图** | 每次结果都带上最新截图，模型不用专门花一轮去要 |
| **`open_app` / `open_url` 工具** | 打开应用只需一次调用，不用在 Dock 或开始菜单里找 |
| **小尺寸截图、裁剪历史、提示词缓存** | 每轮输入 token 更少 |

调研依据见 [docs/research-skydive.md](docs/research-skydive.md)。

## 安装

需要 Python 3.10 及以上，macOS 或 Windows 10/11。

```bash
pip install "git+https://github.com/liang611zh/Sayso.git"
```

参与开发：

```bash
git clone https://github.com/liang611zh/Sayso.git
cd Sayso
uv sync --extra dev        # 或：pip install -e ".[dev]"
```

### 选择模型

Sayso 支持 Claude、GPT、DeepSeek，以及任何兼容 OpenAI 接口的服务。在配置文件（`sayso config` 会打印路径）或命令行里指定。

| provider | 准备工作 | 默认模型 |
| --- | --- | --- |
| `anthropic`（默认） | `ant auth login`，或设置 `ANTHROPIC_API_KEY`（[ant CLI](https://platform.claude.com/docs/en/cli-sdks-libraries/cli/quickstart)） | `claude-opus-5-6` |
| `openai` | 设置 `OPENAI_API_KEY` | `gpt-6.2-sol` |
| `deepseek` | 设置 `DEEPSEEK_API_KEY` | `deepseek-flash` |
| `custom` | 设置 `base_url`（需要的话再设 `SAYSO_API_KEY`） | 自己指定 |

```bash
sayso --provider deepseek
sayso --provider openai --model <模型 ID>
```

Claude 用的是原生的电脑操控工具。其他服务拿到的是同一组动作的普通函数调用，所以模型必须能看图、支持函数调用。点得准不准取决于模型本身：如果总是点偏，换一个更强的模型。

### 权限

**macOS**：启动 Sayso 的那个程序（现阶段就是你的终端）需要在“系统设置 > 隐私与安全性”里打开三项：

- **辅助功能**：移动鼠标、打字
- **屏幕与系统音频录制**：看屏幕
- **麦克风**：听你说话

**Windows**：不需要特殊权限。要操作以管理员身份运行的程序，Sayso 自己也要以管理员身份运行。

然后一次检查全部：

```bash
sayso doctor
```

## 使用

```bash
sayso                     # 启动悬浮窗和托盘图标
sayso run "打开备忘录"     # 在终端执行一条指令后退出
sayso config              # 生成配置文件并打印路径
```

第一次语音输入会下载语音模型（默认的 `small` 约 460 MB）。

## 配置

`sayso config` 会打印一个 TOML 文件的路径。最常用的几项：

```toml
provider = "anthropic"       # anthropic | openai | deepseek | custom
model = ""                   # 留空用该服务的默认模型。"claude-haiku-5-5" 是最快最便宜的 Claude
effort = "low"               # 仅 Claude：low | medium | high
talk_key = "alt_r"           # alt_r、ctrl_r、cmd_r、f8……
language = "auto"            # auto | zh | en | ……
whisper_model = "small"      # tiny | base | small | medium | large-v3
takeover = true              # 你一碰鼠标键盘就停
fast_path = true
eager_execution = true
```

每一项也可以用环境变量设置，例如 `SAYSO_MODEL=claude-haiku-5-5 sayso`。

## 安全与隐私

Sayso 操作的是你真实的电脑和真实的账号，使用前请读完这一节。

- **哪些数据会离开本机**：你的请求文字，以及主显示器的截图，会发送到你配置的模型服务商。音频不会。不想出现在截图里的内容，请先关掉或隐藏。
- **数据保留**：各家政策不同。默认模型 Claude Opus 5.6 要求 Console 组织开启 30 天数据保留。
- **提示词注入**：网页或文档里可能藏着专门误导 AI 的文字。Sayso 要求模型把屏幕上的文字只当内容、不当指令，并在重要操作前征求你的同意，但没有任何防御是完美的。请看着它操作，不要让它在不可信的页面上无人值守。
- **拒答回退（仅 Claude）**：如果模型拒绝了某个请求，API 可能会在备用模型上重试一次（`refusal_fallback = false` 可关闭）。
- **不是沙箱**：它在你桌面上做的事没有撤销键。

## 文档

- [架构](docs/architecture.md)
- [Skydive 为什么快（调研）](docs/research-skydive.md)
- [路线图](docs/roadmap.md)

## 开发

```bash
uv run pytest
uv run ruff check src tests
```

欢迎 PR，尤其是 Windows 上的实机测试和修复。

## 致谢

受 OpenAI Skydive 启发。Sayso 是独立项目，与 OpenAI、Anthropic、DeepSeek 均无关联。

## 许可

[MIT](LICENSE)
