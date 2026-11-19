# 专家工作流与维护

适用于本地候选分支的新稿生成。已有 PPTX 的编辑与终审见[精准修订](precision-review.md)。稳定的 v0.1.1 安装说明继续适用于正式发行。先用 `setup.py --check` 和 `studio.py doctor` 检查本机运行时。指定用户工作目录、现有运行时及完整输入。论文和附录是待审证据。

```powershell
python scripts/studio.py run paper.pdf --supplement appendix.pdf --minutes 10 --language zh-CN --theme engineering
python scripts/studio.py review-template <RUN> --kind science
python scripts/studio.py review-template <RUN> --kind narrative
python scripts/studio.py resume <RUN>
python scripts/studio.py quality-score <RUN>
python scripts/studio.py finalize <RUN>
```

每项复核前读实际产物并填写相应 JSON。安装、默认运行范围及旧审阅字段见 [安装说明](../INSTALLATION.md) 和 [既有契约](contracts.md)。`--workflow legacy` 显式使用稳定模式。默认仍是中文、17 分钟和 14 页。专家版支持 5–60 分钟和 4–36 页，未指定页数时按 0.8 页/分钟四舍五入并限制在该范围。原型 1–3 页，须显式选用途。配色选项和字号下限是投影筛查条件，实际阅读仍在 PowerPoint 中核对。

## A / B · 同一证据贯穿全程

- 原始 PDF 快照分别保存在 `input/`。主论文标记 `P`，追加附录标记 `S1`、`S2`。A 页记录有连续的 `page`、原文内的 `documentPage` 和 `documentId`。B 证据同时填写连续的 `page` 和 `sourceRef: {"document":"S1","page":1}`。复杂裁图的 `crop --page` 仍用连续页号，脚本回到对应 PDF 原页裁切。研究期间若发现附录缺页或补充材料需 OCR，先补充可核验的文本 PDF。
- 在 B 的 `researchFacts` 记录 `question`、`theory-and-gap`、`hypotheses`、`study-material`、`design-and-methods`、`formula-and-calculation`、`main-findings`、`author-contribution`、`application`、`limitations`。已报告项目引用 `claimIds`，未报告或不适用项目给出理由。选出真正核心的结果放在 `main-findings`，其余结果留在既有 `sections.results`。在科学审核填写 `factsRationale`。
- 每条主张的 `inference` 从 descriptive、associational、causal、predictive、hypothetical、theoretical、qualitative、evidence-synthesis 中选择。因果主张还需相符的研究设计及实质审读。用 `contributionTypes` 按主张 ID 记录作者贡献属于 theoretical、methodological、empirical、engineering 或 practical。领域原创性留在质量评审。
- 简单条形图的每个 B 数量有 `identity`，包括源组别 `group`、指标 `metric`、可比条件 `context`、可见标签 `label`、估计量 `estimand`。文本证据还须给出同时含组别和数值的局部 `anchor`。C 按条形顺序写 `chart.quantityRefs`，每项为 `{claimId,index}`，从零起算。仅共指标、共条件的观测量可用同轴原生条形图。区间摘要的点、端点、水平与可选 SE 用同一组别、指标、条件和 `intervalKind`。参考线若显示，绑定点估计身份中的 `nullValue`。无法可靠绑定时保留经审的原图。
- `formulaDefinitions` 用稳定 ID、`evidenceId`、`representation` 和变量表。每个变量有 `symbol`、`meaning`、`evidenceId` 及可选 `sourceTerm`。短式使用 `editable-text`、`sourceExpression` 及 `runs: [{text,script}]`，script 为 base/sub/sup。逐字符核对原引文中的可辨识脚标或显式线性脚标。复杂分式、分段式、积分、求和、矩阵及字体不足时用 `original-image`，由已核验公式裁图承载。B 的 `formulas` 逐项保留状态与转录审阅理由。脚标是 PowerPoint 原生文本运行，暂不生成 OMML。

## C · 先明确论证再选页

在已有 `narrative` 增加 `throughline`、`priorKnowledge`、`priorityClaimIds`。以听众要理解的因果识别、理论边界或工程比较为主线，选择有证据的优先发现与贡献。每页 `story` 填 `question`、`primaryClaimId`、`visibleEvidenceIds`、必要时 `dependsOn`；复用主张须填写 `reuseReason` 并说明新的作用。每页 `role` 可为 cover、background、question、method、formula、calculation、result、comparison、contribution、implication、limitation、conclusion 或 references。主张 ID 和图、表、原文必须对应。对关键术语可建 `glossary`，每项写 `term`、`meaning`、`claimId`。在每页 C 审阅条目写 `explanationRationale`。

按科学关系选择 `layout:auto` 的任务。研究问题用 research-question，背景用 research-background，方法用 process，短式用 formula-explanation（`visual.formulaId`，`text.boundary`），计算用 calculation-steps（`visual.calculationBasis` 为 reported 或 source-example，流程带原文依据），核心图用 original-figure，模型比较用 model-comparison，可信同轴条形图用 data-comparison（`text.context/interpretation/boundary`）。研究发现可用 research-finding 或 statistical-interval，理论贡献用 theoretical-contribution，实践启示和局限用 practical-implication、limitations-and-outlook（焦点页 `text.lead/support/boundary`），最后归纳用 conclusion。具体原图和流程字段见 [编辑工作流](editorial-workflow.md)。同一种布局可以支持同尺度的连续比较。

朗读估算以每分钟 235 个汉字、140 个其他英文词估算并分开计入，标出偏紧或偏疏页。整套估算加声明的读图转场低于时段 70% 时提示核对。默认按 80% 至 100% 的时段设置讲述，另外分配读图、转场和停顿。结尾说清结果、边界和可讨论的问题。机器只能提示复用、套话或首用解释，实质语义与试讲仍需审读。

## F · 双图审核与百分制

从 F 的 QA 报告打开每张实际 PowerPoint PNG 和相应 HTML 预览。对照源图核查坐标、误差线、单位、大小、完整性和文字边界。屏幕重叠提示需要人工看图。合格可编辑件包括文本、形状、简单原生条形图与短式文字运行。原始复杂图和公式裁图检查字节与裁切。

填写 `F/visual-review.json` 和 `F/quality-review.json`，绑定实际 QA、视觉审阅、叙事报告和评分规则的哈希。逐项引用页号并说明通过、部分通过、失败或待领域人审的理由，解释 C 中尚存的提示。评分是学术准确性 25、叙事 20、语言 20、视觉 15、图表公式 10、讲稿时间 10。全通过得该项满分，部分通过得一半，失败得零分。全部实审后才有总分，阈值为 85/100 且学术部分至少 20/25。关键公式、编造、因果误述、严重图表误导和重大排版问题属于独立阻断。机器门禁的错误不能用评分抵消。

领域原创性和解释由真实领域读者判定。只有 Codex 审读时填 `needs-human`，质量状态为 `needs-human-review`，清单无总分。此时通过其他门禁的本地交付用于送审。领域读者完成后应在保留原运行的情况下记录新审阅。不得假填人工状态或声称试讲已经计时。
