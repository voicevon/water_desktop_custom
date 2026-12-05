from __future__ import annotations

import sys
from pathlib import Path
from typing import Protocol


RUN_KEY_PATH = r"Software\Microsoft\Windows\CurrentVersion\Run"
RUN_VALUE_NAME = "WaterDesktopCustom"


class RegistryBackend(Protocol):
    def set_run_value(self, name: str, command: str) -> None: ...
    def delete_run_value(self, name: str) -> None: ...
    def get_run_value(self, name: str) -> str | None: ...


class WinRegBackend:
    """基于 Windows HKCU Run 键的真实注册表读写实现。"""

    def set_run_value(self, name: str, command: str) -> None:
        import winreg

        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, RUN_KEY_PATH) as key:
            winreg.SetValueEx(key, name, 0, winreg.REG_SZ, command)

    def delete_run_value(self, name: str) -> None:
        import winreg

        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY_PATH, 0, winreg.KEY_SET_VALUE) as key:
                winreg.DeleteValue(key, name)
        except FileNotFoundError:
            pass

    def get_run_value(self, name: str) -> str | None:
        import winreg

        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY_PATH, 0, winreg.KEY_READ) as key:
                val, _ = winreg.QueryValueEx(key, name)
                return str(val)
        except FileNotFoundError:
            return None


def build_launch_command(minimized: bool = True) -> str:
    """构造 Windows 开机自启命令行（兼容打包 exe 与源码调试态）。"""
    flag = " --minimized" if minimized else ""
    if getattr(sys, "frozen", False):
        exe = Path(sys.executable).resolve()
        return f'"{exe}"{flag}'

    exe_path = Path(sys.executable).resolve()
    pythonw = exe_path.with_name("pythonw.exe")
    runner = pythonw if pythonw.exists() else exe_path
    main_py = (Path(__file__).resolve().parent / "main.py").resolve()
    return f'"{runner}" "{main_py}"{flag}'


def set_autostart(
    enabled: bool,
    minimized: bool = True,
    reg_backend: RegistryBackend | None = None,
) -> bool:
    backend = reg_backend or WinRegBackend()
    if enabled:
        cmd = build_launch_command(minimized=minimized)
        backend.set_run_value(RUN_VALUE_NAME, cmd)
        return True
    backend.delete_run_value(RUN_VALUE_NAME)
    return False


def is_autostart_enabled(reg_backend: RegistryBackend | None = None) -> bool:
    backend = reg_backend or WinRegBackend()
    val = backend.get_run_value(RUN_VALUE_NAME)
    return bool(val and val.strip())
