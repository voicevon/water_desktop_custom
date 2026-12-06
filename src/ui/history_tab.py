from __future__ import annotations

from datetime import date, timedelta
from pathlib import Path
from typing import List, Optional

from PySide6.QtCore import QDate, QSize, Qt, QTimer
from PySide6.QtGui import QColor, QIcon, QPixmap
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QComboBox,
    QDateEdit,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from ..protocol import channel_display_name
from ..storage import FileStorage, LogRecord
from .photo_dialog import PhotoPreviewDialog


class HistoryTab(QWidget):
    """
    核心功能页 — 历史日志与水泵控制触发照片查询：
    - 快捷日期（今天 / 近 7 天 / 本月）+ 自定义起止日期范围
    - 通道筛选、仅看含图、关键词防抖搜索
    - 纯时间线流水列表，缩略图点击弹窗大图预览
    - 一键导出筛选结果为 Excel UTF-8-BOM CSV
    """

    def __init__(self, storage: FileStorage, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self._storage = storage
        self._current_records: List[LogRecord] = []

        self._search_timer = QTimer(self)
        self._search_timer.setSingleShot(True)
        self._search_timer.setInterval(200)
        self._search_timer.timeout.connect(self.refresh_query)

        self._build_ui()
        self.set_quick_today(refresh=True)

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(14, 14, 14, 14)
        root.setSpacing(10)

        # 顶部筛选栏
        filter_bar = QFrame()
        filter_bar.setObjectName("FilterBar")
        fb_layout = QVBoxLayout(filter_bar)
        fb_layout.setContentsMargins(12, 10, 12, 10)
        fb_layout.setSpacing(8)

        row1 = QHBoxLayout()
        row1.setSpacing(8)

        btn_today = QPushButton("今天")
        btn_7d = QPushButton("近 7 天")
        btn_month = QPushButton("本月")
        btn_today.clicked.connect(lambda: self.set_quick_today(refresh=True))
        btn_7d.clicked.connect(lambda: self.set_quick_last_7_days(refresh=True))
        btn_month.clicked.connect(lambda: self.set_quick_this_month(refresh=True))

        row1.addWidget(QLabel("快捷范围："))
        row1.addWidget(btn_today)
        row1.addWidget(btn_7d)
        row1.addWidget(btn_month)
        row1.addSpacing(10)

        row1.addWidget(QLabel("开始日期："))
        self.start_date_edit = QDateEdit()
        self.start_date_edit.setCalendarPopup(True)
        self.start_date_edit.setDisplayFormat("yyyy-MM-dd")
        self.start_date_edit.dateChanged.connect(lambda _: self.refresh_query())
        row1.addWidget(self.start_date_edit)

        row1.addWidget(QLabel("结束日期："))
        self.end_date_edit = QDateEdit()
        self.end_date_edit.setCalendarPopup(True)
        self.end_date_edit.setDisplayFormat("yyyy-MM-dd")
        self.end_date_edit.dateChanged.connect(lambda _: self.refresh_query())
        row1.addWidget(self.end_date_edit)

        row1.addStretch(1)
        self.count_label = QLabel("共 0 条记录")
        self.count_label.setStyleSheet("color: #475569; font-weight: 600;")
        row1.addWidget(self.count_label)
        fb_layout.addLayout(row1)

        row2 = QHBoxLayout()
        row2.setSpacing(8)

        row2.addWidget(QLabel("通道："))
        self.channel_combo = QComboBox()
        self.channel_combo.addItem("全部通道", None)
        self.channel_combo.addItem("通道 1（次氯酸钠）", 1)
        self.channel_combo.addItem("通道 2（碳源）", 2)
        self.channel_combo.addItem("通道 3（铁盐）", 3)
        self.channel_combo.addItem("系统事件", 0)
        self.channel_combo.currentIndexChanged.connect(lambda _: self.refresh_query())
        row2.addWidget(self.channel_combo)

        self.only_photo_chk = QCheckBox("仅看含照片")
        self.only_photo_chk.stateChanged.connect(lambda _: self.refresh_query())
        row2.addWidget(self.only_photo_chk)

        self.keyword_input = QLineEdit()
        self.keyword_input.setPlaceholderText("输入关键字搜索（如：取头样、排空、有液、水泵、照片、离线）...")
        self.keyword_input.setClearButtonEnabled(True)
        self.keyword_input.textChanged.connect(lambda _: self._search_timer.start())
        row2.addWidget(self.keyword_input, 1)

        self.btn_query = QPushButton("查询刷新")
        self.btn_query.setObjectName("PrimaryButton")
        self.btn_query.clicked.connect(self.refresh_query)
        row2.addWidget(self.btn_query)

        self.btn_export = QPushButton("导出 CSV")
        self.btn_export.setObjectName("SuccessButton")
        self.btn_export.clicked.connect(self.export_current_csv)
        row2.addWidget(self.btn_export)

        fb_layout.addLayout(row2)
        root.addWidget(filter_bar)

        # 纯时间线流水表格
        self.table = QTableWidget(0, 5)
        self.table.setHorizontalHeaderLabels(["日期时间", "通道", "级别", "日志内容", "现场照片"])
        self.table.setAlternatingRowColors(True)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.verticalHeader().setVisible(False)
        self.table.setIconSize(QSize(72, 54))

        header = self.table.horizontalHeader()
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(3, QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(4, QHeaderView.ResizeMode.Fixed)
        self.table.setColumnWidth(4, 130)

        self.table.cellDoubleClicked.connect(self._on_row_double_clicked)
        root.addWidget(self.table, 1)

    def _to_qdate(self, d: date) -> QDate:
        return QDate(d.year, d.month, d.day)

    def _from_qdate(self, qd: QDate) -> date:
        return date(qd.year(), qd.month(), qd.day())

    def set_quick_today(self, refresh: bool = True) -> None:
        today = date.today()
        self.start_date_edit.blockSignals(True)
        self.end_date_edit.blockSignals(True)
        self.start_date_edit.setDate(self._to_qdate(today))
        self.end_date_edit.setDate(self._to_qdate(today))
        self.start_date_edit.blockSignals(False)
        self.end_date_edit.blockSignals(False)
        if refresh:
            self.refresh_query()

    def set_quick_last_7_days(self, refresh: bool = True) -> None:
        today = date.today()
        start = today - timedelta(days=6)
        self.start_date_edit.blockSignals(True)
        self.end_date_edit.blockSignals(True)
        self.start_date_edit.setDate(self._to_qdate(start))
        self.end_date_edit.setDate(self._to_qdate(today))
        self.start_date_edit.blockSignals(False)
        self.end_date_edit.blockSignals(False)
        if refresh:
            self.refresh_query()

    def set_quick_this_month(self, refresh: bool = True) -> None:
        today = date.today()
        start = today.replace(day=1)
        self.start_date_edit.blockSignals(True)
        self.end_date_edit.blockSignals(True)
        self.start_date_edit.setDate(self._to_qdate(start))
        self.end_date_edit.setDate(self._to_qdate(today))
        self.start_date_edit.blockSignals(False)
        self.end_date_edit.blockSignals(False)
        if refresh:
            self.refresh_query()

    def _matches_current_filter(self, rec: LogRecord) -> bool:
        try:
            rec_day = date.fromisoformat(rec.date)
        except ValueError:
            return False
        s_day = self._from_qdate(self.start_date_edit.date())
        e_day = self._from_qdate(self.end_date_edit.date())
        if not (s_day <= rec_day <= e_day):
            return False

        ch_filter = self.channel_combo.currentData()
        if ch_filter is not None and rec.channel != ch_filter:
            return False

        if self.only_photo_chk.isChecked() and not rec.image_path:
            return False

        kw = self.keyword_input.text().strip().lower()
        if kw:
            ch_name = channel_display_name(rec.channel).lower()
            haystack = f"{rec.message.lower()} {ch_name} ch{rec.channel}"
            if kw not in haystack:
                return False
        return True

    def on_new_log_arrived(self, rec: LogRecord) -> None:
        """后台新增日志时，仅当筛选包含今日且符合当前条件时无闪烁顶部插入。"""
        if not self._matches_current_filter(rec):
            return
        self._current_records.insert(0, rec)
        self._insert_row(0, rec)
        self._update_count_label()

    def refresh_query(self) -> None:
        start_d = self._from_qdate(self.start_date_edit.date())
        end_d = self._from_qdate(self.end_date_edit.date())
        if end_d < start_d:
            end_d = start_d
            self.end_date_edit.blockSignals(True)
            self.end_date_edit.setDate(self._to_qdate(end_d))
            self.end_date_edit.blockSignals(False)

        ch_filter = self.channel_combo.currentData()
        kw = self.keyword_input.text()
        only_photo = self.only_photo_chk.isChecked()

        records = self._storage.query_logs(
            start_date=start_d,
            end_date=end_d,
            channel=ch_filter,
            keyword=kw,
            only_with_photo=only_photo,
        )
        self._current_records = records
        self._render_table(records)

    def _update_count_label(self) -> None:
        total = len(self._current_records)
        photo_cnt = sum(1 for r in self._current_records if r.image_path)
        self.count_label.setText(f"共 {total} 条记录（含照片 {photo_cnt} 张）")

    def _render_table(self, records: List[LogRecord]) -> None:
        self.table.setRowCount(0)
        for row_idx, rec in enumerate(records):
            self._insert_row(row_idx, rec)
        self._update_count_label()

    def _insert_row(self, row_idx: int, rec: LogRecord) -> None:
        self.table.insertRow(row_idx)
        dt_item = QTableWidgetItem(f"{rec.date} {rec.time}")
        dt_item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)

        ch_text = "系统" if rec.channel == 0 else f"通道{rec.channel} ({channel_display_name(rec.channel)})"
        ch_item = QTableWidgetItem(ch_text)
        ch_item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)

        lvl_item = QTableWidgetItem(rec.level)
        lvl_item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
        if rec.level == "WARN":
            lvl_item.setForeground(QColor("#b45309"))
        elif rec.level == "ERROR":
            lvl_item.setForeground(QColor("#b91c1c"))
        else:
            lvl_item.setForeground(QColor("#0f766e"))

        msg_item = QTableWidgetItem(rec.message)
        msg_item.setToolTip(rec.message)

        self.table.setItem(row_idx, 0, dt_item)
        self.table.setItem(row_idx, 1, ch_item)
        self.table.setItem(row_idx, 2, lvl_item)
        self.table.setItem(row_idx, 3, msg_item)

        photo_abs = self._storage.resolve_photo_path(rec.image_path) if rec.image_path else None
        if photo_abs is not None:
            btn = QPushButton("查看大图")
            pix = QPixmap(str(photo_abs))
            if not pix.isNull():
                thumb = pix.scaled(64, 48, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)
                btn.setIcon(QIcon(thumb))
                btn.setIconSize(QSize(64, 48))
                btn.setText("")
            btn.setToolTip(f"点击查看原图：{photo_abs.name}")
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.clicked.connect(lambda _=False, p=photo_abs, t=f"{rec.date} {rec.time} - {ch_text}": self.open_photo(p, t))
            self.table.setCellWidget(row_idx, 4, btn)
            self.table.setRowHeight(row_idx, 60)
        else:
            no_img = QTableWidgetItem("—" if not rec.image_path else "文件缺失")
            no_img.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
            no_img.setForeground(QColor("#94a3b8"))
            self.table.setItem(row_idx, 4, no_img)
            self.table.setRowHeight(row_idx, 36)

    def _on_row_double_clicked(self, row: int, _col: int) -> None:
        if 0 <= row < len(self._current_records):
            rec = self._current_records[row]
            if rec.image_path:
                photo_abs = self._storage.resolve_photo_path(rec.image_path)
                if photo_abs is not None:
                    ch_text = "系统" if rec.channel == 0 else f"通道{rec.channel}"
                    self.open_photo(photo_abs, f"{rec.date} {rec.time} - {ch_text}")

    def open_photo(self, photo_path: Path, title: str) -> None:
        dlg = PhotoPreviewDialog(photo_path, title=title, parent=self)
        dlg.exec()

    def export_current_csv(self) -> None:
        if not self._current_records:
            QMessageBox.information(self, "导出 CSV", "当前筛选条件下没有可导出的记录。")
            return

        s_str = self.start_date_edit.date().toString("yyyyMMdd")
        e_str = self.end_date_edit.date().toString("yyyyMMdd")
        default_name = f"water_logs_{s_str}_{e_str}.csv"
        target, _ = QFileDialog.getSaveFileName(
            self,
            "导出历史日志为 CSV",
            default_name,
            "CSV 文件 (*.csv)",
        )
        if not target:
            return
        try:
            written = self._storage.export_csv(self._current_records, Path(target))
            QMessageBox.information(self, "导出成功", f"已导出 {written} 条记录到：\n{target}")
        except OSError as exc:
            QMessageBox.warning(self, "导出失败", f"写入 CSV 文件失败：{exc}")
