# 实验设置与可安装范围

主入口 `scripts/studio.py` 使用本包根路径、固定依赖和当前运行目录。正常启动不会启用下面的运行级试验字段。测试和案例数据彼此独立，`tests/` 内容使用合成探针，不作为科学批准。

在复制的未完成运行上由操作人主动配置，先读相应模块的结构与失败示例。每次提交更新有关的科学审核和文件哈希。以常规流程重新进入 `check-plan`、`design`、`build` 和 `qa`。F 审查均以实际渲染为准。不要把样例模板标记为已审核。

| 可选能力 | 启用与使用 | 回退和验证边界 |
|---|---|---|
| 科学关系路由 | 在经审核的 C 页使用 `layout: auto` 和 `visual.designDecision`，指定 `version: scientific-relations-v1`、受支持的 `relation`、阅读任务及回退。字段由关系决定。参见 [关系契约与版式](../scripts/studio_core/visual_decisions.py)。 | 移除决定后，重新选定常规科学任务、映射字段并审核 C。没有全局自动理解内容或版式优越性保证。 |
| 共同必显科学完整性 | 为本次运行锁定 `B/mandatory-completeness.json`；`run.json.sharedScientificCompleteness` 提供版本和合同哈希。参见 [契约及判据](../scripts/studio_core/claim_completeness.py) 与 [合成用例](../tests/test_claim_completeness.py)。 | 逐项区分计划和真正呈现。语义歧义须复核，不能只靠 Notes。 |
| 证据载体保留 | 显式设置 `run.json.experimentalEvidencePreservation` 为 `scientific-evidence-preservation-v1`，提供绑定当前审核的 `C/evidence-preservation.json`。[实现](../scripts/studio_core/evidence_preservation.py) | 检查特定文字、原图载体，不替代主张完整性或真实可读性。 |
| 有界容量恢复 | 显式设置 `run.json.experimentalLayoutRecovery` 为 `evidence-aware-layout-v1`，提交绑定计划与审阅 SHA-256 的 `C/layout-capacity.json`。[实现](../scripts/studio_core/layout_capacity.py) | 安全几何调整耗尽时回到 C。科学文字及已审核的源图不得删改。 |

通用实验接口与现有 C/D/E/F 共用同一生成器。外部历史实验编排脚本、论文、参与者材料和生成结果均不随包发布。
