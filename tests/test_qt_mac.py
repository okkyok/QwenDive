"""No application, microphone, accessibility access, model server or network needed."""
import asyncio
import json
import os
import sys
import threading
import unittest
from unittest.mock import AsyncMock, Mock, patch


@unittest.skipUnless(sys.platform == "darwin", "macOS Qt client")
class QtClientTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        try:
            from client import qwendive_app
        except ImportError as exc:
            raise unittest.SkipTest(f"Missing Mac client dependencies: {exc}")
        cls.app = qwendive_app

    def setUp(self):
        self.stop = threading.Event()
        self.events = []
        self.window = 77
        self.app_in_front = self.app_under_pointer = 1

        def native(cmd, **args):
            if cmd == "size":
                return 1920, 1080
            if cmd == "context":
                return {}
            if cmd == "window":
                return self.window
            if cmd == "front":
                return self.app_in_front, self.window
            if cmd == "cursor":
                return 200, 300
            if cmd == "owner":
                return self.app_under_pointer
            self.events.append((cmd, args))

        mock = patch.object(self.app.mac, "native", side_effect=native)
        self.native = mock.start()
        self.app.mac._press["at"] = 0.0
        self.addCleanup(mock.stop)

    def batch(self, *actions, **kw):
        return self.app.execute_action_batch(list(actions), self.stop, **kw)

    def test_drag_releases_button_on_focus_change(self):
        original = self.native.side_effect

        def switch(cmd, **kw):
            if cmd == "button" and kw["down"]:
                self.window = 13
            return original(cmd, **kw)

        self.native.side_effect = switch
        result = self.batch(dict(act="drag", x=200, y=500, x2=800, y2=500, duration_ms=300))
        self.assertFalse(result["ok"])
        self.assertEqual([e["down"] for cmd, e in self.events if cmd == "button"], [True, False])

    def test_checkboxes_follow_the_visible_state(self):
        worker = self.worker()
        worker.overlay = overlay = self.app.QwenDiveOverlay()
        worker.memory.count.return_value = 0
        head = self.app.QwenDiveHeadUnit(worker, overlay)
        self.addCleanup(head.tray.hide)
        console = head.console
        states = ((console.guide, lambda: worker.annotate_only),
                  (console.strict, lambda: worker.safety_mode == "strict"),
                  (console.text_only, lambda: worker.mic_muted))
        for box, state in states:
            # VoiceOver uses toggle(), a mouse uses click().
            for change in (box.toggle, box.click, box.click, box.toggle):
                change()
                self.assertEqual(box.isChecked(), state(), box.text())
        epoch = worker._speech_epoch
        head._toggle_annotate()  # From the tray menu.
        self.assertTrue(worker.annotate_only and console.guide.isChecked())
        self.assertGreater(worker._speech_epoch, epoch)  # Whatever was waiting for approval is cancelled.

    def test_key_codes_match_the_keyboard(self):
        mac = self.app.mac
        # US layout, from Carbon's HIToolbox/Events.h.
        rows = dict(q=12, w=13, e=14, r=15, t=17, y=16, u=32, i=34, o=31, p=35, a=0, s=1, d=2, f=3, g=5, h=4, j=38,
                    k=40, l=37, z=6, x=7, c=8, v=9, b=11, n=45, m=46, enter=36, space=49, esc=53, cmd=55, f1=122, f12=111)
        rows.update({"1": 18, "2": 19, "3": 20, "4": 21, "5": 23, "6": 22, "7": 26, "8": 28, "9": 25, "0": 29,
                     "[": 33, "]": 30, "-": 27, "=": 24, ",": 43, ".": 47, "/": 44})
        self.assertEqual({k: mac.KEYCODES[mac.VK_MAP[k]] for k in rows}, rows)
        self.assertLessEqual(set(mac.VK_MAP.values()), mac.KEYCODES.keys())

    def test_modifier_is_released_after_a_failure(self):
        mac = self.app.mac
        self.native.side_effect = [None, None, RuntimeError("release failed"), None, None]
        with self.assertRaises(RuntimeError):
            mac.press_hotkey(["cmd", "t"])
        mac._send_vk(mac.VK_MAP["y"])
        self.assertEqual(self.native.call_args.kwargs["flags"], 0)

    def test_windows_shortcuts_become_mac_shortcuts(self):
        result = self.batch(dict(act="hotkey", keys=["ctrl", "a"]), dict(act="type", text="千跃", click_first=False))
        self.assertTrue(result["ok"], result)
        keys = [arg for cmd, arg in self.events if cmd == "key"]
        self.assertEqual([k["key"] for k in keys[:4]], [55, 0, 0, 55])
        self.assertEqual([k["flags"] for k in keys[:4]], [1 << 20]*3 + [0])
        self.assertEqual([k["text"] for k in keys[4:] if k["down"]], ["千", "跃"])
        self.events.clear()
        result = self.batch(dict(act="window_op", op="maximize"), dict(act="window_op", op="snap_left"),
                            dict(act="browser_op", op="next_tab"), dict(act="system_op", op="volume_mute"))
        self.assertTrue(result["ok"], result)
        self.assertEqual([args["op"] for cmd, args in self.events if cmd == "window_op"], ["maximize", "snap_left"])
        self.assertEqual([a["key"] for cmd, a in self.events if cmd == "key" and a["down"]], [59, 48])  # Control+Tab
        self.assertIn(("media", dict(key=7)), self.events)
        self.assertFalse(self.batch(dict(act="hotkey", keys=["nope", "a"]))["ok"])

    def test_double_click_is_counted(self):
        self.assertTrue(self.batch(dict(act="double_click", x=300, y=300), dict(act="click", x=300, y=300))["ok"])
        counts = [args["count"] for cmd, args in self.events if cmd == "button" and args["down"]]
        self.assertEqual(counts[:2], [1, 2])
        self.events.clear()
        self.app.mac._press["at"] = 0.0
        self.batch(dict(act="click", x=300, y=300))
        self.assertEqual([a["count"] for cmd, a in self.events if cmd == "button"], [1, 1])

    def test_stop_during_typing_cannot_send_enter(self):
        original = self.native.side_effect

        def stop(cmd, **kw):
            if cmd == "key" and kw["text"]:
                self.stop.set()
            return original(cmd, **kw)

        self.native.side_effect = stop
        result = self.batch(dict(act="type", text="好", press_enter=True, click_first=False))
        self.assertFalse(result["ok"])
        self.assertEqual([(e["text"], e["down"]) for _, e in self.events], [("好", True), ("好", False)])

    def test_click_text_reads_overlapping_quarters(self):
        import base64
        import io
        from PIL import Image
        buf = io.BytesIO()
        Image.new("RGB", (3840, 2160)).save(buf, format="JPEG")

        def line(text, x, y):
            return dict(words=[dict(t=t, x=x + 40*i, y=y, w=40, h=40) for i, t in enumerate(text)])

        # Pixels inside each quarter. The next quarter starts 1728 pixels right or 972 down.
        # 保存文件 is cut by the first quarter's edge, 取消 is read twice, a second 取消 is lower on the right.
        quarters = [[line("保存", 2032, 400), line("取消", 1800, 100)], [line("保存文件", 304, 400), line("取消", 72, 100)],
                    [], [line("取消", 1000, 500)]]
        original, read = self.native.side_effect, []

        def native(cmd, **kw):
            if cmd == "ocr":
                read.append(kw)
                return quarters[(len(read) - 1) % 4]
            return base64.b64encode(buf.getvalue()).decode() if cmd == "frame" else original(cmd, **kw)

        self.native.side_effect = native
        for text, occurrence, spot in (("保存文件", 1, (1056, 210)), ("保存", 1, (1036, 210)),
                                       ("取消", 1, (920, 60)), ("取消", 2, (1384, 746))):
            self.events.clear()
            result = self.batch(dict(act="click_text", text=text, occurrence=occurrence))
            self.assertTrue(result["ok"], result)
            self.assertEqual([(a["x"], a["y"]) for cmd, a in self.events if cmd == "move"][-1], spot, text)
        for text, occurrence in (("不存在", 1), ("取消", 3)):
            self.assertFalse(self.batch(dict(act="click_text", text=text, occurrence=occurrence))["ok"])

    def test_known_apps_and_settings_open_without_a_shell(self):
        from client.edge_audio import normalize_tech_homophones
        edge = ["/usr/bin/open", "-a", "Microsoft Edge"]
        for heard in ("打开A姐浏览器", "打开一些浏览器", "打开AG浏览器", "打开Edge浏览器"):
            with patch.object(self.app.mac.subprocess, "run") as run:
                self.assertTrue(self.app.try_execute_local_shortcut(normalize_tech_homophones(heard)).matched, heard)
                self.assertEqual(run.call_args.args[0], edge)
        with patch.object(self.app.mac.subprocess, "run") as run:
            self.assertTrue(self.batch(dict(act="system_op", op="settings", value="蓝牙"))["ok"])
            self.assertEqual(run.call_args.args[0],
                             ["/usr/bin/open", "x-apple.systempreferences:com.apple.BluetoothSettings"])
            self.batch(dict(act="system_op", op="settings", value="显示设置"))
            self.assertIn("Displays", run.call_args.args[0][1])
            run.reset_mock()
            self.assertFalse(self.batch(dict(act="system_op", op="settings", value="默认应用"))["ok"])
            run.assert_not_called()
        missing = self.app.mac.subprocess.CalledProcessError(1, "open")
        with patch.object(self.app.mac.subprocess, "run", side_effect=missing):
            self.assertEqual(self.app.launch_local_app("微信").status, "failed")

    def test_app_without_a_window_is_reopened(self):
        self.window = 0
        original = self.native.side_effect
        self.native.side_effect = lambda cmd, **kw: True if cmd == "focus" else original(cmd, **kw)
        self.assertFalse(self.app.focus_open_window("访达")[0])
        self.window = 5
        self.assertEqual(self.app.focus_open_window("访达"), (True, "Finder"))

    def worker(self):
        from types import SimpleNamespace
        from PyQt5 import QtWidgets
        with patch.dict(os.environ, QT_QPA_PLATFORM="offscreen"):
            self.qt = QtWidgets.QApplication.instance() or QtWidgets.QApplication(["test"])
        names = ("LocalMemoryStore", "FeedbackStore", "LocalSenseVoiceEngine", "LocalSileroVAD", "InstantWindowsSpeaker")
        with patch.multiple(self.app, **{name: Mock() for name in names}):
            worker = self.app.QwenDiveWorker("wss://unused", "unused", Mock(has_user_strokes=Mock(return_value=False)))
        worker.session_active.set()
        worker.feedback.observe.return_value = ""
        worker.memory.recent_summary.return_value = []
        worker.heard = SimpleNamespace(text="", voiceprint_pass=True, is_non_speech_event=False, embedding=None,
                                       voiceprint_zone="owner", voiceprint_score=1., asr_ms=1., aed_tags=[], emotion="")
        worker.edge_asr.transcribe_and_verify.return_value = worker.heard
        worker.edge_asr.voiceprint.status_label = "test"
        return worker

    def feed_microphone(self, worker, *segments):
        """Feed (frames, level, voiced[, action]) without a device. Return the queued utterances."""
        import numpy as np
        voiced, now = [False], [1.]
        worker.local_vad.is_speech_frame.side_effect = lambda _: voiced[0]

        class Stream:
            def __init__(self, **kw):
                self.callback = kw["callback"]

            def __enter__(self):
                worker._stop_all = True
                for n, level, voiced[0], *action in segments:
                    for act in action:
                        act()
                    for _ in range(n):
                        self.callback(np.full((512, 1), level, dtype=np.int16), 512, None, None)
                        now[0] += .032

            def __exit__(self, *args):
                pass

        with patch.object(self.app.sd, "InputStream", Stream), patch.object(self.app.time, "perf_counter", lambda: now[0]):
            worker._run_local_edge_mic()
        return [audio for _, audio, _ in worker._asr_q.queue]

    def test_steady_noise_cannot_hold_an_utterance_open(self):
        # Fan noise at RMS 0.03 is louder than both upstream volume gates.
        worker = self.worker()
        worker.edge_asr.ready = False
        sent = self.feed_microphone(worker, (40, 3000, True), (300, 1000, False))
        self.assertEqual(len(sent), 1)
        self.assertLess(sent[0].size, 2.5 * 16000)

    def test_quick_stop_word_is_never_discarded(self):
        # Silero confirms a 180 ms word late, so only a frame or two is left to count.
        for left in (1, 3):
            worker = self.worker()
            worker.edge_asr.ready = False
            sent = self.feed_microphone(worker, (6, 3000, False), (left, 3000, True), (30, 0, False))
            self.assertEqual(len(sent), 1)
            self.assertGreater(sent[0].size, 6 * 512)

    def test_endless_speech_is_split(self):
        worker = self.worker()
        worker.edge_asr.ready = False
        sent = self.feed_microphone(worker, (1000, 3000, True), (30, 0, False))
        self.assertGreaterEqual(len(sent), 2)
        self.assertLess(max(audio.size for audio in sent), 16 * 16000)

    def test_partials_do_not_pile_up_and_resume(self):
        worker = self.worker()
        gate, resumed, running = threading.Event(), threading.Event(), []
        self.addCleanup(gate.set)

        def transcribe(*args, **kw):
            running.append(1)
            if len(running) > 1:
                resumed.set()
            gate.wait(5)
            return Mock(text="")

        worker.edge_asr.transcribe_and_verify.side_effect = transcribe
        counts = []

        def release():
            counts.append(len(running))
            gate.set()
            self.app.time.sleep(.2)

        self.feed_microphone(worker, (200, 3000, True), (100, 3000, True, release))
        self.assertEqual(counts, [1])
        self.assertTrue(resumed.wait(2))

    def speak(self, text, *, drafting=False):
        """Run one recognized sentence with our console in front. Return the native commands and queued messages."""
        worker = self.worker()
        worker.heard.text, worker.drafting = text, drafting
        self.events.clear()
        self.native.side_effect = lambda cmd, **kw: self.events.append((cmd, kw)) or (
            not kw["keep"] if cmd == "dismiss" else {})
        worker._process_local_utterance(None, .1)
        return self.events, [item for _, item in worker.out_q.queue]

    def test_voice_returns_focus_before_a_shortcut(self):
        for drafting in (False, True):
            sent, queued = self.speak("剪切", drafting=drafting)
            self.assertEqual(sent[0], ("dismiss", dict(keep=drafting)))
            # Never cut from the console while the user is typing in it.
            self.assertEqual(("key" in [cmd for cmd, _ in sent], len(queued)), (not drafting, int(drafting)))
        with self.app._input_lock:
            sent, queued = self.speak("讲解一下")
        self.assertNotIn("dismiss", [cmd for cmd, _ in sent])
        self.assertEqual(queued[0]["text"], "讲解一下")

    def test_misheard_stop_still_stops(self):
        for text in ("听一下。", "停一下"):
            self.assertEqual([item["type"] for item in self.speak(text)[1]], ["manual_barge_in"])
        self.assertEqual(self.speak("听一下录音")[1][0]["text"], "听一下录音")

    def test_typed_commands_keep_their_order_and_context(self):
        worker = self.worker()
        self.native.side_effect = lambda cmd, **kw: dict(foreground_id="8") if cmd == "context" else True
        worker.listen_mode, worker.mic_muted = "wake", True
        for text in ("确认", "点击保存"):
            worker.submit_text(text)
        while not worker._asr_q.empty():
            epoch, text, peak = worker._asr_q.get()
            worker._process_local_utterance(text, peak, epoch)
        sent = [item for _, item in worker.out_q.queue]
        self.assertEqual([(m["type"], m["text"], m["win_ctx"]["foreground_id"]) for m in sent],
                         [("text_input", "确认", "8"), ("text_input", "点击保存", "8")])
        worker.edge_asr.transcribe_and_verify.assert_not_called()
        worker.submit_text("点击删除")
        worker.submit_text("停一下")
        self.assertTrue(worker._asr_q.empty())

    def test_speech_finished_after_muting_is_dropped(self):
        worker = self.worker()
        worker.heard.text, worker.mic_muted = "剪切", True
        worker._process_local_utterance(None, .1)
        self.assertTrue(worker.out_q.empty())
        self.assertFalse(self.events)

    def test_a_misjudged_voice_can_stop_but_not_command_or_approve(self):
        for field, value in (("voiceprint_pass", False), ("is_non_speech_event", True)):
            for text, stops in (("止めて。", True), ("停一下", True), ("はい", False), ("保存ボタンをクリックして", False)):
                with self.subTest(field=field, text=text):
                    worker = self.worker()
                    worker.heard.text = text
                    setattr(worker.heard, field, value)
                    epoch = worker._speech_epoch
                    worker._process_local_utterance(None, .1)
                    self.assertEqual(worker._speech_epoch != epoch, stops)
                    sent = [item["type"] for _, item in worker.out_q.queue]
                    self.assertFalse({"text_input", "local_transcript"} & set(sent), sent)

    def test_side_talk_in_wake_mode_leaves_the_focus_alone(self):
        worker = self.worker()
        worker.heard.text, worker.listen_mode = "今天天气不错", "wake"
        worker._process_local_utterance(None, .1)
        self.assertNotIn("dismiss", [cmd for cmd, _ in self.events])

    def test_input_is_refused_once_another_window_is_in_front(self):
        planned = dict(_foreground_id="13")
        for action in (dict(act="click", x=1, y=1), dict(act="type", text="A", click_first=False),
                       dict(act="hotkey", keys=["cmd", "w"]), dict(act="browser_op", op="close_tab")):
            self.assertFalse(self.batch(dict(action, **planned))["ok"], action)
        self.assertFalse(self.events)
        self.assertTrue(self.batch(dict(act="click", x=1, y=1, _foreground_id="77"))["ok"])

    def test_switching_apps_while_typing_stops_the_rest(self):
        original = self.native.side_effect

        def switch(cmd, **kw):
            if cmd == "key" and kw["text"]:
                self.window, self.app_in_front = 9, 2
            return original(cmd, **kw)

        self.native.side_effect = switch
        result = self.batch(dict(act="type", text="AB", press_enter=True, click_first=False))
        self.assertFalse(result["ok"])
        self.assertEqual([(e["text"], e["down"]) for cmd, e in self.events if cmd == "key"], [("A", True), ("A", False)])

    def test_switching_apps_between_two_inputs_stops_the_rest(self):
        def user_switches(*_a, **_kw):
            self.window, self.app_in_front = 9, 2
            return "x"

        typed = dict(act="type", text="A", x=1, y=1)
        for actions, sent in (
            ([dict(act="wait", ms=60), dict(typed, click_first=False)], []),
            ([dict(act="wait", ms=60), dict(act="click", x=1, y=1)], []),
            ([dict(act="click", x=1, y=1), dict(act="wait", ms=60), typed], ["button", "button"]),
        ):
            self.events.clear()
            self.window, self.app_in_front = 77, 1
            with patch.object(self.app.Gestures, "pause", user_switches):
                self.assertFalse(self.batch(*(dict(a, _foreground_id="77") for a in actions))["ok"], actions)
            self.assertEqual([cmd for cmd, _ in self.events if cmd != "move"], sent)
            self.assertNotIn("key", [cmd for cmd, _ in self.events])

    def test_a_click_may_bring_its_own_app_or_window_to_the_front(self):
        original = self.native.side_effect
        typed = dict(act="type", text="A", x=1, y=1, _foreground_id="77")
        for app, window, arrives in ((2, 9, True), (1, 78, True), (3, 9, False)):
            self.window, self.app_in_front, self.app_under_pointer = 77, 1, min(app, 2)

            def click(cmd, **kw):
                if cmd == "button" and kw["down"]:
                    self.window, self.app_in_front = window, app
                return original(cmd, **kw)

            self.native.side_effect = click
            self.assertEqual(self.batch(typed)["ok"], arrives)

    def test_a_suggestion_list_does_not_interrupt_typing(self):
        original = self.native.side_effect

        def popup(cmd, **kw):
            if cmd == "key":
                self.window = 78  # Same app, new window on top.
            return original(cmd, **kw)

        self.native.side_effect = popup
        self.assertTrue(self.batch(dict(act="type", text="AB", click_first=False, _foreground_id="77"))["ok"])

    def test_a_plan_made_without_a_window_is_not_clicked_into_a_new_one(self):
        self.assertFalse(self.batch(dict(act="click", x=1, y=1, _foreground_id="0"))["ok"])
        self.assertFalse(self.events)

    def test_a_reconnect_sends_the_current_modes_before_anything_queued(self):
        worker = self.worker()
        worker.session_active.set()
        worker.safety_mode, worker.annotate_only = "strict", True
        worker.enqueue({"type": "config", "safety_mode": "smart", "annotate_only": False})
        worker.enqueue({"type": "text_input", "text": "点击保存"})
        sent = []

        class Socket:
            async def __aenter__(self):
                return self

            async def __aexit__(self, *_):
                pass

            async def send(self, data):
                sent.append(json.loads(data))

            def __aiter__(self):
                return self.messages()

            async def messages(self):
                yield json.dumps(dict(type="exec_batch", req_id="old", actions=[dict(act="click", x=1, y=1)]))
                while len(sent) < 3:
                    await asyncio.sleep(.01)
                worker._stop_all = True

        with patch.object(self.app.websockets, "connect", return_value=Socket()), \
                patch.object(self.app, "execute_action_batch") as execute:
            asyncio.run(asyncio.wait_for(worker._ws_main(), 5))
        execute.assert_not_called()  # Pointing only, whatever the gateway still had in transit.
        self.assertEqual([m["type"] for m in sent], ["config", "config", "text_input"])
        self.assertEqual({(m["safety_mode"], m["annotate_only"]) for m in sent[:2]}, {("strict", True)})

    def test_unknown_window_receives_no_keys(self):
        self.window = 0
        for action in (dict(act="type", text="好", clear=True, click_first=False), dict(act="hotkey", keys=["cmd", "w"])):
            self.assertFalse(self.batch(action)["ok"])
        self.assertFalse(self.events)

    def test_stop_ends_compound_operations(self):
        original = self.native.side_effect

        def stop(cmd, **kw):
            if cmd == "focus" or (cmd == "key" and kw["text"] == "b"):
                self.stop.set()
            return original(cmd, **kw) or cmd == "focus"

        self.native.side_effect = stop
        self.assertFalse(self.batch(dict(act="browser_op", op="find", query="ab"))["ok"])
        self.assertNotIn(36, [e["key"] for cmd, e in self.events if cmd == "key"])  # Return
        self.stop.clear()
        self.assertFalse(self.batch(dict(act="window_op", op="close", app="Notes"))["ok"])
        self.assertNotIn("window_op", [cmd for cmd, _ in self.events])

    def test_failed_release_cannot_turn_a_move_into_a_drag(self):
        original = self.native.side_effect

        def fail(cmd, **kw):
            if cmd == "button" and not kw["down"]:
                raise RuntimeError("release failed")
            return original(cmd, **kw)

        self.native.side_effect = fail
        self.assertFalse(self.batch(dict(act="click", x=300, y=300))["ok"])
        self.native.side_effect = original
        self.events.clear()
        self.assertTrue(self.batch(dict(act="mouse_move_relative", dx=5, dy=5, duration_ms=20))["ok"])
        self.assertEqual({e["held"] for cmd, e in self.events if cmd == "move"}, {""})

    def test_nothing_is_pasted_after_a_clipboard_failure(self):
        run = self.app.mac.subprocess.run
        for error in (self.app.mac.subprocess.CalledProcessError(1, "pbcopy"),
                      self.app.mac.subprocess.TimeoutExpired("pbcopy", 3)):
            with patch("subprocess.run", side_effect=error):
                self.assertFalse(self.batch(dict(act="system_op", op="clipboard_paste", value="千跃"))["ok"])
        self.assertIs(self.app.mac.subprocess.run, run)
        self.assertFalse(self.events)

    def test_pen_mode_updates_the_real_window(self):
        from PyQt5 import QtCore, QtWidgets
        with patch.dict(os.environ, QT_QPA_PLATFORM="offscreen"):
            self.qt = QtWidgets.QApplication.instance() or QtWidgets.QApplication(["test"])
        overlay = self.app.QwenDiveOverlay()
        self.addCleanup(overlay.close)
        overlay.show()
        for drawing in (True, False, True, False):
            overlay.set_draw_mode(drawing)
            self.qt.processEvents()
            passes = bool(overlay.windowHandle().flags() & QtCore.Qt.WindowTransparentForInput)
            self.assertEqual(passes, not drawing)

    def test_background_task_never_passes_a_shell_expression(self):
        runner = self.app.BackgroundSubtaskRunner(Mock())
        with patch("subprocess.Popen") as spawn:
            with self.assertRaises(ValueError):
                runner.submit_shell("diagnostic", "uname -m && uptime")
            spawn.assert_not_called()
            spawn.return_value.communicate.return_value = ("arm64", "")
            runner._run_worker("test", "test", "uname -m", ".", 1)
            self.assertEqual(spawn.call_args.args[0], ["/usr/bin/uname", "-m"])


@unittest.skipUnless(sys.platform == "darwin", "macOS sessions on the gateway")
class GatewayTests(unittest.IsolatedAsyncioTestCase):
    @classmethod
    def setUpClass(cls):
        try:
            with patch.dict(os.environ, NO_PROXY="*", no_proxy="*"):
                from server import gateway
        except ImportError as exc:
            raise unittest.SkipTest(f"Missing gateway dependencies: {exc}")
        cls.gateway = gateway

    def setUp(self):
        self.ws = Mock(send_json=AsyncMock())

    async def test_a_remote_gateway_may_circle_only_in_guide_mode_on_a_mac(self):
        gateway = self.gateway
        session = gateway.NativeSkydiveSession(self.ws, None, None)
        for guide, platform, annotate in ((True, "macOS", True), (False, "macOS", False), (True, "", False)):
            session.annotate_only = guide
            with patch.object(gateway, "_plan_skydive_windows_batch", AsyncMock()) as planner:
                await session.plan_batch(qa_lane_mode=True, win_ctx=dict(platform=platform))
            self.assertEqual("system_prompt" in planner.await_args.kwargs, annotate)

    async def test_a_queued_drawing_keeps_the_window_it_was_drawn_on(self):
        gateway = self.gateway
        session = gateway.NativeSkydiveSession(self.ws, None, None)
        session.send_json = AsyncMock()
        session.win_ctx = dict(platform="macOS", foreground_id="1")
        plan = dict(addressed=True, done=True, actions=[dict(act="click", x=1, y=2)])

        async def planner(**_):
            session.win_ctx = dict(platform="macOS", foreground_id="2")  # The task ahead of it changed windows.
            return plan, 1., "fast"

        execute = AsyncMock(return_value=dict(ok=True, win_ctx=dict(platform="macOS", foreground_id="2")))
        with patch.object(gateway, "_plan_skydive_windows_batch", planner), \
                patch.object(gateway.NativeSkydiveSession, "execute_batch_on_client", execute), \
                patch.object(session, "request_fresh_frame", AsyncMock(return_value=("f", session.win_ctx))):
            await session.dispatch_utterance("点击保存", force_direct=True)
            await session.dispatch_utterance("然后点击这个", force_direct=True, override_frame_b64="ink")
            session.win_ctx = dict(platform="macOS", foreground_id="2")
            await asyncio.gather(*(lane.task for lane in session.lanes.active_lanes()))
        self.assertEqual([call.args[0][0]["_foreground_id"] for call in execute.await_args_list], ["1", "1"])

    async def test_actions_carry_the_window_they_were_planned_for(self):
        from server.desktop_policy import bind_actions
        click = dict(act="click", x=1, y=1)
        self.assertEqual(bind_actions([click], dict(platform="macOS", foreground_id="7"), False)[0]["_foreground_id"], "7")
        self.assertEqual(bind_actions([click], dict(foreground_id="7"), False), [click])
