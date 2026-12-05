# 启动器

| 文件 | 使用 |
| --- | --- |
| `启动SAM分割.bat` | Windows 双击，使用项目根目录的 `.venv/Scripts/python.exe` |
| `启动SAM分割.command` | macOS 双击，优先使用 `.venv/bin/python`，保留已有解释器回退 |

脚本会先进入项目根目录，即使从其他工作目录启动，也能找到 app.py 与虚拟环境。固定端口仍为 8768，发现该端口有可访问的工作台时打开已有页面；停止旧进程后再使用更新后的代码。

原根目录的 `启动分割.command` 只是同一 macOS 启动器的别名，已移除；请使用这里的 `启动SAM分割.command`。可以从 Git 历史恢复旧别名。

Windows 可用 `launchers\启动SAM分割.bat --help` 只查看参数；自选端口请使用根目录 Python 入口。部署与依赖安装见 [部署说明](../docs/DEPLOYMENT.md)。
