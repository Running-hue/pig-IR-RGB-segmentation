# 测试说明

所有命令在项目根目录执行。使用项目 `.venv` 中的 Python，至少安装 `config/requirements.txt`。模型推理功能还需要 SAM 依赖及固定模型；基础回归使用合成数据和替代模型。

## 后端与静态资源

Windows：

```powershell
.\.venv\Scripts\python.exe -B -m unittest discover -s tests -v
.\.venv\Scripts\python.exe -B app.py --help
.\.venv\Scripts\python.exe -B scripts/prepare_models.py --check
```

macOS 将解释器换为 `.venv/bin/python`。也可指定 `-s tests/unit`。

后端回归覆盖掩码保存、复核与撤销、修订冲突、源文件保护、RGB／红外坐标、失败采集复核、目录重定位、筛选、导出以及模型准备。静态资源测试通过真实本机 HTTP 核对外置样式和脚本、会话 token 和禁止读取源码／状态文件。

符号链接相关测试在没有权限的 Windows 环境可能跳过，另有模拟链接的导出保护覆盖。模型 `--check` 只读校验大小与 SHA-256，不联网或自动修复。

## 浏览器

需要 Node.js、Playwright 和可用的 Chrome、Edge 或 Playwright Chromium。共用的 `tests/browser/support.cjs` 优先读取 `PLAYWRIGHT_MODULE`，随后尝试本地 playwright 安装及 Codex 缓存路径；浏览器可用 `CHROME_PATH` 指定。

先启动独立的合成成果服务：

```powershell
.\.venv\Scripts\python.exe -B tests/fixtures/browser_export_fixture.py
```

保持该终端开启，在另一终端运行（导出测试的夹具路径以服务启动输出为准）：

```sh
node tests/browser/browser_review_navigation.cjs http://127.0.0.1:8792
node tests/browser/browser_failed_review.cjs http://127.0.0.1:8792
node tests/browser/browser_preview_brightness.cjs http://127.0.0.1:8792
node tests/browser/browser_native_picker.cjs http://127.0.0.1:8792
node tests/browser/browser_camera_progress.cjs http://127.0.0.1:8792
node tests/browser/browser_layout.cjs http://127.0.0.1:8792
node tests/browser/browser_export.cjs <启动时显示的临时root路径>
```

前五项模拟接口验证导航、失败复核、亮度、选择器和相机进度；布局检查读取合成成果；导出测试只修改该临时成果。测试截图统一放在 `tests/artifacts/`，可用 `BROWSER_ARTIFACTS` 指定支持该参数的脚本输出位置。测试完成后 Ctrl+C 停止夹具服务并清理临时目录。

RGB／红外任务端到端验证使用另一套合成数据：

```sh
python -B tests/fixtures/browser_input_modes_fixture.py
node tests/browser/browser_input_modes.cjs <启动时显示的临时root路径> http://127.0.0.1:8793
```

真实 SAM 回归需要自行指定一份可读的采集目录，不包含在常规回归中：

```sh
python -B tests/fixtures/browser_fixture.py --capture <单次采集目录>
node tests/browser/browser_workflow.cjs <启动时显示的临时root路径>
```

该夹具复制采集到临时目录后执行，不写入原采集。浏览器测试应使用夹具服务，避免将测试脚本指向真实工作进度。

## 验证范围

语法检查与模拟接口测试不能证明模型分割精度；几何数值回环也不等于相机物理标定精度。平台脚本、系统窗口和硬件推理以对应环境的实际运行结果为准。目录整理沿用已有功能行为，不重新训练或下载模型。

2026-12-05 的目录整理验证：79 项后端测试中 77 项通过、2 项因 Windows 符号链接权限跳过；12 个 JS/CJS 文件语法检查通过；模型 43 个文件离线校验通过。自动切图、失败复核、亮度、目录选择、相机进度、导出、RGB／红外任务共 7 组浏览器流程通过。

已知原有布局问题：browser_layout.cjs 在合成成果的 1280×600 窗口下检测到右侧面板内容比可用高度多 15 像素。使用整理前提交的完整 HTML 和 workflow.js 在同一夹具上复现了相同数值；提取前后的 CSS 内容及顺序一致。本次保留原有布局，该项未通过，真实模型浏览器测试也未在本次运行。
