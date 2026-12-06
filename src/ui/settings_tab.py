from __future__ import annotations

import subprocess
import sys
from pathlib import Path
from typing import Callable, Optional

from PySide6.QtCore import Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QFileDialog,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from ..config import AppConfig


class SettingsTab(QWidget):
    """系统设置页（免密，方便现场调试与长期运维）。"""

    config_saved = Signal(object)  # AppConfig

    def __init__(
        self,
        config: AppConfig,
        resolved_data_dir: Path,
        autostart_checker: Optional[Callable[[], bool]] = None,
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self._resolved_data_dir = resolved_data_dir
        self._autostart_checker = autostart_checker
        self._build_ui()
        self.load_config(config, resolved_data_dir)

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(18, 16, 18, 16)
        root.setSpacing(12)

        # 站点配置
        station_group = QGroupBox("站点配置（单站点模式）")
        st_form = QFormLayout(station_group)
        st_form.setSpacing(10)
        self.station_cn_edit = QLineEdit()
        self.station_en_edit = QLineEdit()
        self.station_en_edit.setPlaceholderText("例如：home 或 dongzhan（须与水泵控制配置一致）")
        st_form.addRow("站点中文名称：", self.station_cn_edit)
        st_form.addRow("站点英文标识：", self.station_en_edit)
        root.addWidget(station_group)

        # MQTT 配置
        mqtt_group = QGroupBox("MQTT 服务器配置")
        mq_form = QFormLayout(mqtt_group)
        mq_form.setSpacing(10)
        self.broker_host_edit = QLineEdit()
        self.broker_port_spin = QSpinBox()
        self.broker_port_spin.setRange(1, 65535)
        self.username_edit = QLineEdit()

        pw_row = QHBoxLayout()
        self.password_edit = QLineEdit()
        self.password_edit.setEchoMode(QLineEdit.EchoMode.Password)
        self.btn_toggle_pw = QPushButton("显示")
        self.btn_toggle_pw.setCheckable(True)
        self.btn_toggle_pw.toggled.connect(self._toggle_password_echo)
        pw_row.addWidget(self.password_edit, 1)
        pw_row.addWidget(self.btn_toggle_pw)

        self.window_sec_spin = QSpinBox()
        self.window_sec_spin.setRange(5, 300)
        self.window_sec_spin.setSuffix(" 秒")

        mq_form.addRow("Broker 地址：", self.broker_host_edit)
        mq_form.addRow("Broker 端口：", self.broker_port_spin)
        mq_form.addRow("用户名：", self.username_edit)
        mq_form.addRow("密码：", pw_row)
        mq_form.addRow("水泵控制抓拍接收窗口：", self.window_sec_spin)
        root.addWidget(mqtt_group)

        # 数据存储配置
        storage_group = QGroupBox("数据文件存储（纯目录模式 · 永久保留不自动删除）")
        sg_layout = QVBoxLayout(storage_group)
        sg_layout.setSpacing(8)

        dir_row = QHBoxLayout()
        self.data_dir_edit = QLineEdit()
        self.data_dir_edit.setPlaceholderText("留空则使用程序同级 data 目录")
        btn_browse = QPushButton("选择目录...")
        btn_open_dir = QPushButton("打开数据文件夹")
        btn_browse.clicked.connect(self._browse_data_dir)
        btn_open_dir.clicked.connect(self._open_data_dir)
        dir_row.addWidget(self.data_dir_edit, 1)
        dir_row.addWidget(btn_browse)
        dir_row.addWidget(btn_open_dir)
        sg_layout.addLayout(dir_row)

        self.effective_dir_label = QLabel()
        self.effective_dir_label.setStyleSheet("color: #475569; font-size: 12px;")
        self.effective_dir_label.setWordWrap(True)
        sg_layout.addWidget(self.effective_dir_label)

        notice = QLabel("说明：日志按月/日保存于 logs/YYYY-MM/log_YYYYMMDD.jsonl，仅水泵控制触发的照片保存于 photos/YYYY-MM/；本程序绝不自动删除任何历史记录。")
        notice.setStyleSheet("color: #0f766e; font-size: 12px;")
        notice.setWordWrap(True)
        sg_layout.addWidget(notice)
        root.addWidget(storage_group)

        # 24/7 常驻运行配置
        daemon_group = QGroupBox("24 小时无人值守常驻")
        dm_layout = QVBoxLayout(daemon_group)
        dm_layout.setSpacing(6)
        self.autostart_chk = QCheckBox("Windows 开机自动启动（写入当前用户启动项）")
        self.minimized_chk = QCheckBox("启动时静默最小化到系统托盘")
        dm_layout.addWidget(self.autostart_chk)
        dm_layout.addWidget(self.minimized_chk)
        root.addWidget(daemon_group)

        # 底部操作按钮
        actions = QHBoxLayout()
        actions.addStretch(1)
        self.btn_save = QPushButton("保存并应用设置")
        self.btn_save.setObjectName("PrimaryButton")
        self.btn_save.clicked.connect(self._on_save_clicked)
        actions.addWidget(self.btn_save)
        root.addLayout(actions)
        root.addStretch(1)

    def _toggle_password_echo(self, checked: bool) -> None:
        self.password_edit.setEchoMode(
            QLineEdit.EchoMode.Normal if checked else QLineEdit.EchoMode.Password
        )
        self.btn_toggle_pw.setText("隐藏" if checked else "显示")

    def load_config(self, cfg: AppConfig, resolved_data_dir: Path) -> None:
        self._resolved_data_dir = resolved_data_dir
        self.station_cn_edit.setText(cfg.station_cn)
        self.station_en_edit.setText(cfg.station_en)
        self.broker_host_edit.setText(cfg.broker_host)
        self.broker_port_spin.setValue(cfg.broker_port)
        self.username_edit.setText(cfg.username)
        self.password_edit.setText(cfg.password)
        self.window_sec_spin.setValue(cfg.photo_window_sec)
        self.data_dir_edit.setText(cfg.data_dir)
        self.effective_dir_label.setText(f"当前生效数据目录：{resolved_data_dir}")

        autostart_val = cfg.autostart
        if self._autostart_checker is not None:
            try:
                autostart_val = self._autostart_checker()
            except Exception:
                pass
        self.autostart_chk.setChecked(autostart_val)
        self.minimized_chk.setChecked(cfg.start_minimized)

    def build_config_from_inputs(self) -> AppConfig:
        return AppConfig(
            station_en=self.station_en_edit.text().strip(),
            station_cn=self.station_cn_edit.text().strip(),
            broker_host=self.broker_host_edit.text().strip(),
            broker_port=self.broker_port_spin.value(),
            username=self.username_edit.text().strip(),
            password=self.password_edit.text(),
            data_dir=self.data_dir_edit.text().strip(),
            autostart=self.autostart_chk.isChecked(),
            start_minimized=self.minimized_chk.isChecked(),
            photo_window_sec=self.window_sec_spin.value(),
        ).normalized()

    def _browse_data_dir(self) -> None:
        chosen = QFileDialog.getExistingDirectory(
            self,
            "选择历史日志与照片数据根目录",
            str(self._resolved_data_dir),
        )
        if chosen:
            self.data_dir_edit.setText(chosen)

    def _open_data_dir(self) -> None:
        target = self._resolved_data_dir
        target.mkdir(parents=True, exist_ok=True)
        if sys.platform == "win32":
            subprocess.Popen(["explorer", str(target)])
        else:
            subprocess.Popen(["xdg-open", str(target)])

    def _on_save_clicked(self) -> None:
        cfg = self.build_config_from_inputs()
        self.config_saved.emit(cfg)
        QMessageBox.information(self, "设置已保存", "配置已保存并立即生效。")
