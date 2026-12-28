"""Dynamic Windows Power-User Skill Playbooks for open-weight VLMs.

Injects compact (80-160 token), context-matched Windows expert operational guidance
into the dynamic per-step user prompt — keeping the static System Prompt untouched
so vLLM GPU Prefix Cache stays 100% hot while teaching an unmodified open-weight VLM
how Windows power users operate browsers, Explorer, IDEs, Settings, and visual-only apps.
"""
from __future__ import annotations

import re
from typing import Any

_BROWSER_RE = re.compile(r"\b(?:msedge|chrome|firefox|brave|opera|vivaldi|browser)\.exe\b|edge|chrome|firefox", re.I)
_EXPLORER_RE = re.compile(r"\bexplorer\.exe\b|文件资源管理器|此电脑|desktop", re.I)
_IDE_RE = re.compile(r"\b(?:code|cursor|antigravity|pycharm|idea64|devenv|windowsterminal|powershell|cmd)\.exe\b|visual studio|vscode", re.I)
_OFFICE_RE = re.compile(r"\b(?:winword|excel|powerpnt|wps|et|wpp|onenote|notion|obsidian)\.exe\b", re.I)
_SETTINGS_INTENT_RE = re.compile(
    r"设置|蓝牙|wi-?fi|无线网|网络|代理|音量|声音|亮度|显示|分辨率|存储|电源|壁纸|默认应用|开机启动|更新|剪贴板|复制|粘贴",
    re.I,
)
_WINDOW_INTENT_RE = re.compile(
    r"最大化|最小化|还原|关闭(?:窗口|这个|当前)(?!标签)|分屏|左半屏|右半屏|切回|切换窗口|返回桌面|显示桌面|全屏",
    re.I,
)


def classify_windows_domain(ctx: dict[str, Any] | None, user_text: str = "") -> list[str]:
    """Return ordered list of active Windows skill domains (at most 2) for the current turn."""
    ctx = ctx or {}
    fg = str(ctx.get("foreground_title") or "")
    uia = ctx.get("uia") or []
    ocr = ctx.get("ocr") or []
    domains: list[str] = []

    if ctx.get("uipi_blocked"):
        domains.append("uipi_elevated")

    if _BROWSER_RE.search(fg):
        domains.append("browser")
    elif _EXPLORER_RE.search(fg):
        domains.append("explorer")
    elif _IDE_RE.search(fg):
        domains.append("ide_terminal")
    elif _OFFICE_RE.search(fg):
        domains.append("office_doc")
    elif not uia and (fg or ocr):
        domains.append("visual_only")

    if _SETTINGS_INTENT_RE.search(user_text) and "system_settings" not in domains:
        domains.append("system_settings")
    elif _WINDOW_INTENT_RE.search(user_text) and "window_mgmt" not in domains:
        domains.append("window_mgmt")

    return domains[:2]


_SKILL_PLAYBOOKS: dict[str, str] = {
    "uipi_elevated": (
        "[WIN_SKILL:UIPI] 当前前台窗口以管理员权限运行而客户端为普通权限，Windows会拦截点击/按键；"
        "请直接提醒用户在托盘菜单点「以管理员身份重启」，不要重复无效点击。"
    ),
    "browser": (
        "[WIN_SKILL:BROWSER] 优先使用语义原语 `browser_op`（goto/new_tab/close_tab/next_tab/prev_tab/switch_tab/back/refresh/find），"
        "少去瞄准浏览器顶部小图标；站内搜索可直接用当前页搜索框或直达搜索 URL，关闭当前页用 `browser_op(close_tab)`；"
        "若网页富文本/评论框普通 `type` 未输上，可点击输入框后用 `system_op(clipboard_paste, value=文本)` 稳定粘贴。"
    ),
    "explorer": (
        "[WIN_SKILL:EXPLORER] 打开已知路径优先用 `system_op(explorer_path, value=路径)`；"
        "在资源管理器内可用 `Alt+D` 聚焦地址栏、`F2` 重命名、`Ctrl+Shift+N` 新建文件夹、`Ctrl+C/V` 复制粘贴。"
    ),
    "ide_terminal": (
        "[WIN_SKILL:IDE] 编辑器/终端内优先用快捷键与语义原语：`Ctrl+P` 快速打开文件、`Ctrl+Shift+P` 命令面板、"
        "`Ctrl+F` 搜索、`Ctrl+S` 保存；长文本输入优先 `system_op(clipboard_paste, value=...)`。"
    ),
    "office_doc": (
        "[WIN_SKILL:OFFICE] 文档/表格编辑优先使用 `Ctrl+S` 保存、`Ctrl+F` 查找、`Ctrl+Z` 撤销；"
        "大段文字粘贴优先 `system_op(clipboard_paste, value=...)` 避免逐字输入漏字。"
    ),
    "visual_only": (
        "[WIN_SKILL:VISUAL_UI] 当前窗口无 UIA 控件树（如游戏平台/Qt/Canvas/Electron），"
        "若目标按钮有可见中英文文字，**强烈优先**用 `{\"act\":\"click_text\",\"text\":\"按钮文字\"}` 走端侧原生 OCR 精准点击（也可参考 `OCR` 锚点坐标），"
        "避免手算坐标点歪！"
    ),
    "system_settings": (
        "[WIN_SKILL:SYSTEM] 调系统设置/蓝牙/Wi-Fi/显示/声音/存储/剪贴板/音量，优先直接用 `system_op` "
        "（settings/volume_up/volume_down/volume_mute/clipboard_copy/clipboard_paste/clipboard_read），比翻菜单更快更准。"
    ),
    "window_mgmt": (
        "[WIN_SKILL:WINDOW] 最大化/最小化/分屏/关闭窗口/返回桌面优先用 `window_op` "
        "（maximize/minimize/restore/close/snap_left/snap_right/switch_prev/show_desktop），不要去瞄准右上角小按钮。"
    ),
}


_MAC_PLAYBOOK = (
    "[MAC_SKILL] 用户的电脑是 macOS，不是 Windows。WINS 只列已打开的应用名，不在其中不代表未安装，不要声称未安装。片假名应用名对应英文名（スラック=Slack）。open_app/focus_window 用 Mac 应用名"
    "（Safari、Finder、Notes、Calculator、System Settings）。快捷键写 cmd/option/control/shift，没有 Win 键、开始菜单和 .exe。"
    "browser_op 的 op 只能是 goto/new_tab/close_tab/reopen_tab/next_tab/prev_tab/switch_tab/back/forward/refresh/find，"
    "打开网址或网页搜索用 goto 并填写 url。click_text、system_op(settings/clipboard/volume) 可用；explorer_path 用 Mac 路径，在 Finder 中打开。"
    "window_op 可用 maximize/minimize/close/snap_left/snap_right。bg_subtask 只允许 sw_vers、uname -m、df -h、uptime。"
)


def build_windows_skill_hint(ctx: dict[str, Any] | None, user_text: str = "") -> str:
    """Return compact dynamic Windows expert skill hint string for the current step (or '')."""
    if (ctx or {}).get("platform") == "macOS":
        return _MAC_PLAYBOOK
    domains = classify_windows_domain(ctx, user_text)
    if not domains:
        return ""
    return " ".join(_SKILL_PLAYBOOKS[d] for d in domains if d in _SKILL_PLAYBOOKS)
