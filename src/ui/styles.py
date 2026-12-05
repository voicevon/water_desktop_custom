APP_STYLESHEET = """
QMainWindow, QDialog, QWidget {
    background-color: #f4f6f9;
    color: #1e293b;
    font-family: "Microsoft YaHei UI", "Segoe UI", sans-serif;
    font-size: 13px;
}

QTabWidget::pane {
    border: 1px solid #dbe2ea;
    border-radius: 8px;
    background-color: #ffffff;
    top: -1px;
}

QTabBar::tab {
    background-color: #e8edf3;
    color: #475569;
    padding: 9px 22px;
    margin-right: 4px;
    border-top-left-radius: 6px;
    border-top-right-radius: 6px;
    font-weight: 600;
    font-size: 13px;
}

QTabBar::tab:selected {
    background-color: #ffffff;
    color: #0f4c81;
    border: 1px solid #dbe2ea;
    border-bottom: 2px solid #0f4c81;
}

QTabBar::tab:hover:!selected {
    background-color: #dde5ee;
}

QFrame#Card {
    background-color: #ffffff;
    border: 1px solid #dbe2ea;
    border-radius: 10px;
}

QFrame#FilterBar {
    background-color: #f8fafc;
    border: 1px solid #e2e8f0;
    border-radius: 8px;
}

QLineEdit, QDateEdit, QComboBox, QSpinBox {
    background-color: #ffffff;
    border: 1px solid #cbd5e1;
    border-radius: 6px;
    padding: 5px 10px;
    min-height: 28px;
    color: #0f172a;
}

QLineEdit:focus, QDateEdit:focus, QComboBox:focus, QSpinBox:focus {
    border: 1px solid #2563eb;
}

QPushButton {
    background-color: #ffffff;
    border: 1px solid #cbd5e1;
    border-radius: 6px;
    padding: 6px 14px;
    min-height: 28px;
    color: #1e293b;
    font-weight: 500;
}

QPushButton:hover {
    background-color: #f1f5f9;
    border-color: #94a3b8;
}

QPushButton:pressed {
    background-color: #e2e8f0;
}

QPushButton#PrimaryButton {
    background-color: #1d4ed8;
    border-color: #1d4ed8;
    color: #ffffff;
    font-weight: 600;
}

QPushButton#PrimaryButton:hover {
    background-color: #1e40af;
}

QPushButton#SuccessButton {
    background-color: #0f766e;
    border-color: #0f766e;
    color: #ffffff;
    font-weight: 600;
}

QPushButton#SuccessButton:hover {
    background-color: #115e59;
}

QTableWidget {
    background-color: #ffffff;
    alternate-background-color: #f8fafc;
    border: 1px solid #e2e8f0;
    border-radius: 6px;
    gridline-color: #edf2f7;
    selection-background-color: #dbeafe;
    selection-color: #0f172a;
}

QHeaderView::section {
    background-color: #f1f5f9;
    color: #334155;
    padding: 7px 10px;
    border: none;
    border-bottom: 1px solid #cbd5e1;
    border-right: 1px solid #e2e8f0;
    font-weight: 600;
}

QProgressBar {
    border: 1px solid #cbd5e1;
    border-radius: 5px;
    background-color: #f1f5f9;
    text-align: center;
    min-height: 18px;
    color: #0f172a;
    font-weight: 600;
}

QProgressBar::chunk {
    background-color: #2563eb;
    border-radius: 4px;
}

QStatusBar {
    background-color: #ffffff;
    border-top: 1px solid #dbe2ea;
    color: #334155;
}

QGroupBox {
    background-color: #ffffff;
    border: 1px solid #dbe2ea;
    border-radius: 8px;
    margin-top: 12px;
    padding-top: 14px;
    font-weight: 600;
    color: #0f4c81;
}

QGroupBox::title {
    subcontrol-origin: margin;
    left: 12px;
    padding: 0 6px;
}
"""
