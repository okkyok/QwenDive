<h1 align="center"><img src="assets/hero.svg" width="100%" alt="QwenDive · 千跃"></h1>

<p align="center">
  <a href="https://huggingface.co/Qwen/Qwen4-35B-A3B-FP8"><img src="assets/model-weights.svg" height="24" alt="Hugging Face · Qwen4-35B-A3B-FP8"></a>
  <a href="https://www.bilibili.com/video/BV19vSJz9ERh"><img src="assets/bilibili.svg" height="24" alt="哔哩哔哩测试视频"></a>
  <a href="README.md"><img src="assets/lang-en.svg" height="24" alt="English"></a>
  <img src="assets/lang-zh-active.svg" height="24" alt="简体中文">
</p>

**千跃是可以随时打断的 Windows 桌面助手。** 按 `Alt+D` 圈出一个按钮，问“这个选项有什么用？”千跃会在旁边显示讲解。执行任务时，你也可以说“停一下，换左边那个”，或追加下一步。

| 优势 | 工作方式 |
| --- | --- |
| 边做边听 | 本地持续识别中英文，支持句中预判、自动按需扩容至最多 8 路并发推理通道（`QWENDIVE_MAX_LANES`）与跨通道共享上下文（`SharedDuplexContext`），一个通道在操控或流式输出时，另几路可同步响应新提问。 |
| Windows 专家级语义接口 | 为未改权重的开源 VLM 提供高层 OS 原语（基于 Windows 内置 WinRT OCR 的 `click_text`、`window_op`、`browser_op`、`system_op` / `ms-settings:*`）、本机应用目录优先检索、按前台场景动态挂载的 Windows 技能卡、`Alt+Tab` 级前台切窗及 UIPI 检测 + 一键 UAC 提权。 |
| 常用操作走本地 | 打开本机软件/常用网站、计算器算式直输、系统设置直达、调音量、滚屏等直接调用 Windows，省去模型往返。 |
| 结合画面、UIA 与 OCR 定位 | Qwen4 同时参考 1080p 画面、Windows UI 自动化控件树与原生 WinRT OCR 词级定心。视频和控制各用一条 WSS 连接，共用 TCP 8151。 |
| 连续键鼠与拖拽 | 支持受限时长键盘/鼠标长按、平滑拖拽和相对位移，具备失焦、超时与急停自动逆序释键保护。 |

**反馈与纠错**　右键悬浮球或托盘，选择「本机反馈记录」。可以标记刚才的问题，查看同类失败和口头纠正，复制不含原始输入的反馈草稿，或关闭记录。详见[使用方法与回归测试](docs/DESKTOP_FEEDBACK_zh.md)。

**数据边界**　默认托盘休眠。唤醒后，麦克风音频留在本机，屏幕画面会传到你的网关。需要模型处理的请求还会发送转写文本、窗口和控件信息、声纹分数及近期操作摘要。

[查看讲解卡片](assets/callout_preview.png) · [架构与实测数据](docs/ARCHITECTURE.md) · [多路并发全双工架构](docs/FULL_DUPLEX.md) · [连续键鼠与拖拽协议](docs/INPUT.md) · [MIT 许可](LICENSE)

## [v0.2.0](https://github.com/SSS-Sunshine/QwenDive/releases/tag/v0.2.0) 最新更新

- **自动扩容 8 路全双工 + 共享上下文**：按需在 2–8 路并发推理间自动扩缩，配合 `SharedDuplexContext`、句中预判与优化后的纠偏/口述/并行提问分流，边执行任务边插话提问不断连。
- **Windows 专家级语义 OS 接口（零微调赋能开源 VLM）**：新增原生 WinRT OCR 文字精确定心 `click_text`（专治无 UIA 游戏平台/Canvas/Electron 点歪）、`window_op`、`browser_op`、`system_op`（`ms-settings:*` 直达、64 位原生剪贴板）以及不破坏 Prefix Cache 的按前台应用动态技能卡。
- **Windows 操控可靠性全面加固**：`Alt+Tab` 级前台切窗（过滤 WebView2 与 DWM 隐匿窗）、UIPI 管理员窗口主动检测与一键 UAC 提权、本机应用目录优先检索，以及本机反馈记录与回归测试集（Windows / Linux 双端 137 项单测全通过）。

## 实测表现

项目测试中，Windows 笔记本 CPU 语音识别耗时 **80–240 ms**。双 48 GB RTX 4090 运行 Qwen4 时，预热后的 1080p 单步规划耗时 **550–1,100 ms**。两项均为分阶段耗时，端到端延迟还受网络和任务影响。

## 快速开始

两台机器分别克隆仓库，进入项目根目录，使用 Python 3.10–3.12。

```bash
git clone https://github.com/SSS-Sunshine/QwenDive.git
cd QwenDive
```

### Linux 服务端

单独安装支持 Qwen4 的 vLLM。启动脚本默认从 [Hugging Face](https://huggingface.co/Qwen/Qwen4-35B-A3B-FP8) 加载权重，也可通过 `MODEL_PATH` 指定本地目录。

```bash
cp .env.example .env
# 在 .env 中为 QWENDIVE_TOKEN 设置强随机密钥
pip install -r requirements-server.txt
./server/scripts/serve_qwen4_vlm.sh 0,1 8145 2 32768
# 在另一个终端的项目根目录启动网关
./server/scripts/start_gateway.sh 8151 0.0.0.0
```

### Windows 10 / 11 · PowerShell

```powershell
Copy-Item .env.example .env
# 编辑 .env，替换 YOUR_SERVER_HOST 并填入相同的 QWENDIVE_TOKEN
pip install -r requirements-client.txt
winget install Gyan.FFmpeg
python scripts/download_models.py
.\client\start_qwendive.bat
```

单击托盘图标唤醒或休眠，右键调整监听与审批设置。`Esc` 清除标注或急停，鼠标移至屏幕左上角也可急停。

### macOS 14+ · Apple Silicon（实验性）

```bash
cp .env.example .env
# 编辑 .env，替换 YOUR_SERVER_HOST 并填入相同的 QWENDIVE_TOKEN
pip install -r requirements-macos.txt
python scripts/download_models.py
bash macos/qt/build.sh --native-only
python -m client.qwendive_app
```

界面和语音流程与 Windows 版相同。首次使用先勾选「仅画圈指路」，再唤醒。权限、差异和打包方法见 [macOS 说明](macos/qt/README_zh.md)。

## 致谢

Qwen · vLLM · XGrammar · sherpa-onnx · SenseVoice · Silero VAD · 3D-Speaker · OpenAI Skydive · MiniSkydive · OpenSkydive · FlashCUA · Agent S2 · StructAgent

## Star History

<a href="https://star-history.com/#SSS-Sunshine/QwenDive&Date">
 <picture>
   <source media="(prefers-color-scheme: dark)" srcset="https://api.star-history.com/svg?repos=SSS-Sunshine/QwenDive&type=Date&theme=dark" />
   <source media="(prefers-color-scheme: light)" srcset="https://api.star-history.com/svg?repos=SSS-Sunshine/QwenDive&type=Date" />
   <img alt="Star History Chart" src="https://api.star-history.com/svg?repos=SSS-Sunshine/QwenDive&type=Date" />
 </picture>
</a>
