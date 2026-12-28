"""The optional gateway that runs the model on the Mac. Nothing here loads a model."""
import asyncio
import os
import sys
import unittest
from unittest.mock import AsyncMock, Mock, patch


@unittest.skipUnless(sys.platform == "darwin", "macOS local gateway")
class LocalSessionTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        try:
            with patch.dict(os.environ, NO_PROXY="*", no_proxy="*"):
                from macos.qt.local import LocalSession
        except ImportError as exc:
            raise unittest.SkipTest(f"Missing gateway dependencies: {exc}")
        self.ws = AsyncMock()
        self.session = LocalSession(self.ws, None, None, model=AsyncMock())

    async def plan(self, text, annotate_only=False, step=1, ctx=None, **plan):
        from macos.qt import local
        self.session.model = Mock(startup=Mock(), ready=AsyncMock(return_value=False))
        self.session.annotate_only = annotate_only
        reply = AsyncMock(return_value=(dict(plan, addressed=True), 1., "fast"))
        with patch.object(local.gateway, "_plan_skydive_windows_batch", reply):
            result, _, _ = await self.session.plan_batch(
                user_text=text, win_ctx=ctx or {}, frame_b64="", qa_lane_mode=annotate_only,
                addressee_ctx=dict(step=step, user_drew_ink=False))
        return result

    async def test_attaches_only_to_a_server_on_this_mac(self):
        import httpx
        from macos import runtime
        for url in ("https://example.com/v1", "http://192.168.0.2:8000/v1", "http://127.0.0.1.example.com/v1",
                    "http://127.0.0.1@example.com/v1", "http://example.com/v1?127.0.0.1"):
            with self.subTest(url=url), self.assertRaises(RuntimeError):
                runtime.local_url(url)

        def serve(request):
            if request.url.path == "/v1/models":
                return httpx.Response(200, json={"data": [{"id": "a"}, {"id": "b"}]})
            return httpx.Response(200, json={})
        connect = httpx.AsyncClient
        clients = lambda **_: connect(transport=httpx.MockTransport(serve))
        gateway = runtime.gateway
        env = dict(QWENDIVE_LOCAL_URL="http://127.0.0.1:8000/v1/", QWENDIVE_LOCAL_MODEL="")
        with patch.multiple(gateway, _http=AsyncMock(), _vllm_pool=None, SYSTEM2_MODEL="", SYSTEM2_VLLM_URL="",
                            SYSTEM2_VLLM_URLS=[""]), patch.object(runtime.httpx, "AsyncClient", side_effect=clients), \
                patch("asyncio.create_subprocess_exec", AsyncMock()) as started, patch.dict(os.environ, env):
            model = runtime.LocalModel()
            with self.assertRaisesRegex(RuntimeError, "QWENDIVE_LOCAL_MODEL"):
                await model.ready()
            os.environ["QWENDIVE_LOCAL_MODEL"] = "b"
            self.assertTrue(await model.ready())
            self.assertFalse(await model.ready())
            self.assertEqual((gateway.SYSTEM2_VLLM_URLS, gateway.SYSTEM2_MODEL), (["http://127.0.0.1:8000/v1"], "b"))
            await model.close()
            started.assert_not_called()

    async def test_model_drafts_with_mtp_unless_disabled(self):
        from macos.runtime import LocalModel
        files = dict.fromkeys(("QWENDIVE_LLAMA", "QWENDIVE_MODEL", "QWENDIVE_MMPROJ"), __file__)
        for value, expected in (("1", True), ("0", False)):
            started = AsyncMock(side_effect=OSError)
            with patch.dict(os.environ, files, QWENDIVE_MTP=value, QWENDIVE_LOCAL_URL=""), \
                    patch("asyncio.create_subprocess_exec", started), self.assertRaises(OSError):
                await LocalModel()._start()
            self.assertEqual("draft-mtp" in started.await_args.args, expected)

    async def test_guide_mode_never_claims_or_retries_an_action(self):
        from macos.qt import local
        opened = dict(act="callout", title="计算器已打开", x=5, y=5)
        plan = await self.plan("打开计算器", True, done=False, next_step="等待", plan=["a", "b"], speak="",
                               actions=[dict(act="open_app", app="计算器"), opened])
        self.assertEqual((plan["actions"], plan["done"], plan["next_step"], plan["plan"]), ([], True, "", []))
        self.assertIn(local.GUIDE_ONLY, plan["speak"])
        for text in ("帮我把计算器打开", "千跃，打开计算器"):
            plan = await self.plan(text, True, done=True, speak="计算器已经打开了", actions=[opened])
            self.assertEqual(plan["actions"], [])
            self.assertIn(local.GUIDE_ONLY, plan["speak"])
        plan = await self.plan("点击右上角", True, done=True, speak="已点击", actions=[dict(act="click", x=900, y=80)])
        self.assertEqual(plan["actions"], [dict(act="annotate", x=900, y=80)])
        for text, title in (("讲解一下", "讲解"), ("点击哪里能看历史记录", "点这个时钟图标")):
            card = dict(act="callout", title=title, text="说明", x=900, y=80)
            plan = await self.plan(text, True, done=True, speak="在右上角", actions=[card])
            self.assertEqual((plan["actions"], plan["speak"]), ([card], "在右上角"))

    async def test_nothing_is_circled_at_the_default_centre(self):
        plan = await self.plan("圈出5", True, done=True, speak="", actions=[
            dict(act="annotate", label="5"), dict(act="callout", title="说明", text="说明")])
        self.assertEqual(plan["actions"], [dict(act="callout", title="说明", text="说明", circle=False)])

    async def test_named_control_overrides_miscopied_position(self):
        ctx = dict(uia_complete=True, uia=[
            dict(n="1", x=404, y=589), dict(n="2", x=430, y=589), dict(n="", x=9, y=9),
            dict(n="关闭", x=10, y=10), dict(n="关闭", x=90, y=10), dict(n="删除", x=500, y=100)])
        # The far 删除 is more likely another, unlisted control than a small copying mistake.
        clicks = [dict(act="click", label=label, x=450, y=550) for label in ("1", "关闭", "", "没有", "删除")]
        plan = await self.plan("点击1", ctx=ctx, done=True, actions=clicks)
        self.assertEqual([(a["x"], a["y"]) for a in plan["actions"]], [(404, 589)] + [(450, 550)]*4)
        plan = await self.plan("点击1", ctx=dict(ctx, uia_complete=False), done=True, actions=clicks[:1])
        self.assertEqual(plan["actions"], clicks[:1])

    async def test_success_is_not_claimed_without_input(self):
        from macos.qt import local
        focus = [dict(act="focus_window", app="Calculator"), dict(act="wait", ms=500)]
        ask = "点击计算器中的5"
        plan = await self.plan(ask, done=True, speak="正在点击", actions=[*focus, dict(act="callout", title="5")])
        self.assertEqual((plan["done"], plan["next_step"]), (False, ask))
        plan = await self.plan(ask, step=2, done=True, speak="已点击", actions=focus)
        self.assertEqual((plan["actions"], plan["done"]), ([], True))
        self.assertIn(local.NOT_DONE, plan["speak"])
        # A later step may finish quietly once real input was sent.
        click = dict(act="click", label="5", x=1, y=1)
        for ok, speak in ((False, plan["speak"]), (True, "已点击")):
            with patch("server.gateway.NativeSkydiveSession.execute_batch_on_client", AsyncMock(return_value=dict(ok=ok))):
                await self.session.execute_batch_on_client([click])
            self.assertEqual((await self.plan(ask, step=2, done=True, speak="已点击", actions=[]))["speak"], speak)
        self.session.acted = False
        self.assertEqual((await self.plan("切换到计算器", done=True, speak="好的", actions=focus))["speak"], "好的")
        self.assertEqual((await self.plan("怎么输入表情", done=True, speak="按地球键", actions=[]))["speak"], "按地球键")

    async def test_schema_requires_a_position_for_clicks(self):
        from macos.qt.local import gateway, strict_schema
        pointer, *others = strict_schema()["properties"]["actions"]["items"]["anyOf"]
        self.assertEqual(pointer["required"], ["act", "label", "x", "y"])
        self.assertEqual(sorted(act for kind in (pointer, *others) for act in kind["properties"]["act"]["enum"]),
                         sorted(gateway.ACTION_TYPES))

    async def test_explaining_uses_one_request_and_a_small_picture(self):
        import base64
        import io
        from PIL import Image
        from macos.qt import local
        buf = io.BytesIO()
        Image.new("RGB", (1920, 1080)).save(buf, "JPEG")
        frame = base64.b64encode(buf.getvalue()).decode()
        width = lambda data: Image.open(io.BytesIO(base64.b64decode(data))).width
        planner = AsyncMock(return_value=(dict(done=True, actions=[]), 1., "fast"))
        explain = AsyncMock(return_value="表計算の画面です。売上が並んでいます。")
        self.session.model.ready.return_value = False
        with patch.object(local.gateway, "_plan_skydive_windows_batch", planner), \
                patch.object(local.gateway, "_generate_real_screen_explanation", explain):
            async def ask(text):
                return (await self.session.plan_batch(
                    user_text=text, frame_b64=frame, win_ctx={}, qa_lane_mode=True, annotate_only=True,
                    addressee_ctx=dict(step=1, force_addressed=True)))[0]
            plan = await ask("この画面を説明して")
            self.assertEqual((plan["speak"], width(explain.await_args.args[0])), ("表計算の画面です。", 1280))
            planner.assert_not_awaited()
            await ask("保存ボタンを囲んで説明して")
            self.assertEqual(width(planner.await_args.kwargs["frame_b64"]), 1920)
            self.assertEqual(explain.await_count, 1)

    async def test_model_sees_every_open_app(self):
        from macos.qt import local
        sent = Mock(side_effect=RuntimeError("no request in tests"))
        apps = [f"App{i}" for i in range(16)] + ["Slack"]
        with patch.object(local.gateway, "_http", Mock(stream=sent)):
            try:
                await local.gateway._plan_skydive_windows_batch(
                    user_text="スラックの場所は", frame_b64="", history=[], addressee_ctx=dict(step=1),
                    win_ctx=dict(platform="macOS", open_windows=apps))
            except RuntimeError:
                pass
        self.assertIn('"Slack"', str(sent.call_args.kwargs["json"]["messages"]))

    async def test_schema_allows_only_known_operation_names(self):
        from client.win_os_interface import BROWSER_OPS
        from macos.qt.local import STRICT_SCHEMA
        variants = STRICT_SCHEMA["properties"]["actions"]["items"]["anyOf"]
        allowed = [v for v in variants if "browser_op" in v["properties"]["act"]["enum"]]
        self.assertEqual(len(allowed), 1)
        self.assertEqual(set(allowed[0]["properties"]["op"]["enum"]), BROWSER_OPS)
        self.assertIn("op", allowed[0]["required"])

    async def test_window_switch_is_followed_by_a_fresh_look(self):
        from server.desktop_policy import bind_actions
        focus, click = dict(act="focus_window", app="Calculator"), dict(act="click", label="5", x=300, y=300)
        old = dict(foreground_process="Mail", uia_complete=True, uia=[dict(n="5", x=310, y=310)])
        plan = await self.plan("点击计算器中的5", ctx=old, done=True, sensitive=True, actions=[focus, click])
        self.assertEqual(bind_actions(plan["actions"], old, False), [focus])
        # Repeating the switch must not postpone the click again, and the click still needs approval.
        now = dict(foreground_names=["计算器", "Calculator"], uia_complete=True, uia=[dict(n="5", x=350, y=350)])
        plan = await self.plan("点击计算器中的5", step=2, ctx=now, done=True, sensitive=False, actions=[focus, click])
        self.assertEqual([(a["act"], a["x"]) for a in plan["actions"]], [("click", 350)])
        self.assertTrue(plan["done"] and plan["sensitive"])
        with patch("server.gateway.NativeSkydiveSession.run_turn", AsyncMock()):
            await self.session.run_turn(2, "点击5")  # A new request starts clean.
        plan = await self.plan("点击5", ctx=now, done=True, sensitive=False, actions=[click])
        self.assertFalse(plan["sensitive"])

    async def test_positions_from_a_window_no_longer_in_front_are_replanned(self):
        from macos.qt import local
        session = self.session
        session.model = Mock(startup=Mock(), ready=AsyncMock(return_value=False))
        seen = dict(foreground_id="1")
        session.win_ctx = dict(foreground_id="1")

        async def reply(**kw):
            if len(calls := planner.await_args_list) == 1:
                session.win_ctx = dict(foreground_id="2")  # The user switched windows while the model was busy.
            return dict(addressed=True, done=True, sensitive=len(calls) == 1,
                        actions=[dict(act="click", label="", x=len(calls), y=1)]), 1., "fast"

        planner = AsyncMock(side_effect=reply)
        session.request_fresh_frame = AsyncMock(side_effect=lambda **_: ("new", session.win_ctx))
        with patch.object(local.gateway, "_plan_skydive_windows_batch", planner):
            args = dict(user_text="点击保存", win_ctx=seen, frame_b64="old", addressee_ctx=dict(step=1))
            plan, _, _ = await session.plan_batch(**args)
            self.assertEqual([c.kwargs["frame_b64"] for c in planner.await_args_list], ["old", "new"])
            self.assertEqual((plan["actions"][0]["x"], seen["foreground_id"]), (2, "2"))
            # Flagged before the switch, so still sensitive after it.
            self.assertTrue(plan["sensitive"])
            # Give up on a window that keeps changing, and on one the user drew on.
            session.request_fresh_frame.side_effect = lambda **_: ("new", dict(foreground_id="3"))
            for ink, calls in ((False, 3), (True, 1)):
                planner.reset_mock()
                await session.plan_batch(**dict(args, win_ctx=dict(foreground_id="3"),
                                                addressee_ctx=dict(step=1, user_drew_ink=ink)))
                self.assertEqual(planner.await_count, calls)

    async def test_a_search_planned_for_one_window_never_reaches_another(self):
        from macos.qt import local
        session = self.session
        session.turn_id = 1
        field = dict(id="11_1", n="搜索", t="Input", x=5, y=5)
        first = dict(platform="macOS", foreground_id="11", uia=[field])
        session.win_ctx = first
        session.model = Mock(startup=Mock(), ready=AsyncMock(return_value=True))
        session.request_fresh_frame = AsyncMock(side_effect=[
            ("a", first), *[("b", dict(platform="macOS", foreground_id="22", uia=[]))] * 9])
        nothing = dict(addressed=True, done=True, speak="没有找到搜索框", actions=[])
        with patch.object(local.gateway, "_plan_skydive_windows_batch", AsyncMock(return_value=(nothing, 1., "fast"))), \
                patch.object(local.gateway.NativeSkydiveSession, "execute_batch_on_client", AsyncMock()) as execute:
            await session.run_turn(1, "在当前页面搜索苹果")
        execute.assert_not_called()

    async def test_opening_a_known_site_skips_the_model_but_not_the_confirmation(self):
        from macos.qt import local
        session = self.session
        session.safety_mode = "strict"
        session.win_ctx = dict(platform="macOS")
        run = AsyncMock(return_value=dict(ok=True))
        kinds = lambda: [call.args[0]["type"] for call in self.ws.send_json.await_args_list]
        with patch.object(local.gateway, "_plan_skydive_windows_batch", AsyncMock()) as planner, \
                patch.object(local.gateway.NativeSkydiveSession, "execute_batch_on_client", run):
            for answer in ("いいえ", "はい"):
                self.ws.send_json.reset_mock()
                await session.dispatch_utterance("Googleドライブを開いてください。", force_direct=True)
                tasks = [lane.task for lane in session.lanes.active_lanes()]
                for _ in range(100):
                    if session.pending_approval_ev:
                        break
                    await asyncio.sleep(0.01)
                self.assertIn("approval_request", kinds())
                run.assert_not_awaited()
                await session.dispatch_utterance(answer, force_direct=True)
                await asyncio.gather(*tasks)
        planner.assert_not_awaited()
        self.assertEqual([a["app"] for a in run.await_args.args[0]], ["https://drive.google.com"])
        self.assertEqual(run.await_count, 1)

    async def test_guide_mode_draws_circles_and_never_sends_input(self):
        from macos.qt import local
        session = self.session
        session.annotate_only = True
        session.latest_frame_b64 = "frame"
        session.win_ctx = dict(platform="macOS")
        session.model = Mock(startup=Mock(), ready=AsyncMock(return_value=False))

        async def reply(**kw):
            self.assertIn("ANNOTATE ONLY", kw["system_prompt"])
            session.annotate_only = False  # The box is cleared while the model is still thinking.
            return dict(addressed=True, done=True, actions=[dict(act="click", label="保存", x=3, y=4)]), 1., "fast"

        with patch.object(local.gateway, "_plan_skydive_windows_batch", reply):
            await session.dispatch_utterance("点击保存", force_direct=True)
            await asyncio.gather(*(lane.task for lane in session.lanes.active_lanes()))
        sent = [call.args[0] for call in self.ws.send_json.await_args_list]
        self.assertEqual([(m["x"], m["y"]) for m in sent if m["type"] == "annotate"], [(3, 4)])
        self.assertIn(local.GUIDE_ONLY, [m["text"] for m in sent if m["type"] == "speak_text"][0])
        self.assertNotIn("exec_batch", [m["type"] for m in sent])
