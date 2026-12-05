from __future__ import annotations

import shutil
import subprocess
import sys
from pathlib import Path
from typing import Optional

from PySide6.QtCore import Qt
from PySide6.QtGui import QPixmap, QWheelEvent
from PySide6.QtWidgets import (
    QDialog,
    QFileDialog,
    QGraphicsPixmapItem,
    QGraphicsScene,
    QGraphicsView,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QPushButton,
    QVBoxLayout,
    QWidget,
)


class _ZoomableGraphicsView(QGraphicsView):
    def __init__(self, pixmap: QPixmap, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self._scene = QGraphicsScene(self)
        self._item = QGraphicsPixmapItem(pixmap)
        self._scene.addItem(self._item)
        self.setScene(self._scene)
        self.setDragMode(QGraphicsView.DragMode.ScrollHandDrag)
        self.setTransformationAnchor(QGraphicsView.ViewportAnchor.AnchorUnderMouse)
        self.setResizeAnchor(QGraphicsView.ViewportAnchor.AnchorViewCenter)
        self._fit_mode = True

    def fit_to_window(self) -> None:
        self._fit_mode = True
        if not self._item.pixmap().isNull():
            self.fitInView(self._item, Qt.AspectRatioMode.KeepAspectRatio)

    def reset_actual_size(self) -> None:
        self._fit_mode = False
        self.resetTransform()

    def zoom_by(self, factor: float) -> None:
        self._fit_mode = False
        self.scale(factor, factor)

    def wheelEvent(self, event: QWheelEvent) -> None:
        delta = event.angleDelta().y()
        if delta > 0:
            self.zoom_by(1.15)
        elif delta < 0:
            self.zoom_by(1 / 1.15)
        else:
            super().wheelEvent(event)

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        if self._fit_mode:
            self.fit_to_window()


class PhotoPreviewDialog(QDialog):
    """高清照片预览对话框：支持滚轮缩放、1:1 原图、另存为与在资源管理器中定位。"""

    def __init__(
        self,
        image_path: Path,
        title: str = "现场照片预览",
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self.image_path = Path(image_path).resolve()
        self.setWindowTitle(title)
        self.resize(920, 680)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(14, 14, 14, 14)
        layout.setSpacing(10)

        info_lbl = QLabel(f"文件位置：{self.image_path}")
        info_lbl.setWordWrap(True)
        info_lbl.setStyleSheet("color: #475569; font-size: 12px;")
        layout.addWidget(info_lbl)

        pixmap = QPixmap(str(self.image_path))
        self.view = _ZoomableGraphicsView(pixmap, self)
        self.view.setStyleSheet("background-color: #0f172a; border-radius: 8px;")
        layout.addWidget(self.view, 1)

        if pixmap.isNull():
            err_lbl = QLabel("无法解码该图片文件，请检查文件是否完整。")
            err_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
            err_lbl.setStyleSheet("color: #dc2626; font-weight: 600;")
            layout.addWidget(err_lbl)

        btn_row = QHBoxLayout()
        btn_row.setSpacing(8)

        btn_zoom_in = QPushButton("放大 (+)")
        btn_zoom_out = QPushButton("缩小 (-)")
        btn_fit = QPushButton("适应窗口")
        btn_1to1 = QPushButton("1:1 原图")
        btn_open_dir = QPushButton("打开所在文件夹")
        btn_save_as = QPushButton("另存为...")
        btn_close = QPushButton("关闭")
        btn_close.setObjectName("PrimaryButton")

        btn_zoom_in.clicked.connect(lambda: self.view.zoom_by(1.2))
        btn_zoom_out.clicked.connect(lambda: self.view.zoom_by(1 / 1.2))
        btn_fit.clicked.connect(self.view.fit_to_window)
        btn_1to1.clicked.connect(self.view.reset_actual_size)
        btn_open_dir.clicked.connect(self._open_in_explorer)
        btn_save_as.clicked.connect(self._save_as)
        btn_close.clicked.connect(self.accept)

        btn_row.addWidget(btn_zoom_in)
        btn_row.addWidget(btn_zoom_out)
        btn_row.addWidget(btn_fit)
        btn_row.addWidget(btn_1to1)
        btn_row.addStretch(1)
        btn_row.addWidget(btn_open_dir)
        btn_row.addWidget(btn_save_as)
        btn_row.addWidget(btn_close)
        layout.addLayout(btn_row)

    def showEvent(self, event) -> None:
        super().showEvent(event)
        self.view.fit_to_window()

    def _open_in_explorer(self) -> None:
        if not self.image_path.exists():
            QMessageBox.warning(self, "提示", "文件不存在。")
            return
        if sys.platform == "win32":
            subprocess.Popen(["explorer", "/select,", str(self.image_path)])
        else:
            subprocess.Popen(["xdg-open", str(self.image_path.parent)])

    def _save_as(self) -> None:
        if not self.image_path.exists():
            QMessageBox.warning(self, "提示", "源文件不存在。")
            return
        target, _ = QFileDialog.getSaveFileName(
            self,
            "另存为图片",
            self.image_path.name,
            "JPEG 图片 (*.jpg *.jpeg);;所有文件 (*.*)",
        )
        if target:
            try:
                shutil.copy2(self.image_path, target)
                QMessageBox.information(self, "完成", f"已保存到：\n{target}")
            except OSError as exc:
                QMessageBox.warning(self, "保存失败", f"无法保存文件：{exc}")
