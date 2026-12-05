# 本地输出

这里集中保存与应用源码无关的生成文件。除本说明外，本目录内容由 Git 忽略。

`image-edits/` 归档此前应用户要求生成的三张图片：

- `middle-row-removed.png`：删除选中行的版本。
- `middle-row-removed-compact.png`：进一步压缩行间距的版本。
- `columns-compacted.png`：按红框裁除两列间空白的最终版本。

这些图片不是工作台页面资源，应用不会读取它们。分割成果和原始数据仍以工作台选择的实际目录为准，本次归档不会移动数据集。浏览器测试截图统一写入 `tests/artifacts/`。
