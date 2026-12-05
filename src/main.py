from __future__ import annotations

import argparse
import sys
from pathlib import Path
from typing import Optional

from PySide6.QtCore import QObject
from PySide6.QtNetwork import QLocalServer, QLocalSocket
from PySide6.QtWidgets import QApplication

# 兼容 `python src\main.py`、PyInstaller 打包入口以及 `python -m src.main`
_SRC_DIR = Path(__file__).resolve().parent
_PROJECT_ROOT = _SRC_DIR.parent
if str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT))

from src.config import ConfigManager  # noqa: E402
from src.ui.main_window import MainWindow  # noqa: E402
from src.ui.styles import APP_STYLESHEET  # noqa: E402

SINGLE_INSTANCE_KEY = "water_desktop_custom_single_instance"


class SingleInstanceGuard(QObject):
    """基于 QLocalServer 的单实例防重开守卫：若已有实例则发送 SHOW 唤起旧窗口。"""

    def __init__(self, server_name: str = SINGLE_INSTANCE_KEY) -> None:
        super().__init__()
        self._server_name = server_name
        self._server: Optional[QLocalServer] = None

    def try_notify_existing(self, timeout_ms: int = 400) -> bool:
        socket = QLocalSocket(self)
        socket.connectToServer(self._server_name)
        if socket.waitForConnected(timeout_ms):
            socket.write(b"SHOW")
            socket.flush()
            socket.waitForBytesWritten(timeout_ms)
            socket.disconnectFromServer()
            return True
        return False

    def start_server(self, on_show_callback) -> bool:
        QLocalServer.removeServer(self._server_name)
        server = QLocalServer(self)
        if not server.listen(self._server_name):
            return False

        def _handle_new_connection() -> None:
            while server.hasPendingConnections():
                conn = server.nextPendingConnection()
                if conn is None:
                    continue
                if conn.waitForReadyRead(200):
                    data = bytes(conn.readAll()).decode("utf-8", errors="ignore")
                    if "SHOW" in data:
                        on_show_callback()
                else:
                    on_show_callback()
                conn.close()

        server.newConnection.connect(_handle_new_connection)
        self._server = server
        return True

    def close(self) -> None:
        if self._server is not None:
            self._server.close()
            self._server = None


def parse_args(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="污水采样历史记录桌面终端")
    parser.add_argument(
        "--minimized",
        action="store_true",
        help="启动后直接最小化隐藏到系统托盘（常用于开机自启）",
    )
    return parser.parse_args(argv)


def main(argv: Optional[list[str]] = None) -> int:
    args = parse_args(sys.argv[1:] if argv is None else argv)

    app = QApplication(sys.argv)
    app.setApplicationName("WaterDesktopCustom")
    app.setQuitOnLastWindowClosed(False)
    app.setStyleSheet(APP_STYLESHEET)

    guard = SingleInstanceGuard()
    if guard.try_notify_existing():
        return 0

    cfg_mgr = ConfigManager()
    cfg = cfg_mgr.load()

    window = MainWindow(config_manager=cfg_mgr, start_mqtt=True)
    guard.start_server(window.bring_to_front)
    app.aboutToQuit.connect(guard.close)

    start_hidden = args.minimized or cfg.start_minimized
    if not start_hidden:
        window.show()

    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
