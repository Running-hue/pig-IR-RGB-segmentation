# 猪体分割工作台

在本机浏览器中使用 SAM 2.1 批量生成红外／RGB 分割初稿，再进行人工修正、掩码确认和筛选导出。原始数据只读，成果与原始目录必须互相独立。

## 启动

完成首次安装后，Windows 双击 `launchers/启动SAM分割.bat`；macOS 双击 `launchers/启动SAM分割.command`。默认地址为 `http://127.0.0.1:8768`，保持终端窗口开启。

命令行入口仍为根目录 `app.py`：

```powershell
.\.venv\Scripts\python.exe app.py --port 8768 --open
```

首次安装、依赖和模型准备见 [部署说明](docs/DEPLOYMENT.md)。Python 依赖清单位于 `config/`，模型准备脚本为 `scripts/prepare_models.py`；模型和虚拟环境仍放在根目录的 `.models/`、`.venv/`。

## 目录

```text
pig-segmentation-filter/
├── app.py                     # 简短的兼容启动入口
├── frontend/
│   ├── index.html             # 页面结构
│   ├── js/editor.js           # 掩码编辑与复核交互
│   ├── js/workflow.js         # 任务、目录与导出交互
│   └── css/styles.css         # 按原顺序保留的页面样式
├── backend/                   # HTTP、分割、几何、成果与导出
├── launchers/                 # Windows / macOS 启动器
├── scripts/                   # 模型准备等维护工具
├── config/                    # 依赖与固定模型清单
├── tests/
│   ├── unit/                  # 后端回归
│   ├── browser/               # 浏览器回归
│   ├── fixtures/              # 合成数据和测试服务
│   └── artifacts/             # 验证截图，Git 忽略
├── docs/                      # 项目说明与变更日志
├── outputs/                   # 本机输出；清理时需确认具体内容
├── .models/                   # 模型与源码快照，Git 忽略
├── .state/                    # 本机目录记录，Git 忽略
└── .venv/                     # 本机 Python 环境，Git 忽略
```

## 文档

- [文档索引](docs/README.md)
- [整体架构](docs/ARCHITECTURE.md)
- [使用指南](docs/USAGE.md)
- [部署与模型准备](docs/DEPLOYMENT.md)
- [测试说明](docs/TESTING.md)
- [变更日志（北京时间）](docs/CHANGELOG.md)

后端命令行批处理现在使用 `python -m backend.batch` 或 `python -m backend.sam_batch`。移动后的启动器会自动定位项目根目录；已有模型、成果和 `.state/` 继续使用原位置。
