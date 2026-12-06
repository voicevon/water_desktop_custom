# water_desktop_custom — 客户版桌面历史记录终端

面向 Windows PC 24 小时不关机运行的污水采样后台记录与历史查询桌面端程序（基于 Python + PySide6）。

## 核心功能

- **后台无人值守记录**：监听 `water/{station}/system/status`，仅在通道阶段跳转、有水/无水边沿、水泵启停及 BLE/5V 异常或恢复时落盘日志（空闲心跳不刷屏）。
- **仅记录水泵控制抓拍照片**：配合 `water_relay` 发送的 `{"site_name":"...","action":"capture","source":"relay","channel":N}` 指令开启接收窗口，自动过滤掉手机端手动/定时拍照与 Broker Retained 旧图，并做 SHA-256 去重。
- **纯文件目录存储（永久保留）**：无需任何数据库，也不提供任何自动删除逻辑，历史文件永久留存：
  ```text
  data/
  ├── config.json
  ├── logs/
  │   └── YYYY-MM/
  │       └── log_YYYYMMDD.jsonl
  └── photos/
      └── YYYY-MM/
          └── IMG_YYYYMMDD_HHMMSS_CH{n}.jpg
  ```
- **历史查询（默认首页）**：支持快捷日期（今天 / 近 7 天 / 本月）、自定义起止日期、通道筛选、仅看含图、关键词搜索、缩略图点击放大预览，以及导出 Excel 可读的 UTF-8-BOM `.csv`。
- **只读实时看板**：展示站点在线状态、3 路药液状态卡片与最新一张水泵控制抓拍快照，不提供远程改参/重启，防误操作。
- **轻量常驻保护**：单实例防重开、关窗最小化到系统托盘、支持 Windows 开机自启与 `--minimized` 静默启动。

## 运行与打包

```powershell
# 安装依赖
pip install -r requirements.txt

# 启动桌面应用
python -m src.main

# 运行自动化测试
python -m unittest discover -s tests -v

# 打包为免安装桌面目录 (dist\WaterDesktopCustom\WaterDesktopCustom.exe)
.\build_exe.bat
```
