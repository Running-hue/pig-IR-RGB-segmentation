# 测试说明

在项目根目录运行以下命令。把示例中的 `python3` 换成部署工作台时使用的 Python 解释器即可。

2026-12-05 起前端脚本位于 `frontend/js/`，样式位于 `frontend/css/`；测试目录和 Python 模块入口不变。新增 HTTP 资源测试会从实际服务读取页面和引用的静态文件，检查路径迁移后资源仍可访问。

```sh
python3 -m unittest discover -s tests -t . -v
python3 -m scripts.prepare_models --check
```

Python 测试覆盖 RGB／红外坐标、掩码修订、失败帧复核、模型清单、原生目录选择、任务与导出。模型校验命令独立运行，读取本机已准备的模型文件。

2026-12-07 已确认且不是淘汰导出：139 项 Python 测试完成，2 项 Windows 符号链接权限跳过。后端回归覆盖已确认且缺少筛选结论、未筛选、保留、淘汰、待定及未确认保留，核对精确导出范围、掩码、元数据、原成果不变与重开。独立临时端口上的 `browser_export.cjs` 验证新选项文字、数量预览、人工／自动淘汰及失败帧排除、旧版已确认导出和重开；JavaScript 语法与 Git 空白检查通过。

2026-12-07 确认保存登记保留：138 项 Python 测试完成，2 项 Windows 符号链接权限跳过。新增回归验证确认保存同时写入人工保留、筛选历史和修订快照，自动筛选被替代、人工淘汰／待定保留，以及重复确认不重复登记。独立临时端口上的 `browser_review.cjs` 验证 Enter 和按钮确认后“已保留 · 已确认”、刷新保留状态、3 条已确认成果按保留导出并重开；原有快捷键保护、布局和失败记录验证通过。脚本支持将测试服务 URL 作为第二个参数传入，省略时仍使用 8795 端口。

2026-12-06 提交前完整验证：135 项 Python 测试完成，2 项 Windows 符号链接权限跳过；前端与新增浏览器脚本的 JavaScript 语法检查、Git 空白检查通过。复核快捷键、列表跟随居中及淘汰／待定颜色的浏览器验证结果见下文及当日变更日志。

2026-12-06 当前采集居中：使用临时服务和 50 条合成采集，浏览器连续 Enter 确认保存并切换 5 张，核对高亮卡片与列表可见区域中心的误差小于 2 像素、耳标与主图标题一致且页面滚动位置不变；上一张／下一张、展开／收起筛选、首尾滚动边界与手机布局验证通过。JavaScript 语法和 Git 空白检查通过。

2026-12-06 头侧默认值与 Enter：`browser_review.cjs` 已验证未记录时默认左侧、右侧保存后重开保留、Enter 确认写入并自动切图、多边形首次回车仅闭合，以及备注／搜索／下拉框／对话框／输入法组合／长按重复不误触保存；原有布局、筛选、保存失败和导出回归同时通过。

2026-12-06 进度保存与恢复：134 项 Python 测试完成（2 项 Windows 符号链接权限跳过）。`test_atomic_writes.py` 覆盖唯一临时文件、短暂占用重试及失败保留原文件；`test_job_progress.py` 使用实际 Windows 不共享删除权限的文件句柄验证快照保存，并覆盖持续占用、清理失败、损坏快照、旧版成果及全部保存失败。`test_job_control.py` 验证占用不终止批任务、重开读取最新完成状态，以及真正保存失败时的终止状态和恢复跳过已有掩码。多窗口浏览器回归通过，同时覆盖异常任务恢复、已保存掩码内容及修改时间不变。

2026-12-06 多窗口隔离：`tests/unit/test_sessions.py` 验证会话目录与重启恢复、首次旧设置迁移、共享模型、跨窗口任务控制拒绝、暂停窗口不阻塞其他任务、图片／CSV／复核／导出路由以及同名任务并发拒绝。端到端测试先运行 `python3 -m tests.browser.browser_sessions_fixture`，将其打印的 `root` 和 `url` 传给 `node tests/browser/browser_sessions.cjs '<root>' '<url>'`；同一浏览器上下文实际打开多个窗口及继承会话存储的弹窗，检查刷新保留任务、独立筛选和导出。测试使用临时合成采集与模型替身，结束时自动关闭服务。

补充“另一窗口打开目录失败”定向回归：第一窗口持续运行任务时，第二窗口分别打开不存在的目录、原始目录和损坏的成果清单；三个请求均返回 400，第一窗口的任务编号、工作线程、运行状态及进度文件内容／修改时间保持不变，随后正常完成。第二窗口原先打开的成果也保持不变。该回归已通过，不操作实际分割任务。

本次验证：109 项 Python 测试完成，2 项因 Windows 符号链接权限跳过；新增多窗口浏览器回归和原有暂停／继续／停止浏览器回归通过。后者同时覆盖确认与取消、暂停计时冻结、刷新恢复、旧任务请求拒绝及桌面／手机布局。

旧服务复用问题修复后：115 项 Python 测试完成，2 项权限跳过；新增启动器回归覆盖端口空闲、兼容服务复用、旧服务仍在执行任务、超时和其他服务占用。HTTP 测试验证运行中进程的 `/api/status` 和页面协议标记；多窗口浏览器回归增加“新页面被旧 Python 服务读取”场景，验证旧服务提示可见、共享新任务被拒绝。

Windows 独占端口修复：新增对旧服务已监听、新工作台已监听两种情况下第二个服务绑定被拒绝的测试；实际 8768 服务更新后，同一浏览器上下文的两个页面确认会话不同、第二窗口为空、旧服务提示消失。实际服务检查仅加载页面与读取状态，不新建分割任务。

2026-12-06 00:04 +08:00 的第二轮 iToF 优化：完整测试 100 项完成，2 项 Windows 符号链接权限跳过。`test_itof_target.py` 共 22 项，新增深度表面定位、横向邻近表面背景点、纵向碎片保护、方向不明回退、缺失／NaN／稀疏深度回退、未校验几何和不同步警告禁用深度提示、邻近表面掏点仍不通过、自动恢复和重试上限。真实 SAM 验证 48 张：24 张新增定向难例保留 12→16、待定 12→8；原有 24 张保留19、待定5，23张掩码逐像素不变。耳标5906原先连入下方邻猪，本轮目视确认仅保留中央猪。源图、深度和标定哈希不变，35条保留成果导出及重开通过。详见 [ITOF_AUTOMATION.md](ITOF_AUTOMATION.md)；无人工真值，不报告实测准确率。

2026-12-05 23:22 +08:00 的 iToF 优化验证：90 项 Python 测试完成，2 项 Windows 符号链接权限跳过。新增 `tests/unit/test_itof_target.py` 的 12 项回归覆盖稳定原掩码保持、极小结果恢复、邻猪候选过滤、细连接与大范围融合的区别、重试上限、初始化回退、不一致转待定、选择后的原始掩码和历史保存。真实 SAM 对指定 iToF 批次等距抽样 24 张，全部完成，原始文件哈希核对不变；19 张保留、5 张触边待定，与原策略相同，1 张自动重试改变局部边界。成果导出和重开通过；这不证明准确率提升，详见 [ITOF_AUTOMATION.md](ITOF_AUTOMATION.md)。

浏览器测试使用 Node.js、Playwright 和 Chrome。浏览器脚本支持本地安装的 Playwright，也可设置 `PLAYWRIGHT_MODULE` 指定模块路径、`CHROME_PATH` 指定浏览器；Mac 与 Windows 均可用。Windows 可通过 `BROWSER_ARTIFACTS` 将截图放到工作区内的目录。先在一个终端启动测试服务，再将它输出的临时 `root` 路径传给另一个终端的 `.cjs` 脚本。

| 测试服务 | 浏览器脚本 | 检查范围 |
| --- | --- | --- |
| `python3 -m tests.browser.browser_input_modes_fixture` | `node tests/browser/browser_input_modes.cjs '<root>'` | 红外和 RGB 分割、SAM 操作、保存和再次打开 |
| `python3 -m tests.browser.browser_failed_review_fixture` | `node tests/browser/browser_failed_review.cjs '<root>'` | 失败帧复核、恢复分割和记录导出 |
| `python3 -m tests.browser.browser_review_fixture` | `node tests/browser/browser_review.cjs '<root>'` | 多相机筛选、自动切换、页面尺寸和失败历史 |
| `python3 -m tests.browser.browser_review_fixture` | `node tests/browser/browser_job_timing.cjs http://127.0.0.1:8795` | 分割已用时、剩余估算、每秒更新、刷新恢复及停止状态；不写入测试成果 |
| `python3 -m tests.browser.browser_job_control_fixture` | `node tests/browser/browser_job_control.cjs '<root>'` | 合成慢任务的暂停／继续、暂停和停止确认及取消、刷新恢复、暂停计时、停止不可恢复、旧任务请求及手机布局；脚本结束后自动关闭测试服务 |
| `python3 -m tests.browser.browser_fixture --capture '<单帧采集目录>'` | `node tests/browser/browser_workflow.cjs '<root>'` | 真实 SAM 红外分割、保存、CSV 和再次打开 |
| `python3 -m tests.browser.browser_export_fixture` | `node tests/browser/browser_export.cjs '<root>'` | 导出范围、导出内容和再次打开 |

测试服务使用临时目录，运行完成后用 `Ctrl+C` 退出服务。截图写入 `tests/artifacts/`。

2026-12-05 暂停功能验证：78 项 Python 测试完成，2 项因 Windows 符号链接权限跳过。新增 `tests/unit/test_job_control.py` 使用信号量和条件变量验证多轮暂停不重复采集、暂停中停止唤醒、模型加载时暂停、最后一条完成、服务重启中断及持久化报错后的线程唤醒。浏览器任务控制与 15 种计时状态回归通过，覆盖 1440／1024／390 像素宽度；截图位于 `tests/artifacts/job-control/` 和 `tests/artifacts/job-timing/`。任务控制服务使用 8797 端口及临时合成数据，不读取真实源数据或操作正在运行的工作台。

JavaScript 语法检查（不需要浏览器）：

```sh
node --check frontend/js/editor.js
node --check frontend/js/workflow.js
```

Python 字节码缓存与浏览器截图都是可重新生成的临时文件，不是测试样例。2026-12-05 整理时已清理旧缓存和旧截图；重新验证后会生成新截图，仍由 Git 忽略。运行 Python 时可加 `-B`，避免再次在源码目录写入 `__pycache__/`。

本次目录迁移验证：71 项 Python 测试完成，2 项因环境条件跳过；8 个前端及浏览器 JavaScript 文件语法检查通过；多相机复核、筛选、保存、导出与成果重开浏览器回归通过。新增 2 项 HTTP 测试检查静态资源实际可读和目录穿越不可访问。当前截图保存在 `tests/artifacts/project-organization/`，可通过设置 `BROWSER_ARTIFACTS` 指定下次测试的截图目录。

已打开成果的本机工作台可运行只读页面检查。该检查拦截写入请求，并验证当前目录的页面布局、CSV 和失败帧预览。

```sh
node tests/browser/browser_layout.cjs http://127.0.0.1:8768
```

## 2026-11-30 的自动分割验证

11 月 10 日的采集中，原始与人工掩码按相机、输入模式和采集相对路径配对。共核对 359 张红外及 357 张 RGB 掩码。双目红外的修正最明显，因此将这组数据按耳标分为 117 张用于比较方案、52 张用于实际跑 SAM 和验收。分组使用 `SHA256("pig-split-v1:" + pig_id) % 4 == 0` 选出验收组。验收组来自同一天的采集，仍需用其他日期或机位的数据核验泛化。

| 双目红外样本 | 张数 | 原始掩码平均 IoU | 优化后平均 IoU |
| --- | ---: | ---: | ---: |
| 全部验收样本 | 52 | 94.31% | 97.56% |
| 实际使用 RGB 辅助修正 | 13 | 80.39% | 93.40% |

IoU 是掩码与人工确认掩码交集的像素数除以并集的像素数。最终筛选规则对实跑的掩码和质量指标重新判定，自动保留 48 张，待定 4 张。保留帧平均 IoU 为 98.51%，最低 94.27%。另用 4 张 RGB 样本检查工作流，两张有效样本被自动保留，两张原始 RGB 尺寸与标定不符的采集被自动淘汰。两种模式均检查了导出目录、CSV 和成果重开。

同一批采集的全量配对复算及真实开关对照见 [自动分割与筛选对照](AUTOMATIC_COMPARISON.md)。
