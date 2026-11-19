# 发布、核验与回退

> 发行只覆盖所有者逐次授权的仓库、版本和操作。

本文件面向 `hee902/academic-paper-to-ppt` 的维护者。

## 发布前门禁

1. 只在独立发行工作区维护本仓库；内部V2.2正式基线及生产环境保持不变。不上传工作区父目录、私人论文、数据、成稿、讲稿、本地审计、凭据、运行时或缓存。
2. 审查LICENSE、THIRD_PARTY_NOTICES、锁文件、根SKILL.md、安装器和有日期的验证记录。保留未验证平台/研究类型及原图编辑边界，不把稳定发行状态当作科学能力认证。
3. 文档修改后重新生成package-manifest.json、ZIP和SHA256SUMS.txt，核对发行清单中的全部文件（v0.1.1 为 100 文件）、独立安装、Codex识别、受影响回归及公开发布扫描。任何失败先停止，不接受旧ZIP或旧摘要。
4. 检查全部分支、标签、可达提交和历史文件；作者/提交者使用GitHub noreply，许可归属信息保留。未授权公开的个人信息或服务器残留引用未处理前不公开。改写分支不等于服务器旧提交已清除，旧视图需单独检查。
5. 冻结确切提交、树、ZIP和摘要；提交及tag须绑定同一载荷。已有仓库不重新初始化，不覆盖无关更改；只使用经授权的本仓库最小权限认证，不把凭据写入源码、日志或remote URL。

## 正式发布

1. 门禁通过后推送冻结提交至 `main`，为新版本创建真实标签，并核对标签解析的完整提交 SHA。
2. 核对公开仓库现有可见性及历史标签、Release 与附件。
3. 新建 Release 草稿并选择真实标签。仅上传对应版本的 Skill ZIP 和 `SHA256SUMS.txt`。核对服务器摘要后将稳定版本发布为 Latest，Pre-release 设为 false。
4. 使用不带账户凭据的请求检查仓库、README、正式Release及两份附件可访问；下载后重新计算SHA-256。GitHub自动Source code ZIP与发行ZIP不能混用摘要。
5. 从公开固定版本在全新项目安装；核对清单、Codex名称/描述、依赖检查与实际合法公开论文的A–F、PowerPoint PDF/PNG、Notes和逐页审阅。新测试使用新运行，不拿前序成功产物代替。
6. 公开安装或制作测试失败须立即记录实际状态、影响与修复办法；不要宣称全部通过。维护者验收报告和用户本地论文输出留在发行源码外。

## 版本与回退

保留先前ZIP、摘要和已验证提交。更新先安装到新项目，拒绝覆盖既有Skill或论文输出。已发布的标签与载荷须按版本保留；需要后续版本时另获授权。回退使用已封存的确切版本，不触碰内部双论文基线。

参见[GitHub Release文档](https://docs.github.com/en/repositories/releasing-projects-on-github/managing-releases-in-a-repository)和[Codex Skills说明](https://developers.openai.com/codex/skills/)。
