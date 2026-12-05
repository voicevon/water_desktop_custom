from __future__ import annotations

import subprocess
import sys
from datetime import date
from pathlib import Path
from typing import Optional

from PySide6.QtCore import QPoint, Qt, QTimer
from PySide6.QtGui import QAction, QCloseEvent, QColor, QIcon, QPainter, QPen, QPixmap
from PySide6.QtWidgets import (
    QApplication,
    QLabel,
    QMainWindow,
    QMenu,
    QMessageBox,
    QSystemTrayIcon,
    QTabWidget,
    QWidget,
)

from ..autostart import RegistryBackend, is_autostart_enabled, set_autostart
from ..config import AppConfig, ConfigManager
from ..mqtt_worker import MqttWorker
from ..storage import FileStorage, LogRecord
from .history_tab import HistoryTab
from .monitor_tab import MonitorTab
from .settings_tab import SettingsTab


def create_app_icon() -> QIcon:
    """绘制内置矢量应用图标（水滴 + 监测波形），无需外部图标文件。"""
    pixmap = QPixmap(64, 64)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)

    painter.setBrush(QColor("#0f4c81"))
    painter.setPen(Qt.PenStyle.NoPen)
    painter.drawRoundedRect(4, 4, 56, 56, 14, 14)

    painter.setBrush(QColor("#38bdf8"))
    painter.drawEllipse(20, 14, 24, 24)

    pen = QPen(QColor("#ffffff"))
    pen.setWidth(4)
    pen.setCapStyle(Qt.PenCapStyle.RoundCap)
    pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
    painter.setPen(pen)
    painter.drawPolyline([
        QPoint(14, 45),
        QPoint(23, 45),
        QPoint(28, 35),
        QPoint(35, 50),
        QPoint(41, 41),
        QPoint(50, 41),
    ])
    painter.end()
    return QIcon(pixmap)


class MainWindow(QMainWindow):
    """客户版桌面主窗口：历史查询（默认首页）+ 只读实时看板 + 免密系统设置 + 系统托盘常驻。"""

    def __init__(
        self,
        config_manager: Optional[ConfigManager] = None,
        start_mqtt: bool = True,
        reg_backend: Optional[RegistryBackend] = None,
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self._config_manager = config_manager or ConfigManager()
        self._config: AppConfig = self._config_manager.load()
        self._data_dir: Path = self._config_manager.resolve_data_dir(self._config)
        self._storage = FileStorage(self._data_dir)
        self._reg_backend = reg_backend
        self._force_quit = False
        self._tray_notified_once = False

        self.setWindowTitle(f"污水采样历史记录终端 - {self._config.station_cn}")
        self.resize(1120, 740)
        self.setMinimumSize(920, 620)
        self._icon = create_app_icon()
        self.setWindowIcon(self._icon)

        # 三大页面 Tab
        self.tabs = QTabWidget(self)
        self.history_tab = HistoryTab(self._storage, self)
        self.monitor_tab = MonitorTab(
            f"{self._config.station_cn} ({self._config.station_en})",
            self,
        )
        self.settings_tab = SettingsTab(
            self._config,
            self._data_dir,
            autostart_checker=lambda: is_autostart_enabled(self._reg_backend),
            parent=self,
        )

        # 历史查询作为默认首页
        self.tabs.addTab(self.history_tab, "历史查询")
        self.tabs.addTab(self.monitor_tab, "实时看板（只读）")
        self.tabs.addTab(self.settings_tab, "系统设置")
        self.setCentralWidget(self.tabs)

        # 启动时加载已有最新一张照片到实时看板
        latest_photo = self._storage.get_latest_photo_path()
        if latest_photo is not None:
            self.monitor_tab.set_latest_photo(latest_photo, f"最近归档：{latest_photo.name}")

        # 状态栏
        self._build_status_bar()

        # 系统托盘
        self._tray: Optional[QSystemTrayIcon] = None
        self._setup_tray()

        # MQTT 后台采集器
        self.mqtt_worker = MqttWorker(self._config, self._storage, self)
        self.mqtt_worker.connection_changed.connect(self._on_mqtt_connection_changed)
        self.mqtt_worker.snapshot_updated.connect(self.monitor_tab.update_snapshot)
        self.mqtt_worker.relay_online_changed.connect(self.monitor_tab.set_relay_online)
        self.mqtt_worker.log_appended.connect(self._on_log_appended)
        self.mqtt_worker.photo_saved.connect(self._on_photo_saved)

        self.settings_tab.config_saved.connect(self._on_config_saved)

        # 定时刷新状态栏统计与磁盘剩余空间（60 秒一次）
        self._stats_timer = QTimer(self)
        self._stats_timer.setInterval(60_000)
        self._stats_timer.timeout.connect(self._refresh_status_bar_stats)
        self._stats_timer.start()
        self._refresh_status_bar_stats()

        if start_mqtt:
            self.mqtt_worker.start()

    def _build_status_bar(self) -> None:
        sb = self.statusBar()
        self.sb_mqtt_label = QLabel("MQTT: 待连接")
        self.sb_station_label = QLabel(f"站点: {self._config.station_cn} ({self._config.station_en})")
        self.sb_today_label = QLabel("今日记录: 0 条")
        self.sb_disk_label = QLabel("磁盘可用: -- GB")

        sb.addWidget(self.sb_mqtt_label)
        sb.addWidget(QLabel("  |  "))
        sb.addWidget(self.sb_station_label)
        sb.addPermanentWidget(self.sb_today_label)
        sb.addPermanentWidget(QLabel("  |  "))
        sb.addPermanentWidget(self.sb_disk_label)

    def _setup_tray(self) -> None:
        if not QSystemTrayIcon.isSystemTrayAvailable():
            return
        tray = QSystemTrayIcon(self._icon, self)
        tray.setToolTip(f"污水采样历史记录终端 ({self._config.station_cn})")

        menu = QMenu(self)
        act_show = QAction("打开主界面", self)
        act_open_data = QAction("打开数据文件夹", self)
        act_quit = QAction("退出程序", self)

        act_show.triggered.connect(self.bring_to_front)
        act_open_data.triggered.connect(self._open_data_folder)
        act_quit.triggered.connect(self.force_quit)

        menu.addAction(act_show)
        menu.addAction(act_open_data)
        menu.addSeparator()
        menu.addAction(act_quit)

        tray.setContextMenu(menu)
        tray.activated.connect(self._on_tray_activated)
        tray.show()
        self._tray = tray

    def _on_tray_activated(self, reason: QSystemTrayIcon.ActivationReason) -> None:
        if reason in (
            QSystemTrayIcon.ActivationReason.Trigger,
            QSystemTrayIcon.ActivationReason.DoubleClick,
        ):
            self.bring_to_front()

    def bring_to_front(self) -> None:
        self.showNormal()
        self.raise_()
        self.activateWindow()

    def _open_data_folder(self) -> None:
        self._data_dir.mkdir(parents=True, exist_ok=True)
        if sys.platform == "win32":
            subprocess.Popen(["explorer", str(self._data_dir)])
        else:
            subprocess.Popen(["xdg-open", str(self._data_dir)])

    def _on_mqtt_connection_changed(self, connected: bool, detail: str) -> None:
        self.monitor_tab.set_mqtt_status(connected, detail)
        if connected:
            self.sb_mqtt_label.setText(f"MQTT: 已连接 ({self._config.broker_host})")
            self.sb_mqtt_label.setStyleSheet("color: #15803d; font-weight: 600;")
        else:
            self.sb_mqtt_label.setText(f"MQTT: {detail}")
            self.sb_mqtt_label.setStyleSheet("color: #b45309; font-weight: 600;")

    def _on_log_appended(self, rec: LogRecord) -> None:
        self.history_tab.on_new_log_arrived(rec)
        self._refresh_status_bar_stats()

    def _on_photo_saved(self, abs_path_str: str, channel: int) -> None:
        p = Path(abs_path_str)
        self.monitor_tab.set_latest_photo(p, f"通道{channel} 最新抓拍：{p.name}")

    def _refresh_status_bar_stats(self) -> None:
        today_cnt = self._storage.count_logs_on_date(date.today())
        self.sb_today_label.setText(f"今日记录: {today_cnt} 条")

        free_gb = self._storage.get_disk_free_gb()
        self.sb_disk_label.setText(f"磁盘可用: {free_gb:.1f} GB")
        if 0 < free_gb < 2.0:
            self.sb_disk_label.setStyleSheet("color: #b45309; font-weight: 700;")
            self.sb_disk_label.setToolTip("磁盘剩余空间低于 2GB，请及时手动备份归档历史数据。")
        else:
            self.sb_disk_label.setStyleSheet("color: #334155;")
            self.sb_disk_label.setToolTip("历史日志与照片永久保留，不会自动删除。")

    def _on_config_saved(self, new_cfg: AppConfig) -> None:
        saved = self._config_manager.save(new_cfg)
        self._config = saved
        self._data_dir = self._config_manager.resolve_data_dir(saved)
        self._storage.set_data_dir(self._data_dir)

        try:
            set_autostart(
                enabled=saved.autostart,
                minimized=saved.start_minimized,
                reg_backend=self._reg_backend,
            )
        except Exception as exc:
            QMessageBox.warning(self, "自启设置提示", f"配置已保存，但更新开机自启失败：{exc}")

        self.setWindowTitle(f"污水采样历史记录终端 - {saved.station_cn}")
        self.sb_station_label.setText(f"站点: {saved.station_cn} ({saved.station_en})")
        self.monitor_tab.set_station_display(f"{saved.station_cn} ({saved.station_en})")
        if self._tray is not None:
            self._tray.setToolTip(f"污水采样历史记录终端 ({saved.station_cn})")

        self.settings_tab.load_config(saved, self._data_dir)
        self.history_tab.refresh_query()
        self._refresh_status_bar_stats()
        self.mqtt_worker.reload_config(saved)

    def force_quit(self) -> None:
        self._force_quit = True
        self._stats_timer.stop()
        self.mqtt_worker.stop()
        if self._tray is not None:
            self._tray.hide()
        app = QApplication.instance()
        if app is not None:
            app.quit()

    def closeEvent(self, event: QCloseEvent) -> None:
        if self._force_quit:
            event.accept()
            return

        if self._tray is not None and self._tray.isVisible():
            event.ignore()
            self.hide()
            if not self._tray_notified_once:
                self._tray_notified_once = True
                self._tray.showMessage(
                    "后台继续记录中",
                    "窗口已最小化到系统托盘，将继续 24 小时记录历史日志与现场照片。右键托盘图标可彻底退出。",
                    QSystemTrayIcon.MessageIcon.Information,
                    4000,
                )
        else:
            self.force_quit()
            event.accept()
