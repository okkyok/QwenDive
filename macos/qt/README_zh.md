# 千跃 macOS 客户端

[English](README.md) · 简体中文

沿用上游 PyQt5 客户端、端侧语音、记忆和双 WSS 协议，只替换与系统相关的部分：Quartz 键鼠、AX 控件树、ScreenCaptureKit 截屏、Vision 文字识别和 AVSpeechSynthesizer 朗读。模型和网关可以在其他机器上。

## 安装

需要 Apple Silicon Mac、macOS 14+、Xcode 命令行工具和 arm64 Python 3.10–3.12（实测 3.12）。在仓库根目录执行：

```bash
cp .env.example .env   # 填写 QWENDIVE_SERVER 和 QWENDIVE_TOKEN
pip install -r requirements-macos.txt
python scripts/download_models.py
bash macos/qt/build.sh --native-only
python -m client.qwendive_app
```

从源码运行时，系统权限授予你所用的终端。想得到独立应用，执行 `bash macos/qt/build.sh`，生成 `build/QwenDiveQt.app`。它依赖构建时的 Python 环境，未公证，只适合在本机使用。

默认用临时签名，每次重新构建后都要重新授权。把 `QWENDIVE_SIGN_ID` 设为钥匙串中的代码签名证书名，授权就能在更新后保留。

## 首次试用

启动后默认待机，不开麦，也不采集屏幕。关闭控制台只会隐藏它，点菜单栏的云朵图标可以重新打开，点「休眠关麦」才会停止采集。

1. **只指路**：勾选「仅画圈指路」，不想开麦就再勾选「仅文字输入（关麦）」。在菜单栏菜单里申请屏幕录制权限，授权后可能需要重开应用。
2. 打开一个没有敏感内容的窗口，点「唤醒」，在控制台输入“圈出左上角的按钮”。也可以按 Option+D 圈选后问“这里有什么用”。
3. **语音**：取消「仅文字输入（关麦）」，允许麦克风，说“你好千跃，圈出右边的按钮”。
4. **实际控制**：在菜单里申请辅助功能权限（macOS 27 中名为 Device Control and Data Access）。先勾选「每步确认」，再取消「仅画圈指路」，用空白文稿试“输入千跃测试”。

说或输入“停一下”、双击 Esc，或把鼠标移到屏幕左上角，都能停止。已经发出的操作无法撤回。Esc 和 Option+D 在其他应用中无效时，请允许输入监控权限。

**默认的智能模式会直接执行普通动作**，只对它判断为敏感的动作要求确认。声纹只是辅助过滤，不能保证身份。

## 隐私与网关证书

唤醒后会向网关发送主屏画面、前台窗口与控件、语音转写、声纹分数和近期记忆摘要。麦克风音频留在 Mac。声纹、记忆和缩略图保存在 `~/.qwendive/`。

与 Windows 版一样，默认不校验网关证书。建议把网关的 `certs/server.crt` 复制到 Mac，将 `QWENDIVE_CA_CERT` 设为它的路径，此后只信任这张证书。

网关和客户端请用同一版本，否则网关不会按 macOS 的应用名和快捷键规划。

## 与 Windows 版的差异

| 能力 | macOS 上的做法 |
| --- | --- |
| 打开本机应用 | 查找「应用程序」文件夹，应用名随系统语言显示 |
| `click_text` | 用 Vision 识别文字。首次使用需等系统准备模型，字号很小或字形少见时可能认不出 |
| `window_op` | 支持最大化、最小化、关闭和左右分屏，不支持还原 |
| `browser_op`、`system_op` | 快捷键换成 Mac 对应键，设置直达系统设置的相应页面，没有对应页面时报错 |
| 算式直输 | 前台窗口有完整数字键盘时直接键入，如「计算器」 |
| 输入保护 | 执行前换了窗口，或执行中换了应用，就停止这一批输入。执行中在同一应用内换窗口无法识别 |
| 后台命令 | 只允许 `sw_vers`、`uname -m`、`df -h`、`uptime` |
| 管理员重启 | macOS 没有对应机制，菜单中不显示 |

## 可选：在本机运行模型

不想另备 GPU 服务器时，可以在 Mac 上运行网关和 llama.cpp。另需 `requirements-server.txt`、`cryptography>=42`、支持视觉输入的 arm64 llama.cpp，以及匹配的 GGUF 权重。目前验证过 Qwen4-35B-A3B 与 llama.cpp b13728，在 M1 Max 64 GB 上每步约 5–9 秒。

```bash
export QWENDIVE_LLAMA=/path/to/llama-server
export QWENDIVE_MODEL=/path/to/model.gguf      # 分片权重指定第一片
export QWENDIVE_MMPROJ=/path/to/mmproj.gguf
python -m client.qwendive_app --local
```

构建应用前设置这三个变量，会把运行库复制进应用，权重只记录路径。网关和推理进程只监听回环地址，退出时一并关闭。休眠后模型仍占用内存。

## 测试

```bash
python -m unittest discover -s tests
python -m client.qwendive_app --self-test    # 模拟画面、语音和键鼠
python -m client.qwendive_app --model-test   # 另外加载本机模型
```

两项自测都需要 `requirements-server.txt`、`cryptography` 和系统自带的「婷婷」普通话语音。它们不覆盖真人麦克风、真实桌面和系统权限。
