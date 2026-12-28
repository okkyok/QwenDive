"""Opt-in loopback integration test. Never read a real screen or use a device."""
from __future__ import annotations

import asyncio
from contextlib import ExitStack
from pathlib import Path
import subprocess
import time
from typing import Any, Callable
from unittest.mock import patch
import wave

import numpy as np
from PIL import Image, ImageDraw

from client import qwendive_app as qt
from client.config import ASR_LANG
from server import gateway

# System voice, spoken request, and the word that must survive speech recognition.
VOICE, REQUEST, BLUE = (("Kyoko", "青いボタンをクリックして", "青") if ASR_LANG == "ja"
                        else ("Tingting", "请点击蓝色按钮", "蓝色"))


def synthetic_audio() -> np.ndarray:
    path = Path.home() / "test.wav"
    subprocess.run(["/usr/bin/say", "-v", VOICE, "--data-format=LEI16@16000",
                    "-o", str(path), REQUEST], check=True, timeout=20)
    with wave.open(str(path), "rb") as wav:
        if wav.getparams()[:3] != (1, 2, 16000) or not wav.getnframes():
            raise RuntimeError(f"请检查本机是否已有可用的语音：{VOICE}")
        return np.frombuffer(wav.readframes(wav.getnframes()), dtype="<i2")


def verify(app: Any, head: Any, model: bool) -> None:
    worker = head.worker
    assert not worker.is_active and not worker.mic_stream_open
    assert worker.edge_asr.ready and worker.local_vad.ready and worker.edge_asr.voiceprint.model_ready
    assert min(qt.mac.native("size")) > 0
    print("只读权限预检", qt.mac.native("permissions"))
    image = Image.new("RGB", (1920, 1080), "white")
    draw = ImageDraw.Draw(image)
    draw.rounded_rectangle((240, 390, 720, 690), 36, fill="#22bb66")
    draw.rounded_rectangle((1200, 390, 1680, 690), 36, fill="#0077ff")
    clicks: list[tuple[int, int]] = []
    mouse = [960, 800]
    callbacks = []
    goals = []
    speech = synthetic_audio()
    samples = speech.astype(np.float32) / 32768
    frames = sum(worker.local_vad.is_speech_frame(samples[i:i+512]) for i in range(0, len(samples)-511, 512))
    embedding, _ = worker.edge_asr.voiceprint.compute_embedding(samples)
    assert frames > 0 and embedding is not None
    print(f"Silero speech frames={frames}, CAM++ dimensions={embedding.size}")

    def native(cmd: str, **args: Any) -> Any:
        if cmd == "context":
            return dict(screen_w=1920, screen_h=1080, foreground_title="模拟窗口", foreground_id="42", uia=[])
        if cmd == "dismiss":
            return True
        if cmd == "apps":
            return []
        if cmd == "window":
            return 42
        if cmd == "front":
            return [1, 42]
        if cmd == "owner":
            return 1
        if cmd == "keys":
            return [False]*4
        if cmd == "size":
            return image.size
        if cmd == "cursor":
            return tuple(mouse)
        if cmd == "move":
            mouse[:] = [args["x"], args["y"]]
        elif cmd == "button" and args["button"] == "left":
            if args["down"]:
                clicks.append(tuple(mouse))
        else:
            raise AssertionError(f"模拟桌面拒绝操作 {cmd}")

    def wait(test: Callable, label: str, timeout: float = 8) -> None:
        deadline = time.monotonic() + timeout
        while not test():
            app.processEvents()
            if time.monotonic() > deadline:
                raise RuntimeError(f"等待 {label} 超时\n{head.console.log_box.toPlainText()[-1200:]}")
            time.sleep(.01)
        app.processEvents()

    def submit(text: str) -> None:
        head.console.command_box.setText(text)
        head.console.command_box.returnPressed.emit()

    def speak() -> None:
        audio = np.pad(speech, (1024, 16000))
        for i in range(0, len(audio)-511, 512):
            callbacks[-1](audio[i:i+512, None], 512, None, None)
            app.processEvents()
            time.sleep(.032)

    async def plan(**kw: Any) -> tuple[dict, float, str]:
        text = kw["user_text"]
        goals.append(text)
        if text == "等待旧计划":
            await asyncio.sleep(5)
        x = 750 if BLUE in text else 250
        actions = [dict(act="annotate" if "标出" in text else "click", x=x, y=500, label=text)]
        if text == "延时点击":
            actions.insert(0, dict(act="wait", ms=1200))
        return dict(done=True, addressed=True, actions=actions), 0, "fast"

    def guard_batch(actions: list[dict], *args: Any, **kwargs: Any) -> dict:
        if not all(a.get("act") in {"wait", "click"} for a in actions):
            raise AssertionError("模拟测试只允许等待和点击")
        return execute(actions, *args, **kwargs)

    execute = qt.execute_action_batch
    with ExitStack() as mocks:
        mocks.enter_context(patch.object(qt.mac, "native", native))
        mocks.enter_context(patch.object(qt.mac, "grab", lambda **_: image.copy()))
        mocks.enter_context(patch.object(qt, "execute_action_batch", guard_batch))
        mocks.enter_context(patch.object(qt, "try_execute_local_shortcut", side_effect=AssertionError))
        stream = mocks.enter_context(patch.object(qt.sd, "InputStream"))
        stream.side_effect = lambda **kw: callbacks.append(kw["callback"]) or ExitStack()
        worker.listen_mode = "always"
        head.console.strict.click()
        worker.start()
        try:
            head.set_session_active(True)
            wait(lambda: worker.session_id in gateway._native_sessions and callbacks, "连接网关")
            session = gateway._native_sessions[worker.session_id]
            wait(lambda: session.h264_frames_rx >= 2 and session.safety_mode == "strict", "H.264 + WSS")
            assert session.canvas_im.size == image.size
            assert session.canvas_im.getpixel((1440, 540))[2] > 230
            real_plan = session.plan_batch
            session.plan_batch = plan
            asked = lambda: session.pending_approval_ev is not None and not head.approval_bar.isHidden()
            idle = lambda: not session.lanes.active_count and not qt._input_lock.locked()
            speak()
            wait(asked, "语音确认")
            assert BLUE in goals[-1] and not clicks, goals
            submit("不对，换成绿色按钮")
            wait(lambda: idle() and head.approval_bar.isHidden(), "改口取消旧动作")
            submit("确认")  # Nothing is pending any more, so this must not release the old click.
            wait(lambda: goals[-1] == "确认" and asked(), "过期确认检查")
            assert not clicks
            head._decide(False)
            wait(idle, "拒绝")
            submit("点击绿色按钮")
            wait(asked, "新动作确认")
            head._decide(True)
            wait(lambda: clicks and idle(), "执行新动作")
            assert clicks == [(480, 540)], clicks
            submit("等待旧计划")
            wait(lambda: goals[-1] == "等待旧计划", "推理开始")
            submit("点击绿色按钮")
            wait(lambda: session.turn_queue, "任务排队")
            submit("停一下")
            wait(lambda: not session.turn_queue and idle(), "清除待执行任务")
            submit("延时点击")
            wait(asked, "等待授权")
            head._decide(True)
            wait(lambda: session.pending_exec and qt._input_lock.locked(), "执行中")
            worker.trigger_stop()
            wait(lambda: not session.pending_exec and idle(), "执行中停止")
            assert len(clicks) == 1
            print(f"PASS 双 WSS、模拟语音 {goals[0]!r}、改口、过期确认、排队撤回、执行中急停")
            if model:
                session.plan_batch = real_plan
                submit("点击绿色按钮")
                wait(lambda: session.model.startup is not None, "开始加载 Qwen4")
                submit("停一下")
                wait(idle, "中断模型任务")
                speak()
                wait(lambda: session.lanes.active_count, "语音到达网关")
                wait(lambda: asked() or idle(), "Qwen4 确认", 150)
                if not asked():
                    raise RuntimeError("模型没有返回可执行动作：" + head.console.log_box.toPlainText()[-300:])
                head._decide(True)
                wait(idle, "本机推理完成", 60)
                assert len(clicks) == 2 and 1200 < clicks[-1][0] < 1680 and 390 < clicks[-1][1] < 690, clicks
                print(f"PASS 中止冷启动时的旧任务，合成语音经本机 Qwen4 视觉定位，模拟点击 {clicks[-1]}")
            session.plan_batch = plan
            head.console.text_only.click()
            wait(lambda: not worker.mic_stream_open, "关闭模拟麦克风")
            head.console.guide.click()
            wait(lambda: session.annotate_only, "画圈模式")
            before = list(clicks)
            head.overlay._user_strokes.append([(.125, .5), (.375, .5)])
            submit("标出绿色按钮")
            wait(lambda: goals[-1] == "标出绿色按钮" and idle(), "圈选标注")
            assert clicks == before and not head.overlay.has_user_strokes() and head.approval_bar.isHidden()
            circles = [(i["x"], i["y"]) for i in head.overlay._items if i["kind"] == "circle"]
            assert circles == [(.25, .5)], circles
            print("PASS 关麦、圈选和禁止点击")
            assert session.h264_dec.decode_errors == 0 and worker.memory.count() > 0
            print(f"H.264 decoded={session.h264_frames_rx}, errors=0, 临时记忆={worker.memory.count()}")
            head.set_session_active(False)
            wait(lambda: not worker.mic_stream_open and worker._video_ws is None
                 and worker.session_id not in gateway._native_sessions, "休眠")
            head.set_session_active(True)
            wait(lambda: worker.session_id in gateway._native_sessions, "重新唤醒")
            fresh = gateway._native_sessions[worker.session_id]
            wait(lambda: fresh.h264_frames_rx >= 2, "重新连接视频")
            assert fresh is not session and fresh.h264_dec.decode_errors == 0 and head.approval_bar.isHidden()
            print("PASS 休眠和重新唤醒")
        finally:
            worker.shutdown()
            wait(lambda: not worker.mic_stream_open and worker._video_ws is None
                 and worker._main_ws is None, "关闭客户端")
            head.tray.hide()
