# 整体架构

## 运行与模块

工作台由本机 Python HTTP 服务与普通 HTML、CSS、JavaScript 页面组成，无前端构建步骤。启动器进入项目根目录后调用 `app.py`，再调用 `backend.app.main`。默认只监听 `127.0.0.1:8768`。

| 位置 | 职责 |
| --- | --- |
| `frontend/index.html` | 页面结构、表单、画布与弹窗；包含服务端注入的会话 token |
| `frontend/js/editor.js` | 画布、SAM 提示、笔刷、多边形、撤销、掩码确认、筛选与键盘交互 |
| `frontend/js/workflow.js` | 选择目录、任务控制、轮询、成果载入、筛选导出 |
| `frontend/css/styles.css` | 从 HTML 提取的全部样式，保持原有层叠顺序 |
| `backend/app.py` | Dataset、掩码修订、HTTP 路由与本机服务入口 |
| `backend/workspace.py` | 本机设置、成果切换、后台分割、筛选记录与成果导出 |
| `backend/core.py` | 采集发现、源文件校验、图像读取、掩码统计、初稿与原子写入 |
| `backend/geometry.py` | 红外／RGB 网格核对、去畸变、几何记录、掩码反投影 |
| `backend/sam_backend.py` | 官方 SAM 2.1 加载、点框提示推理与模型来源 |
| `backend/sam_batch.py` | 浏览器单帧批处理方法与历史 SAM 比较入口 |
| `backend/batch.py` | 历史 GrabCut 命令行批处理 |
| `backend/native_picker.py` | macOS 系统选择器、Windows Tk 子进程与取消处理 |
| `scripts/prepare_models.py` | 按清单下载、修复或离线校验固定模型文件 |
| `config/` | Python 依赖清单与模型源码／权重清单 |

Python 包内部使用相对导入；维护脚本、测试使用明确的包路径。根目录的 `app.py` 保持原来的启动方式。

## 数据流

1. 页面选择原始目录、分割输入与成果位置；Workspace 扫描采集并建立任务。
2. SAM 根据红外增强灰度或经几何校正的 RGB 生成初稿；源数据不写入。
3. 页面通过 HTTP 获取底图、掩码与记录，在原坐标网格上修正；保存时核对源文件、修订号和几何有效区域。
4. 确认合格后写入正式掩码；筛选结论独立记录。后续测量需要检查 `reviewed=true`。
5. 导出将选定成果、修订历史与记录复制到新的成果目录，附带全部未解决失败记录；原始数据仍由原目录提供。

## 文件与兼容

| 文件或目录 | 用途与维护 |
| --- | --- |
| `.models/` | 模型权重、固定 SAM 源码，维持根目录位置，不提交 |
| `.venv/`、`.deps/`、`.model-deps/` | 本机依赖，维持位置，不移动或清理 |
| `.state/settings.json` | 本机目录偏好及原始路径重定位记录，维持位置 |
| 用户选择的成果目录 | dataset.json、逐帧 segmentation.json、掩码、几何、修订、任务和失败记录 |
| 用户选择的原始目录 | 只读 RGB-D 采集；不属于缓存 |
| `outputs/image-edits/` | 历史图片编辑结果，保留但不提交 |
| `tests/artifacts/` | 可重建的测试截图，不提交 |

运行时根路径根据文件位置计算；改变当前工作目录不会改变默认状态位置。模型准备脚本和运行时仍指向同一个根目录 `.models/`。尚未记住保存位置时，默认成果父目录仍为项目上一级的 `outputs/`，与整理前一致。

## HTTP 边界

页面静态资源仅映射 `/`、`/editor.js`、`/workflow.js`、`/styles.css`。服务不开放任意文件目录，不能通过这些路由读取后端源码、模型或本机设置。

首页把 token 注入 meta 标签；编辑脚本从标签读取，写入接口继续验证 X-App-Token。写入还核对数据集标识和修订状态，避免旧页面改动另一成果。Windows 端口继续使用独占绑定。

## 后续维护

前端放 `frontend/`，业务放 `backend/`，维护工具放 `scripts/`，依赖和固定清单放 `config/`，平台入口放 `launchers/`。文档放 `docs/`，后端测试、浏览器测试、夹具分别归入对应 tests 子目录。

删除前先区分代码、缓存和用户成果。不得把掩码、修订历史、原始采集、模型或设置记录当作无用文件删除。变更接口、路径或命令时，同步检查静态映射、导入、启动器、测试与文档。
