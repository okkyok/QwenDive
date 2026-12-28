# QwenDive for macOS

English · [简体中文](README_zh.md)

This is the upstream PyQt5 client with its on-device speech, memory and dual-WSS protocol. Only the system layers are replaced: Quartz input, the AX control tree, ScreenCaptureKit capture, Vision text recognition and AVSpeechSynthesizer speech. The model and gateway can run on another machine.

## Install

You need an Apple Silicon Mac, macOS 14+, the Xcode command line tools and arm64 Python 3.10–3.12 (tested on 3.12). From the repository root:

```bash
cp .env.example .env   # Set QWENDIVE_SERVER and QWENDIVE_TOKEN
pip install -r requirements-macos.txt
python scripts/download_models.py
bash macos/qt/build.sh --native-only
python -m client.qwendive_app
```

When you run from source, macOS grants permissions to your terminal. For a separate app, run `bash macos/qt/build.sh` to create `build/QwenDiveQt.app`. It depends on the Python environment it was built with and is not notarized, so use it only on the Mac that built it.

Builds are ad-hoc signed by default, and macOS asks for permissions again after each one. Set `QWENDIVE_SIGN_ID` to the name of a code-signing certificate in your keychain to keep them across updates.

## First run

The client starts asleep, with the microphone and screen capture off. Closing the console only hides it. Click the cloud icon in the menu bar to reopen it, and click 休眠关麦 (sleep) to stop capturing.

1. **Point only.** Tick 仅画圈指路 (point only). To keep the microphone off, also tick 仅文字输入（关麦） (text only). Request Screen Recording from the menu bar menu. You may need to reopen the app after allowing it.
2. Open a window with nothing sensitive in it, click 唤醒 (wake), and type a request such as “圈出左上角的按钮” (circle the top-left button). Or press Option+D, circle something, and ask what it does.
3. **Voice.** Untick 仅文字输入（关麦）, allow the microphone, and say “你好千跃，圈出右边的按钮”.
4. **Control.** Request Accessibility from the same menu (macOS 27 calls it Device Control and Data Access). Tick 每步确认 (confirm each step) before you untick 仅画圈指路, then try typing into a blank document.

To stop, say or type “停一下” or “stop”, press Esc twice, or move the pointer to the top-left corner. Input that has already been sent cannot be undone. If Esc and Option+D do nothing in other apps, allow Input Monitoring.

**The default smart mode runs ordinary actions without asking.** It asks only for actions it judges sensitive. Speaker matching is a filter and does not prove identity.

## Japanese

This fork defaults to `QWENDIVE_LANG=ja`: Japanese speech recognition, answers, speech and screen text recognition. Set `zh` for the original behavior. `QWENDIVE_ASR_LANG` overrides recognition alone (`zh`, `en`, `ja`, `ko`, `yue` or `auto`). Say “アシスタント” as the wake word and “止めて” or “ちょっと待って” to stop. The interface text is translated in `client/i18n.py`.

## Privacy and the gateway certificate

While awake, the client sends the main screen, the front window and its controls, transcripts, speaker scores and a summary of recent activity to the gateway. Microphone audio stays on the Mac. The voiceprint, memory and thumbnails are stored in `~/.qwendive/`.

Like the Windows client, it does not verify the gateway certificate by default. To trust only your own gateway, copy its `certs/server.crt` to the Mac and set `QWENDIVE_CA_CERT` to that path.

Run the same version of the gateway and the client. An older gateway does not plan with macOS app names and shortcuts.

## Differences from Windows

| Feature | On macOS |
| --- | --- |
| Opening local apps | Searches the Applications folders. App names follow the system language |
| `click_text` | Uses Vision. The first use waits for macOS to prepare the model, and very small or unusual text may be missed |
| `window_op` | Maximize, minimize, close, and snap left or right. Restore is not supported |
| `browser_op`, `system_op` | Use the matching Mac shortcuts. Settings open the matching System Settings page, or report an error if there is none |
| Direct arithmetic entry | Types into the front window when it has a full number pad, such as Calculator |
| Input guard | Stops the batch if the front window changed before it began, or the front app changed while it ran. It cannot tell when you switch windows within one app midway |
| Background commands | Only `sw_vers`, `uname -m`, `df -h` and `uptime` |
| Restart as administrator | Has no macOS equivalent, so the menu omits it |

## Optional: run the model on the Mac

Without a GPU server, the Mac can run the gateway and llama.cpp itself. You also need `requirements-server.txt`, `cryptography>=42`, an arm64 llama.cpp with vision support, and matching GGUF weights. Qwen4-35B-A3B with llama.cpp b13728 has been tested, at about 5–9 seconds per step on an M1 Max with 64 GB.

```bash
export QWENDIVE_LLAMA=/path/to/llama-server
export QWENDIVE_MODEL=/path/to/model.gguf      # First shard if the weights are split
export QWENDIVE_MMPROJ=/path/to/mmproj.gguf
python -m client.qwendive_app --local
```

If an OpenAI-compatible server with a vision model already runs on this Mac, such as oMLX, use it instead of loading a second copy. Only loopback addresses are accepted, and QwenDive never stops that server.

```bash
export QWENDIVE_LOCAL_URL=http://127.0.0.1:8000/v1
export QWENDIVE_LOCAL_MODEL=model-name        # Needed if the server lists more than one
python -m client.qwendive_app --local
```

With llama.cpp, QwenDive drafts tokens with the model's MTP head. If your weights have none, set `QWENDIVE_MTP=0`.

If these are set when you build the app, the runtime is copied into it and only the paths of the weights are recorded. The gateway and inference process listen on loopback only and stop when you quit. The model stays in memory while the client sleeps.

## Tests

```bash
python -m unittest discover -s tests
python -m client.qwendive_app --self-test    # Simulated screen, speech, mouse and keyboard
python -m client.qwendive_app --model-test   # Also loads the local model
```

Both self-tests need `requirements-server.txt`, `cryptography` and the built-in voice for the recognition language: Tingting for Mandarin, Kyoko for Japanese. They do not cover a live microphone, a real desktop or system permissions.
