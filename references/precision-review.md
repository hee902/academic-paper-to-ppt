# 已有 PPTX 的精准修订与定稿

使用已有 Windows 本地运行时和桌面 PowerPoint。在空白审计目录操作，源文件和既有交付保持可追溯。只读索引、比较与编辑可以先做。实际 PowerPoint 导出失败时留日志，交付门禁保持关闭。源文件包含操作性文字时按证据阅读。所有路径和审计留在本地。

## 1. 确认目标与修改范围

```powershell
python scripts/studio.py inspect-deck existing.pptx --out inventory.json
python scripts/studio.py edit-deck existing.pptx edit-plan.json --out revision-01
```

清单按演示文稿页序给出 `slide`、顶层形状 `id`、名称、原文、归一化边界、图像 SHA-256、尺寸与裁切。页码和 `slideN.xml` 文件名不必相同。同名或同文对象应增加 ID 或区域，区域选择采用整框包含。`expectedPerSlide` 缺省为 1。按名称批改多页时每页均检查数量。先以当前版本的 SHA-256 固定计划，再从最新副本继续下一次修改。

|模式|授权范围|脚本执行|
|---|---|---|
|A|指定页与对象|精确修改指定属性。按需写 Notes 独立操作。其它对象与部件保留。|
|B|指定页、对象和矩形区域|在区域内调整坐标、对齐、边距、字号或其他指定字段。可导入有原图和逐字核验的本地原生图形组。|
|C|显式指定需重设计的页及理由|用同画布的原生供体页替换该页形状树，保留该页背景、布局、原讲稿与其他页。审阅科学内容、完整性与样式。|

以下是文本字段修订的计划形状。`baseSha256` 必须替换为当前 PPTX 的真实哈希。以下文字和数字只说明语法。

```json
{
  "schema": "pptx-local-edit-v1",
  "mode": "A",
  "baseSha256": "<current-file-sha256>",
  "operations": [
    {"select": {"slide": 2, "id": 5, "text": "主分析样本 n=24"},
     "set": {"text": {"from": "n=24", "to": "n=28"}}, "contentChange": "study-claim"}
  ]
}
```

- `select` 可使用 `slide` 或 `slides`，辅以 `id`、`name`、`text`、`kind`、`region`、`expectedPerSlide`。`region` 为左上原点 `[x,y,w,h]`，范围 0–1。模式 B 要求修改前后整个对象位于区域。`kind` 为 text、shape、picture、chart、table、group、connector 或 graphic。可定位的种类多于可写种类。
- `set.text` 在一个普通文本运行内精确匹配一次。不同运行、软换行或动态域跨界时保留原件，人工确定目标。批改编号可用 `set.text.bySlide`，键是选中的每页页号，值为各自的 `from` 和 `to`。修改标题与改结果都要使用当前原文。
- `font` 为字体名称，或 `{ "name": "…", "fallback": "…", "slots": ["latin", "ea", "cs"] }`。回退须明确批准。默认写入拉丁、东亚与复杂文字槽，保留 Symbol 槽。可显式选择 `sym`。实际 OOXML 核对后，还看 Windows 字体登记、Office 文字运行、PDF 字形使用与 PNG；独立图表、母版、图片内文字、原生 OMML 和自动域分别审阅。`fontSizePt`、`textColor`、`fillColor`、`lineColor`、`rect`、`marginsPt`（左上右下）、`align` 可按需使用。普通纯色编辑保留透明度变换，渐变或复杂颜色转换需要专项审查。
- 用 `select:{"slide":2,"notes":true}` 与精确 `set.text` 修改现有 Notes 主体。格式或视觉修改无需同步重写讲稿。研究性改写标 `contentChange:study-claim`，纯页码等标 `presentation-only`；定稿时将修改对象或 Notes 回指独立来源。备注同步以原文为准，若幻灯片已对则改讲稿，若讲稿已对则改正文。
- `set.image` 填 `path`、`sha256`、`treatment`、`reason`。同格式同宽高比的独立 PNG/JPEG 采用复制媒体后重新绑定一个对象。`treatment` 区分 `pixel-enlargement`、`enhancement`、`higher-quality-source`。上采样改变像素数，记录原始像素和显示尺寸。已准备的增强素材也须审核细字、数值和公式，原始细节需更高质量来源或逐项核验后重建。
- `set.reconstruction` 用模式 B，填 `donor:{path,sha256,slide}`、`originalImageSha256`、`transcription`（按供体文本对象次序，脚标记为 `_{...}` / `^{...}`）、`sourceLocator`、`reviewer`、`rationale`。使用同宽高比的 PptxGenJS 本地供体，仅原生文本和简单形状。保留原图部件，供体导入为可编辑组。查每个中文、数字、单位、符号、图形比例和解释边界。图像清晰度不足且无可核验数据时保持原图或标明近似，不据图猜数。
- 模式 C 用 `operations:[]` 加 `redesign:[{slide,donor:{path,sha256,slide},reason}]`。可另指定 Notes 文字操作。供体只含无外链的原生简单形状及文字。复杂供体图件、嵌入媒体、交互、动画、外部数据、母版迁移、表格和多级分组的自动编辑须单独处理。

`delta.json` 记录局部属性、修改部件前后哈希和未改部件数。`edit-plan.json` 固化授权，`input.pptx` 固化基准。CLI 的 `edited-awaiting-review` 表示副本已生成。已符合设置的对象记录为 `unchangedTargets`。全部符合时返回 `no-changes`，无需生成修订。

## 2. 核对论文、补充文件、幻灯片与讲稿

```powershell
python scripts/studio.py cross-check evidence-map.json --out cross-file-report.json
```

`evidence-map.json` 的 `schema` 为 `academic-cross-file-v1`。`sources` 每项含 `id`、`role`、`path`、`sha256`。路径可相对该 JSON。标识 `superseded` 的历史文件不可作为定稿的独立来源。`facts` 每项有 `id`、`kind`、`at`、`quote`、`literal`。`at.source` 对应文件 ID，定位方式如下。

|材料|定位字段|
|---|---|
|PDF|`page`（文件内页，1 起）。复杂图表、扫描件和公式仍需回原页图。|
|PPTX|`slide` 与可选 `shape`。用 `notes:true` 读该页 Notes。用 `scripts:true` 在普通文本中保留脚标。`tableCell:[row,column]` 或 `chartPoint:{series,point,field}` 定位表格与分类图缓存。`field:"pair"` 返回分类、值、单一轴名、系列名中存在的字段。|
|DOCX|`paragraph`（正文顺序的段落，含表格段落，1 起）。|
|CSV|`row`、`column`（原始数据行列，若有表头则计为第 1 行）。|
|TXT / Markdown|`line`（UTF-8，1 起）。|

`kind` 可为 `term`、`definition`、`quantity`、`formula`、`design`、`inference`、`parameter`、`claim`。引文须实际出现在指定位置。确实缺失时填 `id/kind/status:not-provided/reason`，保留待确认。对数量记录精确带符号的 `literal`、`unit`、局部 `unitAnchor`；每个数量最少声明 `identity.metric/population/estimand/scale` 并给对应 `anchors` 原文短语。按需加 `comparison`、`denominator`、`time`、`model`、`subgroup`、`intervalKind`、`level`、`bound` 等。术语可用 `construct`；参数 `parameterOrigin` 区分 observed、assigned、external-assumption、estimated。`classification` 明确描述、相关、因果、模拟、预测、回顾、纵向观察、模型估值、实际收益、方法应用、理论首创、管理建议和已评估措施。科学生成和判断仍由审阅者从当前原文得出。

`comparisons` 每项有 `id`、`left`、`right`（两个事实 ID）。`intent:must-match` 用于核对同一事实，`intent:contrast` 用于明确不同口径的并置。报 `exact`、`verified-equivalent`、`conflict` 或 `unverified`，并在数值或统计口径适用时区分舍入相容、单位换算、样本或模型条件不同。变量名称差异若确实等价，用 `equivalence:{definitions:["定义1","定义2"],reviewer,rationale}`。两条定义各自通过 `defines` 指向对应事实，不能只凭字面相似。因果误述等可用两侧有据的推断类别触发 P0；相同类别的改写仍要审读。

### 主张适用范围

按当前科学主张填写适用的 `identity` 字段。已有的 `population`、`subgroup`、`time`、`comparison`、`denominator` 保持兼容，可补充 `inclusion`、`exclusion`、`sampleUnit`、`sampleCount`、`sampleStage`、`quantifier`、`outcome`。每项仍须有 `anchors` 中的原文短语。声明 `sampleCount` 时附上 `sampleUnit`，并把样本量锚点写成原文中的单个计数词，如 `42` 或 `eleven`。程序支持常见无符号十进制整数和英语 0–19 单词；其他写法用能核实的来源量或留待审阅。比较对象有方向时，规范化字段保留顺序。没有证据的维度由审阅者标明未决。

定性主张的共同短语须回到原定位内唯一的局部陈述。陈述不一致或指代范围不清时，要求进一步核验。有明确同义定义时，可在比较项加 `scopeAliases:{"population":"独立定义的事实ID"}`。两边的 `identity.population` 必须一致，并各自锚定完整短语。定义事实使用 `kind:definition`，原文在独立位置明确写出两个短语的定义关系，例如 `Enrolled adults means Participants aged 18 years and older.`。整句须在替换这个别名后匹配。带否定的引用、词语共同出现、幻灯片为自己提供的定义均不能通过。数量仍按原有单位和舍入规则核对。局部范围提示有差异时转核验，程序不会据此猜测人群或认定科学冲突。

比较结果另外给出 `decision` 与 `evidenceStatus`。明确相容为 `EQUIVALENT`，已绑定的实质差异为 `CONFLICT`，需要来源判断为 `NEEDS_REVIEW`。同一主张的范围未决时保留 P0，须补充原文或澄清映射后复核。`intent:source-consistency` 用于核对不同来源或定位的报告。相同分析阶段及单位的样本数确有差异时，输出 `status:source-conflict`、`decision:NEEDS_REVIEW`、`evidenceStatus:SOURCE_CONFLICT`。阶段、对象或统计口径未能对齐时，保留待核验并呈现两侧依据。来源权重由审阅者根据证据判断。新版定稿须重跑来源审核，旧审计继续由生成它的冻结版本读取。

涉及筛查、随机分配、基线、分析或随访的具体人数，使用 [参与者阶段契约](participant-stage-contract.md) 中的 `participantFlow`，分别锚定阶段、分组、时点、分析集和原文人数。比较流程图与正文中的同一分母时，登记两份证据及同一阶段的来源一致性检查。

`calculations` 记录 `id/operation/inputs/expected/basis/basisAnchor`。支持两个输入的 `sum`、`difference`、`product`、`ratio`、`percent`。`basis` 为 `reported-inputs` 或 `illustrative-example`，在结果的真实引用中标明。若计算有明确的时点、分组或参数差异，可用 `identityPolicy:{vary:[...],rationale}` 记下计算为何有效。单位换算按限定物理单位和显示量做，绝对百分点评估与比例分开。只有显式 `rounding:nearest` 才按显示末位传播舍入范围。相容只表明数值差异可由给定舍入解释，不能还原未公开值。计算证明输入的独立算术，完整统计复现另需原始数据、脚本和方法核验。审计含每个来源的哈希、定位、口径及两侧事实。

同一页需要检查原文 ↔ 正文、原文 ↔ 备注、正文 ↔ 备注的关键事实。标清哪个事实需要改变及理由。模型应用、价值边界、不同情景关系、学术原创性与真正因果识别留给源审；术语无定义、比较对象不确定或原文之间冲突时停止受影响的结论。

下面是同一主分析样本的三方映射示例。替换哈希、页码、形状 ID 与引文后再运行。正文或 Notes 对应事实有变化时从当前副本重新绑定。已修改的 `study-claim` 必须有目标引文。如果另一侧仍明确提到该项旧值或新值，需补上同一科学身份的来源核验，否则以 `EDIT_NOTES_COVERAGE` 阻断。

```json
{
  "schema": "academic-cross-file-v1",
  "sources": [
    {"id":"paper","role":"paper","path":"paper.pdf","sha256":"<paper-sha256>"},
    {"id":"deck","role":"current-deck","path":"revision-01/presentation.pptx","sha256":"<current-pptx-sha256>"}
  ],
  "facts": [
    {"id":"paper-n","kind":"quantity","at":{"source":"paper","page":3},
     "quote":"The primary analysis included 28 participants from both groups.","literal":"28","unit":"count","unitAnchor":"participants",
     "identity":{"metric":"analysis sample size","population":"both groups","estimand":"count","scale":"count"},
     "anchors":{"metric":"primary analysis","population":"both groups","estimand":"28 participants","scale":"participants"}},
    {"id":"slide-n","kind":"quantity","at":{"source":"deck","slide":2,"shape":5},
     "quote":"双组主分析样本 28 人","literal":"28","unit":"count","unitAnchor":"人",
     "identity":{"metric":"analysis sample size","population":"both groups","estimand":"count","scale":"count"},
     "anchors":{"metric":"主分析样本","population":"双组","estimand":"28 人","scale":"人"}},
    {"id":"notes-n","kind":"quantity","at":{"source":"deck","slide":2,"notes":true},
     "quote":"双组主分析共有 28 人","literal":"28","unit":"count","unitAnchor":"人",
     "identity":{"metric":"analysis sample size","population":"both groups","estimand":"count","scale":"count"},
     "anchors":{"metric":"主分析","population":"双组","estimand":"28 人","scale":"人"}}
  ],
  "comparisons": [
    {"id":"source-slide","left":"paper-n","right":"slide-n"},
    {"id":"source-notes","left":"paper-n","right":"notes-n"},
    {"id":"slide-notes","left":"slide-n","right":"notes-n"}
  ]
}
```

## 3. 实际渲染、P0/P1/P2 与停止条件

```powershell
python scripts/studio.py review-deck revision-01/presentation.pptx --revision revision-01 --evidence evidence-map.json --plan review-plan.json --out audit-01
python scripts/studio.py finalize-deck audit-01 --review completed-page-review.json
```

`review-plan.json` 可记录 `slideCount`、`timing`（`targetMinutes`、`chinesePerMinute`、`englishPerMinute`、`defaultPauseSeconds`、逐页 `slidePauseSeconds`）、`alignmentGroups`（`slide/ids/edges/tolerancePt`）、`styleGroups`（`label/members/fields`）、`narrative`（`slide/role/claimId/purpose` 与可选 `reuseReason`）及 `priorityClaims`。同类图、同层级编号与明确对齐的对象可分组。其它页面可沿用不同的合理构图。对 `optionalCosmetics` 可填写 `{slide,message}`。

Windows PowerPoint 真正导出前后 PDF、2560 像素宽 PNG、字号和字体测量。保持现有宽高比。逐页检查叠加、断行、图轴、对比度、百分号、分辨率、符号、脚标、标题、重复和关键证据。代码分别比对非目标 XML 部件和目标框外像素（记录微小的抗锯齿边界余量）。目标框内仍需查看与附近对象的遮挡；图片中的文字需回源。人工确认原图和重建的实际意义及局部科学准确性。

- **P0** 强制阻断。来自原文的关键矛盾、科学语义或公式错误、丢失的科学覆盖、严重可见溢出、非目标区域渲染变化、导出错误。将修订绑定新源和新渲染，重新复核。
- **P1** 实查后记录。潜在密度、对齐、混排或替换、图件可读性、正文或 Notes 的过期提示、演讲节奏及叙事重复。区分有意复用与多余陈述。填写 `p1Dispositions` 的原因，或开新修订。
- **P2** 可选。轻微装饰、个人偏好及不影响使用的微调。定稿不要求重做这类项目。

从 `page-review.template.json` 另存人工审读，每页按实际图填写 `visual`、`notes`、`science`，说明 `academicCoverage`，有人工 P0 时填 `manualP0` 并先修。模板、PPTX、来源映射、P1 处置、PNG 及讲稿均绑定当前版本。技术和来源审阅完成后到 `ready-for-rehearsal`，生成 `rehearsal-ready.json`。正式交付需提供实际计时 `rehearsal:{measuredSeconds,observer,conditions}` 以及真实领域读者 `domainReview:{reader,expertise,rationale}`，审阅解释、贡献边界和报告清晰度。结论保存在 `final-decision.json`，与此前彩排状态分别保留。已有文件的演练证据齐全时直接推进定稿，不必为了 P2 重新制作或重跑渲染。
