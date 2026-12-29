# Skydive 为什么快

调研日期：2026-12-29。OpenAI 没有发表论文，下面把**官方说法**、**第三方逆向（未证实）**和**我们的推断**分开写。

## 一句话结论

Skydive 快，不是因为模型一步想得更快，而是因为它**取消了“截图 → 推理 → 动作 → 再截图”的回合制循环**：屏幕以视频流持续进入模型，语音以音频 token 直接进入模型，动作边生成边执行。等待被从每一步里拿掉了。

## 官方说了什么

来源：[Meet Skydive](https://openai.com/index/meet-skydive/)、发布直播、GPT-6.1 Terra 系统卡。

| 点 | 官方表述 |
| --- | --- |
| 感知 | 发送“整个桌面的实时视频流”，模型持续看到屏幕，**包括动作执行期间**。旧方案是每步请求一张截图 |
| 语音 | “你的声音作为音频 token 流直接进入模型”，没有单独的语音识别环节 |
| 推理栈 | “优化了推理栈，尽可能快地把实时音频和图像流送进模型” |
| 客户端 | “重写了连接模型和电脑的软件，强调速度和实时控制” |
| 时间感 | 视频流让模型“理解时间的流逝”，能区分页面慢和页面卡死 |
| 提前开工 | 经常在你还没说完整个请求时就开始做第一步 |
| 安全 | 安全检查同步运行：快速的第一层探针，可疑的再升级到第二层推理系统。直播里提到探针读取的是模型内部激活 |
| 用户优先 | 用户输入永远优先于代理输入：动鼠标即接管，双击 Esc 或点停止按钮即退出 |
| 重要操作 | 发消息、永久删除文件等操作前会暂停几秒请你确认 |

## 数字

| 指标 | 数值 | 说明 |
| --- | --- | --- |
| 反应速度 | Default 档快 17 倍，Fastest 档快 26 倍 | 测的是“看到新画面到点击”的时间，对比对象是同一模型在旧版 ChatGPT 电脑操控里的表现 |
| OSWorld 2.1 单任务 | 约 11 分钟 → 约 2 分钟 | 准确率相近 |
| 点击频率 | Fastest 档每分钟 300 多次 | 直播口述，折合约 200 毫秒一次 |

**值得注意的落差**：单步反应快了 17–26 倍，整任务只快了约 5 倍。官方自己的解释是 Skydive“仍然要像你一样等应用和网页响应”。也就是说模型延迟被压下去之后，瓶颈变成了应用本身。

官方**没有**公布：毫秒级延迟、帧率、每帧 token 数、是否使用无障碍树。

## 第三方逆向（未证实）

来源：[OpenSkydive 的逆向文档](https://github.com/ramitbuilds/OpenSkydive/blob/main/docs/REVERSE_ENGINEERING.md)，对 ChatGPT macOS 客户端做的静态分析。作者自己声明服务端部分无法观察，以下均应视为未经证实：

- Skydive 是嵌在 ChatGPT.app 里的独立原生 Swift 应用，不是网页功能
- 传输走 WebRTC，并且**预先建立连接**，省掉 0.5–1.5 秒的冷启动握手
- 截屏用 ScreenCaptureKit，直接用硬件编码器出 H.264，避免二次编码
- 动作是**逐行的流式指令**（`move X,Y`、`scroll` 等），每收到一行就执行，不等整个响应结束
- 输入层区分“物理输入”和“代理输入”，物理输入到来时立即取消代理动作

外部用户的实测（同样未经官方确认）：约 30 fps 的 H.264，模型每秒实际得到 3–5 次画面更新，画面变化到动作的间隔在 500 毫秒以内。

## 拆解：延迟到底省在哪

传统的电脑操控每一步都要付这些代价：

```
截图 → 编码上传 → 模型读图 → 思考 → 输出完整的工具调用 → 客户端执行 → 等界面稳定 → 再截图
```

Skydive 的做法对应到每一项：

| 传统开销 | Skydive 的处理 |
| --- | --- |
| 语音先转文字，还要等静音判断说完 | 音频直接进模型，边听边做 |
| 每步一次请求往返 | 一条长连接，双向流 |
| 每步重新上传整张截图 | 视频编码只传变化的部分 |
| 等整个响应生成完再执行 | 动作边生成边执行 |
| 动作执行期间模型是瞎的 | 执行期间也在看 |
| 安全检查是额外一次模型调用 | 读激活的探针，几乎不加延迟 |

## 对 Sayso 的启示

公开 API 里没有视频流输入，也没有语音直入的电脑操控模型，所以不能照搬。但每一项开销都有可以用公开能力逼近的办法：

| Skydive | Sayso v0.1 的对应做法 |
| --- | --- |
| 音频直入模型 | 按住说话 + 本地 faster-whisper，省掉静音等待和音频上传 |
| 动作边生成边执行 | 流式接收响应，每个动作的内容块一结束就执行（`eager_execution`） |
| 执行期间持续观察 | 每组动作的结果自动附带最新截图，省掉“要截图”的那一轮 |
| 视频编码只传变化 | 缩小的 JPEG 截图 + 提示词缓存，历史部分不重复计费 |
| 简单动作极快 | 本地快捷指令完全不经过模型 |
| 长连接预热 | 复用同一个 HTTP 连接 |
| 用户输入优先 | 监听真实的鼠标键盘输入，一动就停 |
| 重要操作前确认 | `request_confirmation` 工具 |

仍然存在的差距，也是路线图的方向：

1. **每一轮仍是一次请求往返**。模型在两次截图之间看不到屏幕。
2. **截图是整张图**，不是增量。
3. **语音没有流式进入模型**，所以做不到“话没说完就开工”。

## 来源

- [Meet Skydive（OpenAI）](https://openai.com/index/meet-skydive/)
- [OpenAI hasn't published a paper on Skydive, so I pieced together how it works（DEV）](https://dev.to/its-tahir/openai-hasnt-published-a-paper-on-skydive-so-i-pieced-together-how-it-works-from-the-livestream-19j2)
- [OpenSkydive 逆向文档](https://github.com/ramitbuilds/OpenSkydive/blob/main/docs/REVERSE_ENGINEERING.md)
- [OpenAI's Skydive makes for 10x-26x faster Realtime Computer Use（Latent Space）](https://latent.space/p/ainews-template-substack-style-6ccd999f58f86e89/)
- [Claude 电脑操控工具文档](https://platform.claude.com/docs/en/agents-and-tools/tool-use/computer-use-tool)
