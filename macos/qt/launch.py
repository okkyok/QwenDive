"""Use the original Qt UI with either the configured WSS gateway or a local model."""
from __future__ import annotations

import os
from pathlib import Path
import ssl
import sys
import tempfile
import threading
from urllib.parse import urlsplit


def run(check: bool, model: bool) -> None:
    from PyQt5 import QtCore, QtGui, QtWidgets
    from client import qwendive_app as qt
    from client.config import LANG

    parser = qt.client_parser()
    parser.add_argument("--local", action="store_true", help="运行仓库内置网关与本地 llama.cpp")
    parser.add_argument("--self-test", action="store_true", help="用模拟画面、语音和键鼠验证 WSS")
    parser.add_argument("--model-test", action="store_true", help="自测并加载本机视觉模型")
    args = parser.parse_args()
    # Anyone who named a gateway, or has no local model, uses the upstream client as it is.
    named = "QWENDIVE_SERVER" in os.environ or any(a.startswith("--server") for a in sys.argv)
    external = not (args.local or check) and (named or not (os.environ.get("QWENDIVE_LLAMA") or os.environ.get("QWENDIVE_LOCAL_URL")))
    if args.models_dir:
        os.environ["QWENDIVE_MODELS_DIR"] = args.models_dir
    if args.max_lanes > 0:
        os.environ["QWENDIVE_MAX_LANES"] = str(args.max_lanes)
    if external:
        url = urlsplit(args.server)
        if (url.scheme != "wss" or not url.hostname or url.path.rstrip("/") != "/ws/skydive-native"
                or url.username or url.query or url.fragment):
            parser.error("请指定 wss://HOST:PORT/ws/skydive-native，令牌通过 QWENDIVE_TOKEN 指定")

    QtWidgets.QApplication.setAttribute(QtCore.Qt.AA_EnableHighDpiScaling, True)
    app = QtWidgets.QApplication(sys.argv[:1])
    app.setApplicationName("QwenDiveQt")
    app.setQuitOnLastWindowClosed(False)
    QtGui.QFont.insertSubstitution("Microsoft YaHei UI", "Hiragino Sans" if LANG == "ja" else "PingFang SC")
    QtGui.QFont.insertSubstitution("Consolas", "Menlo")
    app.setWindowIcon(qt.make_qwendive_tray_icon())
    overlay = qt.QwenDiveOverlay()
    gateway = None
    if external:
        worker = qt.QwenDiveWorker(args.server, args.token, overlay)
        if cert := os.environ.get("QWENDIVE_CA_CERT"):
            # The certificate that start_gateway.sh generates names no host, so trust that exact file instead.
            worker.local_ssl = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
            worker.local_ssl.check_hostname = False
            worker.local_ssl.load_verify_locations(cert)
    else:
        from macos.qt.local import LocalGateway
        gateway = LocalGateway()
        worker = qt.QwenDiveWorker(gateway.url, gateway.token, overlay)
        worker.local_ssl = gateway.ssl
        gateway.start()
    try:
        worker.speaker.error.connect(worker.sig_log)
        head = qt.QwenDiveHeadUnit(worker, overlay)
        if external:
            head.console.append_log(f"唤醒后向网关 {url.hostname} 发送屏幕、转写、控件和近期记忆摘要。")
            if worker.local_ssl is None:
                head.console.append_log("未校验网关证书，与 Windows 版相同。请只在可信网络使用，或设置 QWENDIVE_CA_CERT。")
        head.console.show()
        if check:
            from macos.qt.check import verify
            verify(app, head, model)
            return
        threading.Thread(target=qt.WIN_OCR._ensure_started, daemon=True).start()
        worker.start()
        app.aboutToQuit.connect(worker.shutdown)
        if args.wake:
            head.set_session_active(True)
        app.exec_()
    finally:
        if gateway:
            gateway.close()


def main() -> None:
    os.environ["NO_PROXY"] = os.environ["no_proxy"] = "*"
    root = Path(__file__).resolve().parents[2]
    if (root / "qt-deps/libQwenDiveNative.dylib").is_file():
        os.environ["QWENDIVE_NATIVE"] = str(root / "qt-deps/libQwenDiveNative.dylib")
    if (root / "runtime/llama-server").is_file():
        os.environ.setdefault("QWENDIVE_LLAMA", str(root / "runtime/llama-server"))
    # Build-time paths are private to the local .app. Never glob a user's model cache.
    paths = root / "runtime/model.paths"
    if paths.is_file():
        for name, value in zip(("QWENDIVE_MODEL", "QWENDIVE_MMPROJ"), paths.read_text().splitlines()):
            if not os.environ.get("QWENDIVE_SNAPSHOT"):
                os.environ.setdefault(name, value)
    if "--self-test" in sys.argv or "--model-test" in sys.argv:
        with tempfile.TemporaryDirectory(prefix="qd-test-") as home:
            os.environ["HOME"] = home
            os.environ["QT_QPA_PLATFORM"] = "offscreen"
            run(True, "--model-test" in sys.argv)
    else:
        run(False, False)


if __name__ == "__main__":
    main()
