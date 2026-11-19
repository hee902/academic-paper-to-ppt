# Participant Flow Integrity · dev.4

`academic-cross-file-v1` 的 `facts` 可为以人为单位的 `quantity` 添加 `participantFlow`。每项人数单独绑定真实原文中的整数、人数词和可定位的阶段陈述。下例是合成数据。

```json
{
  "id": "paper-flow",
  "kind": "quantity",
  "at": {"source": "paper", "page": 2},
  "quote": "At allocation in both arms, 48 participants were randomized.",
  "literal": "48",
  "unit": "count",
  "unitAnchor": "participants",
  "identity": {"metric": "participant denominator", "population": "trial cohort", "estimand": "count", "scale": "count"},
  "anchors": {"metric": "48 participants", "population": "participants", "estimand": "48 participants", "scale": "participants"},
  "participantFlow": {
    "study_id": "trial-1",
    "population": "trial cohort",
    "stage": "randomized",
    "reported_stage": "randomized",
    "count": 48,
    "group": "all arms",
    "timepoint": "initial allocation",
    "analysis_set": "not-applicable",
    "anchors": {"group": "both arms", "timepoint": "allocation"}
  }
}
```

## 字段与判定

|字段|用法|
|---|---|
|`study_id`、`population`|由证据映射给出研究稳定 ID 和人群。后者与 `identity.population` 一致，并回指局部引文。不会从标题、数字或缩写猜测研究身份。|
|`stage`、`reported_stage`|规范阶段选 `assessed`、`eligible`、`randomized`、`allocated`、`received_intervention`、`baseline_evaluable`、`analyzed`、`completed`、`lost_to_follow_up` 或 `unknown`。保留精确原文阶段名称。专有名称可以保留，无法在人数所在短句中核实其阶段时写 `unknown` 或保留待核验。|
|`count`|确切非负整数，与已定位 `literal` 一致。计划样本、区间、模糊人数、没有局部单位的数字不确认为实际人数。小数、比例和完成率属于其他统计量。|
|`group`、`timepoint`|使用可复查的组/总体与时点 ID，每项以 `anchors` 中的原文短语支持。允许 `unknown`，会进入复核。完成干预与完成全部随访应各自映射到实际时点或事件。|
|`analysis_set`|用研究内稳定的分析集 ID，按需要区分结局或亚组，例如 `modified_itt:primary`。`anchors.analysis_set` 保留来源名称。已知 ITT、mITT、PP 的字面类别须相容。允许自定义命名集和 `unknown`。不适用于分配等非分析阶段时可用 `not-applicable`。相同名称本身不能建立相同纳入规则。|
|`relations`|可选数组。每个关系为 `{"stage":"randomized","relation":"subset-of","anchor":"…"}`，还可填 `disjoint-from`、`same-cohort-as`。用原文明确支持的关系，程序保存关系和定位，不从关系复制或推算人数。|
|`source_locator`|由报告从事实的 `at` 及已验证的文件 SHA-256 生成。正文、PPTX 形状、Notes 等使用自身位置。图内数字没有可靠文本层时，先看原始页图，再用单独标识的逐项转录并保留 PDF 页、图号、原图及转录哈希。|

完全映射且同一研究、对象、阶段、分组、时点和分析集的确切人数一致时，原有单位、锚点和范围门禁均满足才输出 EQUIVALENT。同一明确范围和阶段报出不相容的两个人数时，原文对展示稿报 CONFLICT / P0。比较的实际阶段或分析集不同、映射不充分或仍有待判断的限定时，输出 NEEDS_REVIEW。用 `must-match` 时需 P0 复核，`contrast` 的有意跨阶段比较保留独立上下文。

把正文和流程图的矛盾分别绑定为事实，通过 `intent: "source-consistency"` 明确比较。确切范围一致但来源人数冲突时，产生 `SOURCE_CONFLICT / NEEDS_REVIEW / P0`。已映射的同一人数即使出现在其中一份材料，相关展示稿也会停在 P0。由研究者按版本与原文澄清，避免按出现次数决策。

旧清单仍可读取。对数量、人数单位和阶段词都明确的旧资料，程序检查数字所在局部陈述和相应的完整句子是否指向同一阶段、分组、时点和分析集。只识别有限的字面短语。发现变更或无法绑定即暂停。两边都缺少可识别阶段的未标记旧事实没有自动取得阶段核验；应补 `participantFlow`。本契约验证已映射证据，不替代原图审读、研究阶段解释或分析集纳入规则核验。
