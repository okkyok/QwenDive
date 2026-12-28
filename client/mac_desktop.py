"""macOS versions of the desktop helpers in qwendive_app.py, under the same names and Windows key codes."""
from __future__ import annotations

import base64
from contextlib import contextmanager
import ctypes
from fractions import Fraction
from functools import lru_cache
import io
import json
import os
from pathlib import Path
import subprocess
import threading
import time
from typing import Any, Callable, Iterator
from urllib.parse import quote

import av
from PIL import Image
from PyQt5 import QtCore

if __package__:
    from .config import LANG
    from .i18n import tr
    from .win_ocr import _norm_ocr_text, find_text_center
else:
    from config import LANG
    from i18n import tr
    from win_ocr import _norm_ocr_text, find_text_center

# Key names -> Windows virtual keys, as in qwendive_app.py, plus Mac names and punctuation.
VK_MAP = {c: ord(c.upper()) for c in "abcdefghijklmnopqrstuvwxyz0123456789"}
VK_MAP.update({
    "backspace": 0x08, "bs": 0x08, "tab": 0x09, "enter": 0x0D, "return": 0x0D, "shift": 0x10,
    "ctrl": 0x11, "control": 0x11, "alt": 0x12, "menu": 0x12, "option": 0x12, "esc": 0x1B, "escape": 0x1B,
    "space": 0x20, "pageup": 0x21, "pagedown": 0x22, "end": 0x23, "home": 0x24, "left": 0x25, "up": 0x26,
    "right": 0x27, "down": 0x28, "delete": 0x2E, "del": 0x2E, "win": 0x5B, "lwin": 0x5B, "super": 0x5B,
    "cmd": 0x5B, "command": 0x5B, ";": 0xBA, "=": 0xBB, ",": 0xBC, "-": 0xBD, ".": 0xBE, "/": 0xBF,
    "`": 0xC0, "[": 0xDB, "\\": 0xDC, "]": 0xDD, "'": 0xDE,
})
VK_MAP.update({f"f{i}": 0x6F + i for i in range(1, 13)})

# Windows virtual keys -> macOS key codes.
KEYCODES = {ord(c): code for code, c in enumerate("ASDFHGZXCV")}
KEYCODES.update({ord(c): code for code, c in enumerate("BQWERYT123465", 11)})
KEYCODES.update(zip(map(ord, "9780OUIPLJKNM"), (25, 26, 28, 29, 31, 32, 34, 35, 37, 38, 40, 45, 46)))
KEYCODES.update({
    0x08: 51, 0x09: 48, 0x0D: 36, 0x10: 56, 0x11: 59, 0x12: 58, 0x1B: 53, 0x20: 49, 0x21: 116, 0x22: 121,
    0x23: 119, 0x24: 115, 0x25: 123, 0x26: 126, 0x27: 124, 0x28: 125, 0x2E: 117, 0x5B: 55,
    0x6A: 67, 0x6B: 69, 0x6D: 78, 0x6F: 75,  # Number pad * + - /
    0xBA: 41, 0xBB: 24, 0xBC: 43, 0xBD: 27, 0xBE: 47, 0xBF: 44, 0xC0: 50, 0xDB: 33, 0xDC: 42, 0xDD: 30, 0xDE: 39,
})
KEYCODES.update(zip(range(0x70, 0x7C), (122, 120, 99, 118, 96, 97, 98, 100, 101, 109, 103, 111)))
MEDIA = {0xAD: 7, 0xAE: 1, 0xAF: 0, 0xB3: 16}
FLAGS = {55: 1 << 20, 56: 1 << 17, 58: 1 << 19, 59: 1 << 18}

# Windows shortcuts whose Mac equivalent is more than Ctrl -> Command.
SHORTCUTS = {
    ("win", "d"): ("f11",), ("win", "shift", "s"): ("cmd", "shift", "4"), ("alt", "tab"): ("cmd", "tab"),
    ("f5",): ("cmd", "r"), ("f11",): ("control", "cmd", "f"), ("alt", "left"): ("cmd", "["),
    ("alt", "right"): ("cmd", "]"), ("ctrl", "tab"): ("control", "tab"),
    ("ctrl", "shift", "tab"): ("control", "shift", "tab"),
}
WINDOW_SHORTCUTS = {
    ("win", "up"): "maximize", ("win", "down"): "minimize", ("alt", "f4"): "close",
    ("win", "left"): "snap_left", ("win", "right"): "snap_right",
}
FAST_APP_MAP = {
    key: app for app, names in {
        "TextEdit": "notepad 记事本 文本编辑 textedit", "Calculator": "calc calculator 计算器 電卓 計算機",
        "Safari": "safari 浏览器 サファリ", "Microsoft Edge": "msedge edge edge浏览器 a姐浏览器 一些浏览器 ag浏览器",
        "Google Chrome": "chrome chrome浏览器 谷歌浏览器 クローム グーグルクローム",
        "Finder": "explorer 文件管理器 资源管理器 我的电脑 finder 访达 ファインダー", "Terminal": "terminal 终端 cmd powershell ターミナル",
        "System Settings": "settings 系统设置 设置 システム設定", "Activity Monitor": "任务管理器 活动监视器 taskmgr アクティビティモニタ",
        "Visual Studio Code": "code vscode", "WeChat": "微信 wechat", "Notes": "备忘录 notes メモ メモ帳",
        "Calendar": "カレンダー", "Maps": "マップ", "Reminders": "リマインダー", "Preview": "プレビュー", "Music": "ミュージック",
        "Mail": "メールアプリ", "Photos": "写真アプリ", "Messages": "メッセージアプリ",
        "Slack": "スラック", "Discord": "ディスコード", "zoom.us": "ズーム", "LINE": "ライン", "Notion": "ノーション",
        "Obsidian": "オブシディアン", "Microsoft Teams": "チームズ", "Chatwork": "チャットワーク", "Telegram": "テレグラム",
    }.items() for key in names.split()
}
# ms-settings: pages that win_os_interface.py can ask for -> panes in System Settings.
SETTINGS = {
    "network-wifi": "com.apple.wifi-settings-extension", "network": "com.apple.Network-Settings.extension",
    "bluetooth": "com.apple.BluetoothSettings", "display": "com.apple.Displays-Settings.extension",
    "sound": "com.apple.Sound-Settings.extension", "startupapps": "com.apple.LoginItems-Settings.extension",
    "windowsupdate": "com.apple.Software-Update-Settings.extension",
    "powersleep": "com.apple.Battery-Settings.extension", "batterysaver": "com.apple.Battery-Settings.extension",
    "personalization-background": "com.apple.Wallpaper-Settings.extension",
    "personalization": "com.apple.Appearance-Settings.extension",
    "dateandtime": "com.apple.Date-Time-Settings.extension",
    "regionlanguage": "com.apple.Localization-Settings.extension", "typing": "com.apple.Keyboard-Settings.extension",
    "privacy": "com.apple.settings.PrivacySecurity.extension", "storagesense": "com.apple.settings.Storage",
    "about": "com.apple.SystemProfiler.AboutExtension",
}
_state = threading.local()
_press = dict(button="", spot=(0, 0), at=0.0, count=1)


@lru_cache(maxsize=1)
def _library() -> ctypes.CDLL:
    path = os.environ.get("QWENDIVE_NATIVE") or Path(__file__).resolve().parents[1] / "build/qt-deps/libQwenDiveNative.dylib"
    lib = ctypes.CDLL(str(path))
    lib.qd_request.argtypes = [ctypes.c_char_p]
    lib.qd_request.restype = ctypes.c_void_p
    lib.qd_free.argtypes = [ctypes.c_void_p]
    lib.qd_free.restype = None
    return lib


def native(cmd: str, **kw: Any) -> Any:
    lib = _library()
    data = lib.qd_request(json.dumps(dict(cmd=cmd, **kw)).encode("utf8"))
    if not data:
        raise RuntimeError("原生接口返回无效数据")
    try:
        reply = json.loads(ctypes.string_at(data))
    finally:
        lib.qd_free(data)
    if "error" in reply:
        raise RuntimeError(reply["error"])
    return reply["result"]


def startfile(target: str) -> None:
    """os.startfile for macOS: an app name, a path, a web address or a Windows settings page."""
    if check := getattr(_state, "check", None):
        check()
    if target.startswith("ms-settings:"):
        page = target.partition(":")[2]
        pane = next((pane for key, pane in SETTINGS.items() if page.startswith(key)), "")
        if page and not pane:
            raise OSError(f"macOS 没有对应的设置页：{page}")
        args = ["x-apple.systempreferences:" + pane] if pane else ["-a", "System Settings"]
    else:
        if target.startswith(("https://", "http://")):
            target = quote(target, safe="%/:=&?~#+!$,;'@()*[]")  # Search words often arrive unescaped.
        args = [target] if target.startswith(("/", "https://", "http://")) else ["-a", target]
    try:
        subprocess.run(["/usr/bin/open", *args], check=True, timeout=4, capture_output=True)
    except subprocess.SubprocessError as exc:
        raise OSError(f"无法打开 {target}") from exc
    _expect()


os.startfile = startfile  # Shared code opens apps, settings and folders through this name.


@contextmanager
def batch(check: Callable[[], None], actions: list[dict[str, Any]]) -> Iterator[None]:
    """Run one batch. Before each new input, look for a stop and for a window the user has switched to."""
    planned = next((int(a["_foreground_id"]) for a in actions if "_foreground_id" in a), None)
    _state.check = check
    _expect(None, planned)
    try:
        yield
    finally:
        _state.check = None


def _expect(app: int | None = None, window: int | None = None) -> None:
    """Remember what should be in front at the next input. None means our own action may have changed it."""
    _state.app, _state.window = app, window


def _allow(keys: bool = False) -> None:
    """Called before every press and move, never before a release.

    Raises:
        RuntimeError: Another window is in front, or nothing can receive keys.
    """
    check = getattr(_state, "check", None)
    if check is None:
        return
    for _ in range(20):  # Our own click or console may still be handing over the focus.
        check()
        app, window = native("front")
        if _state.app in (None, app) and _state.window in (None, window) and (window or not keys):
            _expect(app, window)
            return
        time.sleep(0.025)
    raise RuntimeError("前台窗口已切换，已停止输入" if window else "未找到前台窗口，请先激活目标窗口")


def get_window_context(include_uia: bool = False) -> dict[str, Any]:
    ctx = native("context", inspect=include_uia)
    app = ctx.get("foreground_app", "")
    # Every name the model may use for the app in front.
    ctx["foreground_names"] = [ctx.get("foreground_process", ""), app,
                               *(alias for alias, name in FAST_APP_MAP.items() if name == app)]
    return ctx


def extract_foreground_uia(max_elements: int = 60, time_budget_ms: float = 150.0) -> list[dict[str, Any]]:
    return get_window_context(True)["uia"][:max_elements]


def click_uia_target(*_args: Any) -> None:
    # The gateway already copied the control's position into the action, and the caller falls back to it.
    raise RuntimeError("使用控件坐标")


def exclude_hwnd_from_capture(_hwnd: int) -> None:
    """ScreenCaptureKit leaves this app out at the source."""


def is_client_admin() -> bool:
    return False


def is_uipi_blocked(_hwnd: Any) -> bool:
    return False


def get_screen_size() -> tuple[int, int]:
    return tuple(native("size"))


def get_cursor_pos() -> tuple[int, int]:
    return tuple(native("cursor"))


def focus_open_window(query: str, *, exact: bool = False) -> tuple[bool, str]:
    """Names always match exactly here. An app without a window counts as closed, so it gets reopened."""
    name = FAST_APP_MAP.get(query.strip().lower(), query.strip())
    if not native("focus", name=name, query=query.strip()):
        return False, f"未找到已打开窗口:{query}"
    for _ in range(20):
        app, window = native("front")
        if window:
            _expect(app)
            return True, name
        time.sleep(0.025)
    return False, f"{name} 没有打开的窗口"


class User32:
    """The few Win32 calls that shared code makes directly."""

    @staticmethod
    def GetForegroundWindow() -> int:
        return native("window")

    @staticmethod
    def GetWindowTextW(_hwnd: int, buffer: Any, size: int) -> None:
        buffer.value = get_window_context()["foreground_title"][:size - 1]

    @staticmethod
    def ShowWindow(_hwnd: int, command: int) -> None:
        if command not in (3, 6):
            raise ValueError("macOS 没有对应的还原窗口操作")
        _allow()
        native("window_op", op="maximize" if command == 3 else "minimize")
        _expect()

    @staticmethod
    def GetAsyncKeyState(vk: int) -> int:
        esc, left_option, right_option, d = native("keys")
        return 0x8000 * {0x1B: esc, 0x12: left_option or right_option, 0x44: d}[vk]


user32 = User32()


def _send_vk(vk: int, up: bool = False, text: str = "") -> None:
    if vk in MEDIA:
        if not up:
            _allow()
            native("media", key=MEDIA[vk])
        return
    if not up:
        _allow(keys=True)
    key = KEYCODES[vk]
    flags = getattr(_state, "flags", 0)
    mask = FLAGS.get(key, 0) if not text else 0
    flags = flags & ~mask if up else flags | mask
    if up:
        _state.flags = flags
    native("key", key=key, flags=flags, down=not up, text=text)
    _state.flags = flags
    # shortcut: a key can open a window or a suggestion list, so from here on only the app is compared.
    # Compare windows too once the front window can be told apart from its own popups.
    _state.window = None


def tap_vk(vk: int, repeat: int = 1) -> None:
    for _ in range(repeat):
        _send_vk(vk)
        _send_vk(vk, True)


def press_hotkey(keys: list[str]) -> None:
    names = tuple(k.lower().strip() for k in keys)
    if names in WINDOW_SHORTCUTS:
        _allow()
        native("window_op", op=WINDOW_SHORTCUTS[names])
        _expect()
        return
    if names == ("win", "tab"):
        startfile("Mission Control")
        return
    names = SHORTCUTS.get(names, names)
    if not names or not set(names) <= VK_MAP.keys():
        raise ValueError(f"快捷键无效：{'+'.join(names)}")
    codes = [VK_MAP["cmd" if k == "ctrl" and len(names) > 1 else k] for k in names]
    down = []
    try:
        for code in codes:
            _send_vk(code)
            down.append(code)
    finally:
        errors = []
        for code in reversed(down):
            try:
                _send_vk(code, True)
            except RuntimeError as exc:
                errors.append(str(exc))
        if errors:
            raise RuntimeError("未能释放快捷键：" + "、".join(errors))
    if names in (("cmd", "tab"), ("f11",)):
        _expect()  # These switch apps on purpose.


def type_unicode_direct(text: str, check: Callable[[], None] | None = None) -> None:
    for char in text:
        if check:
            check()
        _send_vk(0x41, text=char)
        _send_vk(0x41, True, text=char)
        time.sleep(0.006)


def _button(button: str, up: bool) -> None:
    if up:
        _state.held = ""  # Even if this fails, a later move must not become a drag.
        native("button", button=button, down=False, count=_press["count"])
        return
    _allow()
    # Quartz leaves counting clicks to the sender. Windows does it from time and place.
    now, spot = time.monotonic(), get_cursor_pos()
    again = (button, spot) == (_press["button"], _press["spot"]) and now - _press["at"] < 0.5
    count = _press["count"] + 1 if again else 1
    owner = native("owner", x=spot[0], y=spot[1])
    native("button", button=button, down=True, count=count)
    _press.update(button=button, spot=spot, at=now, count=count)
    _state.held = button
    _expect(owner or None)  # A click brings the app under it to the front.


def _send_mouse(flags: int, abs_x: int = 0, abs_y: int = 0, data: int = 0) -> None:
    _allow()
    held = getattr(_state, "held", "")
    if flags & 0x0800:  # MOUSEEVENTF_WHEEL
        scroll(ctypes.c_int32(data).value)
    elif flags & 0x8000:  # MOUSEEVENTF_ABSOLUTE
        w, h = get_screen_size()
        native("move", x=round(abs_x * (w - 1) / 65535), y=round(abs_y * (h - 1) / 65535), held=held)
    else:
        native("move", x=abs_x, y=abs_y, relative=True, held=held)


def move_cursor_smooth(tx: int, ty: int, steps: int = 5) -> None:
    x0, y0 = get_cursor_pos()
    for i in range(1, steps + 1):
        _allow()
        native("move", x=round(x0 + (tx - x0) * i / steps), y=round(y0 + (ty - y0) * i / steps))
        time.sleep(0.004)


def scroll(dy: int) -> None:
    native("scroll", dy=dy)


def grab(all_screens: bool = False) -> Image.Image:
    """ImageGrab.grab for the main display."""
    return Image.open(io.BytesIO(base64.b64decode(native("frame")))).convert("RGB")


class ScreenOCR:
    """WIN_OCR backed by Apple's Vision framework. Positions are screen points."""

    @staticmethod
    def _read(image: Image.Image) -> list[list[dict[str, Any]]]:
        buf = io.BytesIO()
        image.save(buf, format="JPEG", quality=90)
        return [line["words"] for line in native(
            "ocr", image=base64.b64encode(buf.getvalue()).decode("ascii"), lang="ja-JP" if LANG == "ja" else "zh-Hans")]

    @classmethod
    def _ensure_started(cls) -> None:
        cls._read(Image.new("RGB", (64, 64)))  # The first use on a Mac can take half a minute.

    @classmethod
    def find_text(cls, _image: Image.Image, query: str, *, occurrence: int = 1,
                  max_age_s: float = 0) -> tuple[int, int, str] | None:
        # Vision misses interface-sized text in a whole 1080p screen. Read overlapping quarters at full resolution.
        image = Image.open(io.BytesIO(base64.b64decode(native("frame", full=True)))).convert("RGB")
        w, h = get_screen_size()
        across, down = w / image.width, h / image.height
        exact, partial = [], []
        for left, top in ((0, 0), (0.45, 0), (0, 0.45), (0.45, 0.45)):
            _allow()
            x, y = round(left * image.width), round(top * image.height)
            part = image.crop((x, y, x + round(0.55 * image.width), y + round(0.55 * image.height)))
            for words in cls._read(part):
                line = [dict(words=[dict(t=word["t"], x=round((word["x"] + x) * across), y=round((word["y"] + y) * down),
                                         w=round(word["w"] * across), h=round(word["h"] * down)) for word in words])]
                n, last = 1, None
                while (hit := find_text_center(line, query, w, h, occurrence=n)) and hit != last:
                    # The quarters overlap, so the same text can be read more than once.
                    if not any(abs(hit[0] - x0) < 9 and abs(hit[1] - y0) < 9 for x0, y0, _ in exact + partial):
                        (exact if _norm_ocr_text(hit[2]) == _norm_ocr_text(query) else partial).append(hit)
                    n, last = n + 1, hit
        reading_order = lambda hit: (hit[1], hit[0])
        hits = sorted(exact, key=reading_order)
        if len(hits) < occurrence:
            hits += sorted(partial, key=reading_order)
        return hits[occurrence - 1] if len(hits) >= occurrence else None


class Encoder:
    """Produce one low-latency H.264 Annex B access unit per desktop frame."""

    def __init__(self) -> None:
        self.codec = av.CodecContext.create("libx264", "w")
        self.codec.width, self.codec.height = 1920, 1080
        self.codec.pix_fmt = "yuv420p"
        self.codec.time_base = Fraction(1, 2)
        self.codec.framerate = Fraction(2, 1)
        self.codec.options = {"preset": "ultrafast", "tune": "zerolatency", "crf": "22",
                              "x264-params": "repeat-headers=1:annexb=1:aud=1:keyint=8:bframes=0"}
        self.index = 0

    def encode(self, image: Image.Image) -> bytes:
        frame = av.VideoFrame.from_image(image)
        frame.pts = self.index
        self.index += 1
        packets = b"".join(bytes(pkt) for pkt in self.codec.encode(frame))
        if not packets.startswith(b"\0\0\0\1\x09"):
            raise RuntimeError("H.264 缺少 AUD 帧边界")
        return b"\x05" + packets


class MacSpeaker(QtCore.QObject):
    command = QtCore.pyqtSignal(str)
    error = QtCore.pyqtSignal(str)

    def __init__(self, on_state_cb: Callable[[bool], None]):
        super().__init__()
        self.changed = on_state_cb
        self.command.connect(self._play)
        self.timer = QtCore.QTimer(self)
        self.timer.timeout.connect(self._poll)

    def _play(self, text: str) -> None:
        if not text and not self.timer.isActive():
            return
        self.timer.stop()
        try:
            native("speak" if text else "silence", text=tr(text), lang="ja-JP" if LANG == "ja" else "zh-CN")
        except RuntimeError as exc:
            self.error.emit(f"语音播报失败：{exc}")
            self.changed(False)
            return
        self.changed(bool(text))
        if text:
            self.timer.start(120)

    def _poll(self) -> None:
        if not native("speaking"):
            self.timer.stop()
            self.changed(False)

    def speak(self, text: str) -> None:
        self.command.emit(text)

    def stop(self) -> None:
        self.command.emit("")
