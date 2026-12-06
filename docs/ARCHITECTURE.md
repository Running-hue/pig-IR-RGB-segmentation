# 项目架构

更新于 2026-12-05（北京时间，UTC+08:00）。

工作台由本机 Python HTTP 服务和浏览器页面组成。根目录的 `app.py` 是薄启动入口，`launchers/` 中的 Mac 与 Windows 双击启动器都调用它。Python 服务监听 `127.0.0.1`，从 `frontend/` 提供页面与静态文件，并处理浏览器发来的任务、预览、复核和导出请求。

2026-12-06 起，`backend/sessions.py` 为每个浏览器窗口分配独立 `Workspace`。前端使用 `sessionStorage` 保持刷新前后的会话编号，并用 Web Locks 避免复制标签页继承正在使用的会话。API 请求通过 `X-Workspace-Id` 选择工作区，图片和 CSV 下载通过 `workspace_id` 查询参数选择；网址保持不变。各窗口分别保存目录、任务、导出与编辑上下文，设置位于 `.state/sessions/<会话编号>/`。模型延迟加载一次，共享推理锁覆盖整条采集的多次预测，防止图像缓存和预测中间状态交叉；暂停等待发生在共享锁之外。成果目录创建也使用共享锁，拒绝多个窗口同时向同名成果目录启动任务。服务退出时停止全部窗口任务，并等待分割与导出线程结束。

## 目录总览

```text
pig-segmentation-filter-win/
├── app.py                     # 兼容命令行的薄启动入口
├── README.md                  # 项目入口与文档导航
├── frontend/                  # 浏览器端，全部前端代码集中在这里
│   ├── index.html             # 页面结构和对话框
│   ├── css/styles.css         # 页面样式和响应式布局
│   └── js/
│       ├── editor.js          # 画布编辑、复核进度和列表筛选
│       └── workflow.js        # 目录、批任务、记录和导出
├── backend/                   # HTTP 服务及全部 Python 业务逻辑
├── scripts/                   # 模型准备、校验和离线批处理命令
├── launchers/                 # Windows／Mac 双击启动器
├── config/                    # Python 依赖与固定模型清单
├── tests/
│   ├── unit/                  # 单元测试
│   ├── browser/               # 浏览器脚本及其临时服务
│   ├── fixtures/              # 共用测试数据和模型替身
│   └── artifacts/             # 自动生成的验证截图，Git 忽略
├── docs/                      # 架构、日志、部署、操作、测试、实验报告
├── outputs/image-edits/       # 归档的图片编辑结果，Git 忽略
├── .models/                   # 本机模型文件，Git 忽略
├── .state/                    # 本机设置和服务日志，Git 忽略
└── .venv/                     # 本机 Python 运行环境，Git 忽略
```

原始采集和分割成果位于使用者选择的位置，不要求在项目内部；整理源码时不移动这些数据。新前端文件按类型放入 `frontend/css/` 或 `frontend/js/`，新业务逻辑放入 `backend/`，独立命令放入 `scripts/`，不要在根目录增加临时图片或报告。

## 模块关系

```mermaid
flowchart LR
    UI[浏览器页面与掩码编辑器] -->|本机 HTTP| API[backend/app.py]
    API --> WS[Workspace 任务与导出]
    WS --> DS[Dataset 帧读取与复核]
    WS --> B[批量分割 sam_batch.py]
    DS --> G[几何校验 geometry.py]
    B --> G
    G -->|读取| RAW[(原始采集目录)]
    B --> Q[掩码修正和质量检查 auto_review.py]
    B --> SAM[SAM 2.1 推理 sam_backend.py]
    B --> I[iToF 中央目标检查 itof_target.py]
    I --> SAM
    DS -->|点和框提示| SAM
    SAM -->|读取| MODEL[(.models)]
    B -->|自动初稿| OUT[(分割成果目录)]
    DS -->|修订与筛选记录| OUT
    OUT -->|按范围复制| WS
    WS -->|掩码与 CSV| EXPORT[(筛选导出目录)]
```

## 代码放在哪里

| 路径 | 职责 |
| --- | --- |
| `app.py`、`launchers/启动SAM分割.command`、`launchers/启动SAM分割.bat` | 命令行入口和双击启动器；启动器自动回到项目根目录 |
| `frontend/index.html` | 页面与对话框结构 |
| `frontend/css/styles.css` | 页面布局、尺寸和样式 |
| `frontend/js/editor.js` | 画布、掩码编辑、SAM 提示、单帧显示、分相机掩码复核进度和可收起的列表筛选 |
| `frontend/js/workflow.js` | 目录选择、批处理进度、筛选、失败记录和成果导出 |
| `backend/app.py` | 提供页面、前端资源和 `/api/` 接口 |
| `backend/workspace.py` | 管理当前成果、后台分割、导出、CSV 和上次选择的路径 |
| `backend/job_progress.py` | 原子保存任务进度；主文件被同步软件占用时保存独立快照，重开时选择最新有效状态 |
| `backend/dataset.py` | 读取单帧和预览、保存掩码与修订、处理复核和失败状态 |
| `backend/core.py` | 发现采集、读图、计算 GrabCut 候选、统计和持久化 |
| `backend/geometry.py` | 读取实际相机标定、校正 RGB、验证掩码网格并支持点云反投影 |
| `backend/sam_batch.py`、`backend/sam_backend.py` | 为批量分割生成模型提示、运行 SAM、保存初稿和推理记录 |
| `backend/itof_target.py`、`backend/auto_review.py` | iToF 深度近表面定位、可靠分离表面背景点和核心吞入检查、多点一致性、最多 4 次自动重试，以及双目 RGB 辅助修正和共用质量筛选 |
| `backend/records.py`、`backend/native_picker.py` | 识别相机类型与汇总失败记录，以及 Windows／macOS 原生文件夹选择 |
| `backend/paths.py` | 定义项目根目录、前端、配置、模型和状态目录的路径 |
| `scripts/`、`config/` | 模型准备与传统批处理工具，以及依赖和模型来源清单 |
| `tests/unit/`、`tests/browser/`、`tests/fixtures/` | Python 测试、端到端浏览器测试，以及可复用的标定样例和 SAM 测试替身 |

## 2026-12-05 路径迁移

| 原路径 | 新路径／处理方式 |
| --- | --- |
| `frontend/editor.js`、`frontend/workflow.js` | `frontend/js/` 中的同名文件 |
| `frontend/styles.css` | `frontend/css/styles.css` |
| 根目录 `启动SAM分割.bat`、`启动SAM分割.command` | `launchers/` 中的同名文件；已有桌面快捷方式需更新 |
| 根目录 `启动分割.command` | 删除重复的 Mac 启动别名，统一用 `launchers/启动SAM分割.command` |
| 根目录三张编辑后 PNG | `outputs/image-edits/`，文件名和图片内容保留 |
| 源码下 `__pycache__/`、此前的测试截图 | 清理可重新生成的缓存与临时验证截图 |

前端请求路径同步为 `/css/styles.css`、`/js/editor.js` 和 `/js/workflow.js`。后端继续只提供明确列出的静态文件，不开放任意目录。`python app.py`、`python -m scripts.prepare_models` 和 `python -m scripts.batch` 的命令保持可用。

## 分割、复核和导出的数据流

1. 工作台扫描原始采集目录，按所选输入查找图片和标定文件，再将采集清单写入成果目录的 `dataset.json`。批任务用 `batch_job.json` 记录进度与结果。主文件因 Windows 文件共享锁无法替换时，另存 `.batch_progress/<时间>-<随机编号>.json`；保存完成后才清理旧快照，占用中的旧文件允许稍后清理。重开成果及汇总失败记录时按内部保存时间选择最新有效记录，兼容旧版单文件成果。
2. 红外模式沿用原始深度像素网格。RGB 模式读取 `reconstruction.json`，把彩色图重映射到已保存的对齐深度网格。掩码与这一帧使用同一套坐标，几何来源写入 `geometry.json`。
3. SAM 批处理用临时候选区域生成点或框提示，生成 `trunk_mask_draft.png` 和预览。编辑器也可向模型提交人工点和框，预览满意后再保存。
4. 单帧 `segmentation.json` 保存头侧、备注、筛选决定、掩码状态和修订编号。确认合格的掩码写入 `trunk_mask.png`，已保存的各次掩码修订保存在 `revisions/`。筛选决定和掩码确认各自记录。
5. 失败帧的原因保存在 `segmentation_failures.json`，旧成果也能从已有任务和汇总文件恢复这部分记录。模型推理失败时可补做分割，坐标校验失败时可查看原图并登记复核意见。
6. 导出任务按筛选范围复制现有成果，同时附上全批次失败清单、头侧方向和筛选 CSV。导出的成果清单继续引用原始采集目录。

批任务状态包含 `running`、`pausing`、`paused`、`stopping` 和结束状态。暂停请求仅设置 `pausing`，工作线程在下一条采集开始前写入 `paused` 并等待条件变量；继续操作唤醒原工作线程，停止操作设置停止事件并唤醒等待线程。前三种状态及停止中均锁定编辑、切换目录和导出。`batch_job.json` 记录 `paused_at` 与累计 `paused_seconds`，网页扣除暂停时长后显示实际处理耗时及剩余估算。累计暂停时长由单调时钟计算；暂停依赖当前服务中的工作线程，服务重启后按中断任务恢复查看成果。

## 接口与本机文件

| 入口 | 用途 |
| --- | --- |
| `GET /api/captures`、`GET /api/job` | 加载当前成果清单与后台任务状态 |
| `POST /api/scan`、`POST /api/batch/start`、`POST /api/batch/stop` | 扫描采集、开始和停止批处理 |
| `POST /api/batch/pause`、`POST /api/batch/resume` | 暂停当前批处理、从下一条采集继续；暂停、继续和停止均核对 `job_id` |
| `GET /api/frame`、`GET /api/image` | 获取单帧元数据及预览 |
| `POST /api/sam_predict`、`POST /api/save`、`POST /api/decide` | 模型预览、掩码保存和筛选记录 |
| `POST /api/open_results`、`GET /api/review.csv`、`POST /api/export` | 打开成果、下载筛选 CSV、导出成果 |

修改成果的请求需要工作台页面的令牌。`dataset_id` 将请求绑定到当前成果，修订编号用于核对保存冲突。服务以只读方式访问原始采集，掩码和记录写入独立的成果目录。

| 本机路径 | 内容 |
| --- | --- |
| `.state/settings.json` | 上次打开的成果、数据源和导出位置 |
| `.models/` | 模型源码、权重与下载来源记录 |
| `.venv/` | 目标电脑上的 Python 虚拟环境 |
| `.deps/`、`.model-deps/` | 原开发机支持的依赖目录 |
| `tests/artifacts/` | 浏览器测试截图 |

以上本机文件由 Git 忽略。安装与离线迁移见 [DEPLOYMENT.md](DEPLOYMENT.md)。数据目录和逐帧文件说明见 [USAGE.md](USAGE.md)。
