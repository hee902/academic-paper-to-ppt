# Academic Paper to PPT

[English](README.md) · [安装指南](INSTALLATION.md) · [已知限制](KNOWN-LIMITATIONS.md)

在 Codex 工作项目中提供论文 PDF 和可选附录，并调用 `$academic-paper-to-ppt`。工作流支持中文和英文报告，从原文审读、证据定位、分镜和讲稿规划，到可编辑 PPTX、Speaker Notes 以及 Windows 桌面 PowerPoint 的实际 PDF 和逐页 PNG 导出。

**v0.3.0-preview.1 是实验性预发布。** [v0.1.1](https://github.com/hee902/academic-paper-to-ppt/releases/tag/v0.1.1) 继续作为稳定版本。报告进入正式使用前，由研究者核验事实、统计解释和实际呈现。

1. 从 [GitHub Releases](https://github.com/hee902/academic-paper-to-ppt/releases) 下载预发布 ZIP，核对 SHA-256 后解压。
2. 按[安装指南](INSTALLATION.md)在独立项目安装。安装器要求 Windows x64、Python 3.12 和 Node.js 24。实际 PDF/PNG 导出需要本机桌面 PowerPoint。
3. 在该项目的 Codex 会话里提供本地文件后，可这样调用：

   > 请使用 $academic-paper-to-ppt，根据这篇论文与补充材料制作 15 分钟中文组会报告，保留比较基准、区间和推断边界，提供讲稿并检查 PowerPoint 实际出图。

重要量值关联审核过的原文、表或图。复杂科研图优先保留原件、图例与不确定性。文字、简单图表和形状可按支持范围编辑。基础科学和排版核对保留，实验性机制见[使用方法与开关](references/preview-experiments.md)。

五轮陌生论文探索累计 10 次首次生成，其中 5 次完成真实 PowerPoint 输出，形成 1 对有效首稿。已有局部科学表达和视觉设计改善，整套首稿质量优势仍缺少证据。真人评审、现场投影和人工修改工时还未完成。
