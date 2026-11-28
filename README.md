# Academic Paper to PPT

[简体中文](README.zh-CN.md) · [Installation](INSTALLATION.md) · [Known limitations](KNOWN-LIMITATIONS.md)

Academic Paper to PPT is a local Codex Skill for preparing Chinese or English research presentations. Give Codex a local paper PDF and, where relevant, supplementary PDFs. It reads the evidence, plans the talk, and uses the bundled tools to build editable PowerPoint slides with Speaker Notes. The workflow checks source locations, compares scientific quantities with the reviewed evidence, and uses desktop PowerPoint to export and inspect PDF and slide images.

**v0.3.0-preview.1 is an experimental pre-release.** The stable version remains [v0.1.1](https://github.com/hee902/academic-paper-to-ppt/releases/tag/v0.1.1). A researcher must review the scientific content and final slides before use.

## Quick start on Windows

1. Download the preview ZIP and its SHA-256 file from [GitHub Releases](https://github.com/hee902/academic-paper-to-ppt/releases). Verify the checksum and extract the ZIP.
2. Install into a separate project using [the installation guide](INSTALLATION.md). Windows x64, Python 3.12 and Node.js 24 are required by the installer. Final PDF and PNG export requires installed Microsoft desktop PowerPoint and access to its desktop session.
3. Open that project in Codex and ask, for example:

   > Use $academic-paper-to-ppt with the attached paper PDF and supplement. Prepare a 15-minute English research talk. Preserve the original uncertainty and figure labels, include Speaker Notes, and inspect the PowerPoint export.

The workflow processes papers locally and uses Codex in the current session for scientific review and planning. It does not require a separate model API key.

## What the preview adds

- A reviewed science-to-slide plan, support for supplementary PDFs, and early checks for missing fields required by the layout compiler.
- Source-bound figures, simple editable charts and text, Speaker Notes, and native PowerPoint inspection. Complex figures keep the reviewed source image where reconstruction would lose information.
- Bounded local PPTX edits and explicit cross-file evidence checks. These require source and target identification.
- [Experimental design and evidence controls](references/preview-experiments.md) for supervised runs. Baseline use leaves the extra gates and capacity recovery off.

Five exploratory runs on unfamiliar papers produced complete PowerPoint output on 5 of 10 first attempts and yielded one valid first-draft pair. Some scientific explanations and pages improved locally. Overall first-draft quality gains remain unverified. Human evaluation, venue projection and manual editing-time studies have yet to be conducted. See [known limits](KNOWN-LIMITATIONS.md).
