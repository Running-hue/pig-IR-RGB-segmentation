# 项目文档

更新于 2026-12-05（北京时间，UTC+08:00）。

| 文档 | 内容 |
| --- | --- |
| [ARCHITECTURE.md](ARCHITECTURE.md) | 整体架构、目录树、模块职责、接口和数据流；包含本次路径迁移表 |
| [CHANGELOG.md](CHANGELOG.md) | 按日期倒序记录项目更迭、验证结果和迁移事项 |
| [DEPLOYMENT.md](DEPLOYMENT.md) | 环境安装、固定模型、校验、Windows／Mac 启动和迁移 |
| [USAGE.md](USAGE.md) | 分割、筛选、分相机掩码复核、保存与导出操作 |
| [TESTING.md](TESTING.md) | 单元测试、浏览器回归和临时测试产物 |
| [AUTOMATIC_COMPARISON.md](AUTOMATIC_COMPARISON.md) | 自动分割与筛选开关的实验对照记录 |
| [ITOF_AUTOMATION.md](ITOF_AUTOMATION.md) | 中央目标 iToF 深度提示、48 张真实对照、邻猪误分修复和效果评估边界 |

首次使用先看部署和使用指南，修改代码先看架构和测试说明。查最近改动请看变更日志。

维护约定：功能或目录发生变化时同步更新相关说明，并在 `CHANGELOG.md` 顶部追加北京时间、改动内容、验证结果和需要调整的路径。日期无法考证的历史内容保留原记录，不补造具体时间。实验报告与日常变更日志分开保存。
