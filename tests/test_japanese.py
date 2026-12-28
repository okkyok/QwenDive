"""Japanese speech, routing and approval. No microphone or model."""
import ast
import os
from pathlib import Path
import re
import subprocess
import sys
import unittest
from unittest.mock import patch

from client.edge_audio import clean_transcript
from client.i18n import JA, to_japanese
from client.launch_intent import parse_launch_goal, resolve_web_site
from client.stop_intent import is_stop_intent
from server import gateway
from server.approval import voice_decision
from server.utterance import parse_request


class JapaneseStopTests(unittest.TestCase):
    def test_direct_commands(self):
        for text in (
            "止めて", "とめて", "待って", "ちょっと待って", "ちょっと、待って。", "やめて", "中止して", "キャンセルして",
            "一時停止", "ストップ", "ストップ！", "停止して", "止まって", "止まれ", "やめろ", "待ってください", "お待ちください",
            "今すぐ止めて", "操作を止めて", "今の操作をキャンセルして", "全部止めて", "もうやめて", "もういいです", "動かないで",
            "触らないで", "何もしないで", "クリックしないでください", "マウスを動かさないで", "アシスタント、止めて",
            "違う、止めて", "止めて、違うボタンだよ", "止めて止めて", "止 め て", "動くな", "待ってよ", "ねえ、ちょっと待って",
        ):
            with self.subTest(text=text):
                self.assertTrue(is_stop_intent(text))

    def test_other_requests_are_not_stops(self):
        for text in (
            "音楽を止めて", "動画を一時停止して", "サブスクリプションをキャンセルして", "予約をキャンセルして", "停止ボタンを押して",
            "キャンセルボタンを囲んで", "「止めて」と入力して", "止めてと入力して", "止めて、と入力して", "ストップウォッチを開いて",
            "待ってと書いて", "なぜ止まったの", "止め方を教えて", "キャンセルの方法は", "待っている人を検索して", "止めないで", "もう一度",
        ):
            with self.subTest(text=text):
                self.assertFalse(is_stop_intent(text))
                self.assertFalse(is_stop_intent(text, partial=True))

    def test_partial_fragments_wait_for_the_final_transcript(self):
        for text in ("止めて", "待って", "やめて", "キャンセル", "キャンセルして", "停止", "一時停止", "ストップ", "何もしないで"):
            with self.subTest(text=text):
                self.assertFalse(is_stop_intent(text, partial=True))
                self.assertTrue(is_stop_intent(text))
        for text in ("ちょっと待って", "今すぐ止めて", "止めてください", "止めて止めて"):
            with self.subTest(text=text):
                self.assertTrue(is_stop_intent(text, partial=True))


class JapaneseRoutingTests(unittest.TestCase):
    def test_kinds(self):
        for kind, texts in {
            "action": ("右のボタンを囲んで", "Safariを開いて", "保存ボタンをクリックしてください", "これを閉じてくれますか",
                       "どこかをクリックして", "ブラウザで猫を検索して", "下にスクロール"),
            "question": ("これは何ですか", "保存ボタンはどこ", "この画面を説明して", "使い方を教えて", "どういう意味？"),
            "correction": ("違う、右のボタン", "左じゃなくて右", "もっと右", "いや、隣のボタンを押して"),
            "literal": ("こんにちはと入力して", "「違う」と書いて"),
            "unclear": ("そのまま",),
        }.items():
            for text in texts:
                with self.subTest(text=text):
                    self.assertEqual(parse_request(text).kind, kind)

    def test_search(self):
        request = parse_request("このページで「猫 動画」を検索して")
        self.assertEqual((request.kind, request.query, request.current_view), ("search", "猫 動画", True))
        self.assertEqual(parse_request("天気を調べてください").query, "天気")


class JapaneseLaunchTests(unittest.TestCase):
    def test_known_names_skip_the_model(self):
        for text, name in (("Googleドライブを開いてください。", "Googleドライブ"), ("YouTubeを開いて", "YouTube"), ("電卓を開いて", "電卓"),
                           ("アシスタント、Chromeを起動して", "Chrome"), ("VS Codeを立ち上げて", "VS Code"), ("Gmail開いて", "Gmail"),
                           ("まず Slackを手前にしてください。", "Slack"), ("まずスラックを手前にしてください。", "スラック"),
                           ("LINEに切り替えて", "LINE"), ("メモを前面に出して", "メモ")):
            with self.subTest(text=text):
                self.assertEqual(parse_launch_goal(text), (name, ""))
        for name in ("Googleドライブ", "Google ドライブ", "グーグルドライブ", "google drive", "Googleドライブのサイト"):
            with self.subTest(name=name):
                self.assertEqual(resolve_web_site(name.replace("google drive", "googledrive")), "https://drive.google.com")

    def test_things_on_screen_still_need_the_model(self):
        for text in ("このリンクを開いて", "新しいタブを開いて", "保存したファイルを開いて", "設定を開いて", "PDFを開いて", "メニューを開いて",
                     "YouTubeを開いて猫を検索して", "昨日のメールを開いて", "Googleドライブの資料を開いて", "YouTubeを開いてと入力して",
                     "どうやってChromeを開くの", "Chromeを開かないで", "開いて", "この図を手前にして", "日本語に切り替えて", "次のタブに切り替えて"):
            with self.subTest(text=text):
                self.assertEqual(parse_launch_goal(text), ("", ""))


class JapaneseApprovalTests(unittest.TestCase):
    def test_only_explicit_answers_decide(self):
        for text in ("はい", "はい。", "実行して", "はい、実行してください", "承認します", "はい、お願いします"):
            with self.subTest(text=text):
                self.assertIs(voice_decision(text), True)
        for text in ("いいえ", "だめ", "ダメです", "違う", "実行しないで", "いいえ、しないでください", "やめて", "キャンセル", "待って"):
            with self.subTest(text=text):
                self.assertIs(voice_decision(text), False)
        for text in ("はい、でも右のボタン", "いいです", "大丈夫", "実行ボタンを押して", "はいと入力して", "うん", "これは何"):
            with self.subTest(text=text):
                self.assertIsNone(voice_decision(text))


class LanguageSettingTests(unittest.TestCase):
    def test_transcript_filter_follows_the_recognition_language(self):
        self.assertEqual(clean_transcript("点击のボタン", "zh", "zh"), "点击")
        self.assertEqual(clean_transcript("カタカナ", "ja", "zh"), "")
        self.assertEqual(clean_transcript("打开克罗姆", "zh", "zh"), "打开Chrome")
        self.assertEqual(clean_transcript("右のボタン안녕", "ja", "ja"), "右のボタン")
        self.assertEqual(clean_transcript("保存 ボタン を 開 いて。", "ja", "ja"), "保存ボタンを開いて。")
        self.assertEqual(clean_transcript("重視して。", "ja", "ja"), "中止して。")
        self.assertEqual(clean_transcript("品質を重視して", "ja", "ja"), "品質を重視して")
        self.assertEqual(clean_transcript("안녕", "ko", "auto"), "안녕")

    def load(self, code, **env):
        return subprocess.run([sys.executable, "-c", code], env={**os.environ, **env}, capture_output=True, text=True)

    def test_answer_language(self):
        code = ("from server import gateway as g; from macos.qt.local import MAC_PROMPT;"
                "print(g._localize_prompt(MAC_PROMPT + g.SKYDIVE_SYSTEM_CONTROL + g.SKYDIVE_SYSTEM_PARALLEL_QA))")
        out = self.load(code, QWENDIVE_LANG="ja")
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertIn("必ず日本語で答える", out.stdout)
        self.assertNotRegex(out.stdout, r"Respond in Chinese|Chinese.char")
        out = self.load(code, QWENDIVE_LANG="zh")
        self.assertIn("Respond in Chinese", out.stdout)
        self.assertNotIn("日本語", out.stdout)

    def test_settings(self):
        code = "from client import config as c; print(c.LANG, c.ASR_LANG)"
        self.assertEqual(self.load(code, QWENDIVE_LANG="ja", QWENDIVE_ASR_LANG="").stdout.split(), ["ja", "ja"])
        self.assertEqual(self.load(code, QWENDIVE_LANG="ja", QWENDIVE_ASR_LANG="auto").stdout.split(), ["ja", "auto"])
        self.assertIn("QWENDIVE_ASR_LANG", self.load(code, QWENDIVE_ASR_LANG="fr").stderr)



class InterfaceTests(unittest.TestCase):
    """Every string that reaches the interface needs an entry in client/i18n.py."""
    SHOWN = {"tr", "append_log", "speak", "_on_caption", "map"}
    INTERNAL = {"千跃，"}

    def shown(self, path):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf8"))):
            if not isinstance(node, ast.Call):
                continue
            func = node.func
            name = getattr(func, "attr", getattr(func, "id", ""))
            if name == "emit" and getattr(func.value, "attr", "") in ("sig_log", "sig_caption", "sig_state") \
                    or name in self.SHOWN:
                parts = [part for arg in node.args for part in ast.walk(arg)]
                nested = {id(v) for part in parts if isinstance(part, ast.JoinedStr) for v in part.values}
                for part in parts:
                    if isinstance(part, ast.JoinedStr):
                        yield part.lineno, "".join(v.value if isinstance(v, ast.Constant) else "7" for v in part.values)
                    elif isinstance(part, ast.Constant) and isinstance(part.value, str) and id(part) not in nested:
                        yield part.lineno, part.value

    def test_every_shown_string_is_translated(self):
        root = Path(gateway.__file__).resolve().parents[1]
        for name in ("client/qwendive_app.py", "client/feedback_ui.py", "server/gateway.py", "macos/qt/launch.py"):
            for line, text in self.shown(root / name):
                if re.search(r"[\u4e00-\u9fff]", text) and text not in self.INTERNAL:
                    with self.subTest(file=name, line=line, text=text):
                        self.assertNotEqual(to_japanese(text), text)

    @unittest.skipUnless(sys.platform == "darwin", "macOS only")
    def test_web_addresses_are_escaped_once(self):
        from client import mac_desktop
        with patch.object(mac_desktop.subprocess, "run") as run, patch.object(mac_desktop, "_expect"):
            mac_desktop.startfile("https://example.com/s?q=天気&x=%20#a")
        self.assertEqual(run.call_args.args[0][1], "https://example.com/s?q=%E5%A4%A9%E6%B0%97&x=%20#a")

    def test_placeholders_match(self):
        for source, target in JA.items():
            with self.subTest(source=source):
                self.assertEqual(source.count("{}"), target.count("{}"))

    def test_inserted_text_and_unknown_text(self):
        self.assertEqual(to_japanese("屏幕采集暂停：屏幕采集超时"), "画面の取得を一時停止：画面の取得が時間切れになりました")
        self.assertEqual(to_japanese("青いボタンです。"), "青いボタンです。")
        self.assertEqual(to_japanese("確認 {x}"), "確認 {x}")


if __name__ == "__main__":
    unittest.main()
