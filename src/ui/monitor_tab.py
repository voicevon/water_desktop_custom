from __future__ import annotations

from pathlib import Path
from typing import Dict, Optional

from PySide6.QtCore import Qt
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import (
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QProgressBar,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from ..protocol import ChannelSnapshot, SystemSnapshot, channel_display_name
from .photo_dialog import PhotoPreviewDialog


def _badge_style(bg: str, fg: str) -> str:
    return (
        f"background-color: {bg}; color: {fg}; border-radius: 5px; "
        f"padding: 3px 9px; font-weight: 600; font-size: 12px;"
    )


class ChannelCard(QFrame):
    """只读药液通道状态卡片。"""

    def __init__(self, channel_id: int, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.channel_id = channel_id
        self.setObjectName("Card")
        self._build_ui()

    def _build_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 14, 16, 14)
        layout.setSpacing(10)

        top = QHBoxLayout()
        title = QLabel(f"通道 {self.channel_id} · {channel_display_name(self.channel_id)}")
        title.setStyleSheet("font-size: 16px; font-weight: 700; color: #0f172a;")
        top.addWidget(title)
        top.addStretch(1)

        self.water_badge = QLabel("未知")
        self.water_badge.setStyleSheet(_badge_style("#e2e8f0", "#475569"))
        top.addWidget(self.water_badge)
        layout.addLayout(top)

        self.stage_label = QLabel("当前阶段：空闲等待 (1/10)")
        self.stage_label.setStyleSheet("font-size: 13px; font-weight: 600; color: #334155;")
        layout.addWidget(self.stage_label)

        self.progress = QProgressBar()
        self.progress.setRange(1, 10)
        self.progress.setValue(1)
        self.progress.setFormat("阶段 %v / 10")
        layout.addWidget(self.progress)

        meta = QHBoxLayout()
        self.pump_label = QLabel("水泵状态：停止")
        self.pump_label.setStyleSheet(_badge_style("#f1f5f9", "#475569"))
        self.count_label = QLabel("累计采样：0 次")
        self.count_label.setStyleSheet("color: #475569; font-weight: 500;")
        meta.addWidget(self.pump_label)
        meta.addStretch(1)
        meta.addWidget(self.count_label)
        layout.addLayout(meta)

    def update_channel(self, ch: ChannelSnapshot) -> None:
        if ch.detected:
            self.water_badge.setText("有液")
            self.water_badge.setStyleSheet(_badge_style("#dbeafe", "#1d4ed8"))
        else:
            self.water_badge.setText("无水")
            self.water_badge.setStyleSheet(_badge_style("#f1f5f9", "#64748b"))

        self.stage_label.setText(f"当前阶段：{ch.remark} ({ch.stage}/10)")
        self.progress.setValue(max(1, min(10, ch.stage)))

        if ch.pump_on:
            self.pump_label.setText("水泵状态：运行中")
            self.pump_label.setStyleSheet(_badge_style("#dcfce7", "#15803d"))
        else:
            self.pump_label.setText("水泵状态：停止")
            self.pump_label.setStyleSheet(_badge_style("#f1f5f9", "#475569"))

        self.count_label.setText(f"累计采样：{ch.on_count} 次")


class MonitorTab(QWidget):
    """
    只读实时看板：
    - 顶部展示站点、MQTT、水泵控制在线、水位传感器及 5V 供电状态
    - 中部展示 3 路药液状态卡片
    - 下部展示最新一张水泵控制触发抓拍快照（纯只读，无控制下发按钮）
    """

    def __init__(self, station_display: str, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self._latest_photo_path: Optional[Path] = None
        self._cards: Dict[int, ChannelCard] = {}
        self._build_ui(station_display)

    def _build_ui(self, station_display: str) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(14, 14, 14, 14)
        root.setSpacing(12)

        # 顶部设备健康状态条
        status_card = QFrame()
        status_card.setObjectName("Card")
        st_layout = QHBoxLayout(status_card)
        st_layout.setContentsMargins(16, 12, 16, 12)
        st_layout.setSpacing(12)

        self.station_label = QLabel(f"站点：{station_display}")
        self.station_label.setStyleSheet("font-size: 15px; font-weight: 700; color: #0f4c81;")
        st_layout.addWidget(self.station_label)

        st_layout.addStretch(1)

        self.mqtt_badge = QLabel("MQTT: 未连接")
        self.mqtt_badge.setStyleSheet(_badge_style("#fef3c7", "#b45309"))
        self.relay_badge = QLabel("水泵控制: 等待心跳")
        self.relay_badge.setStyleSheet(_badge_style("#f1f5f9", "#475569"))
        self.ble_badge = QLabel("水位传感器: 未知")
        self.ble_badge.setStyleSheet(_badge_style("#f1f5f9", "#475569"))
        self.v5_badge = QLabel("5V 电源: --")
        self.v5_badge.setStyleSheet(_badge_style("#f1f5f9", "#475569"))

        st_layout.addWidget(self.mqtt_badge)
        st_layout.addWidget(self.relay_badge)
        st_layout.addWidget(self.ble_badge)
        st_layout.addWidget(self.v5_badge)
        root.addWidget(status_card)

        # 三路管道状态卡片
        grid = QGridLayout()
        grid.setSpacing(12)
        for idx, ch_id in enumerate((1, 2, 3)):
            card = ChannelCard(ch_id, self)
            self._cards[ch_id] = card
            grid.addWidget(card, 0, idx)
        root.addLayout(grid)

        # 最新水泵控制触发快照
        photo_card = QFrame()
        photo_card.setObjectName("Card")
        p_layout = QVBoxLayout(photo_card)
        p_layout.setContentsMargins(16, 12, 16, 12)
        p_layout.setSpacing(8)

        p_head = QHBoxLayout()
        p_title = QLabel("最新现场快照（仅记录水泵控制触发抓拍）")
        p_title.setStyleSheet("font-size: 14px; font-weight: 700; color: #0f172a;")
        self.photo_meta_label = QLabel("暂无抓拍记录")
        self.photo_meta_label.setStyleSheet("color: #64748b;")
        self.btn_zoom_photo = QPushButton("放大查看")
        self.btn_zoom_photo.setEnabled(False)
        self.btn_zoom_photo.clicked.connect(self._open_latest_photo)

        p_head.addWidget(p_title)
        p_head.addStretch(1)
        p_head.addWidget(self.photo_meta_label)
        p_head.addWidget(self.btn_zoom_photo)
        p_layout.addLayout(p_head)

        self.photo_label = QLabel("等待水泵控制触发拍照...")
        self.photo_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.photo_label.setMinimumHeight(240)
        self.photo_label.setStyleSheet(
            "background-color: #f8fafc; border: 1px dashed #cbd5e1; "
            "border-radius: 8px; color: #64748b;"
        )
        p_layout.addWidget(self.photo_label, 1)
        root.addWidget(photo_card, 1)

    def set_station_display(self, text: str) -> None:
        self.station_label.setText(f"站点：{text}")

    def set_mqtt_status(self, connected: bool, detail: str) -> None:
        if connected:
            self.mqtt_badge.setText("MQTT: 已连接")
            self.mqtt_badge.setStyleSheet(_badge_style("#dcfce7", "#15803d"))
        else:
            self.mqtt_badge.setText("MQTT: 未连接")
            self.mqtt_badge.setStyleSheet(_badge_style("#fef3c7", "#b45309"))
        self.mqtt_badge.setToolTip(detail)

    def set_relay_online(self, online: bool) -> None:
        if online:
            self.relay_badge.setText("水泵控制: 在线")
            self.relay_badge.setStyleSheet(_badge_style("#dcfce7", "#15803d"))
        else:
            self.relay_badge.setText("水泵控制: 离线")
            self.relay_badge.setStyleSheet(_badge_style("#fee2e2", "#b91c1c"))

    def update_snapshot(self, snapshot: SystemSnapshot) -> None:
        self.set_relay_online(True)
        if snapshot.ble_connected:
            self.ble_badge.setText("水位传感器: 已连接")
            self.ble_badge.setStyleSheet(_badge_style("#dcfce7", "#15803d"))
        else:
            self.ble_badge.setText("水位传感器: 断开")
            self.ble_badge.setStyleSheet(_badge_style("#fee2e2", "#b91c1c"))

        if snapshot.bus_v5_ok:
            self.v5_badge.setText(f"5V 电源: {snapshot.bus_v5:.2f}V 正常")
            self.v5_badge.setStyleSheet(_badge_style("#dcfce7", "#15803d"))
        else:
            self.v5_badge.setText(f"5V 电源: {snapshot.bus_v5:.2f}V 异常")
            self.v5_badge.setStyleSheet(_badge_style("#fee2e2", "#b91c1c"))

        for ch_id, card in self._cards.items():
            ch = snapshot.channels.get(ch_id)
            if ch is not None:
                card.update_channel(ch)

    def set_latest_photo(self, photo_path: Optional[Path], note: str = "") -> None:
        if photo_path is None or not photo_path.is_file():
            return
        self._latest_photo_path = photo_path
        pix = QPixmap(str(photo_path))
        if pix.isNull():
            return
        scaled = pix.scaled(640, 320, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)
        self.photo_label.setPixmap(scaled)
        self.photo_meta_label.setText(note or photo_path.name)
        self.btn_zoom_photo.setEnabled(True)

    def _open_latest_photo(self) -> None:
        if self._latest_photo_path and self._latest_photo_path.is_file():
            dlg = PhotoPreviewDialog(self._latest_photo_path, title="最新现场快照", parent=self)
            dlg.exec()
