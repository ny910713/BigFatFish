# WebView2 UI 原型

本目录是 BigFatFish 的 WebView2 UI 原型；页面直接使用 `design/UI`
设计稿的 DOM/CSS，按 960×740 设置窗口裁切，目标是与设计稿逐像素一致。

- `status.html`：宠物状态页（从 `settings-overview.html` 提取窗口本体）。
- `preview-status.png`：960×740 页面预览截图。
- `preview-status.bat`：用 Edge 的 Chromium 内核打开交互预览（仅预览，
  尚未接入嵌入式 WebView2 宿主）。

当前页面只包含视觉与演示交互（按钮点击显示预览提示），真实数据、窗口
最小化/关闭、设置项保存等将通过 WebView2 JS bridge 由 Python 宿主提供。
