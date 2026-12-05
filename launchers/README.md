# 双击启动器

完成 [环境和模型准备](../docs/DEPLOYMENT.md) 后：

- Windows：双击 `启动SAM分割.bat`，使用项目 `.venv/Scripts/python.exe`。
- macOS：双击 `启动SAM分割.command`，优先使用项目 `.venv/bin/python`。

启动器会先回到项目根目录，再执行 `app.py --port 8768 --open`。因此从文件管理器打开或在其他目录调用，都使用本项目的配置和环境。请保持终端窗口开启。

2026-12-05 起启动器统一放在本目录。原来的快捷方式需指向这里；重复的 Mac 别名 `启动分割.command` 已移除，改用 `启动SAM分割.command`。
