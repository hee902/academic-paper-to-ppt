// Authored synthetic test decks. No paper assets, study results or user material.
const path = require('node:path');
const PptxGenJS = require('pptxgenjs');

const folder = process.argv[2];
const colors = { ink: '14323F', secondary: '335865', accent: '19756F', paper: 'F1F5F4', line: 'C7D9D6', white: 'FFFFFF' };
const CJK = 'Microsoft YaHei';

function text(slide, value, objectName, x, y, w, h, extra = {}) {
  slide.addText(value, { objectName, x, y, w, h, fontFace: CJK, fontSize: 20, color: colors.ink,
    valign: 'mid', margin: 0, ...extra });
}

function block(pptx, slide, objectName, x, y, w, h, fill, line = fill) {
  slide.addShape(pptx.ShapeType.rect, { objectName, x, y, w, h, fill: { color: fill }, line: { color: line, width: 0.7 } });
}

function page(slide, n, label) {
  slide.background = { color: colors.white };
  text(slide, label, 'Kicker', .8, .35, 9, .26, { color: colors.accent, fontFace: 'Arial', fontSize: 11, charSpacing: 1 });
  text(slide, `S-${String(n).padStart(2, '0')}`, 'SectionNumber', 11.1, 7.05, 1.38, .26,
    { color: colors.secondary, fontFace: 'Arial', fontSize: 12, align: 'right' });
}

async function generate() {
  const pptx = new PptxGenJS();
  pptx.layout = 'LAYOUT_WIDE';
  pptx.title = 'Synthetic precision editing benchmark';
  const s1 = pptx.addSlide();
  page(s1, 1, 'ACADEMIC STUDIO  /  SYNTHETIC VALIDATION');
  block(pptx, s1, 'HeaderAccent', .8, 1.5, .10, 2.8, colors.accent);
  text(s1, '校准与监测', 'Title', 1.12, 1.57, 9.6, 1.02, { fontSize: 44, bold: true });
  text(s1, 'Calibration and monitoring', 'Subtitle', 1.13, 2.80, 10.1, .65, { fontFace: 'Arial', fontSize: 26 });
  text(s1, [
    { text: '索引 ', options: { fontFace: CJK } },
    { text: 'x', options: { fontFace: 'Arial' } },
    { text: '2', options: { fontFace: 'Arial', subscript: true } },
    { text: ' = αt', options: { fontFace: 'Arial' } },
    { text: '2', options: { fontFace: 'Arial', superscript: true } },
    { text: '   |   CJK / Latin / Greek', options: { fontFace: 'Arial' } },
  ], 'MixedFormula', 1.12, 4.0, 10, .50, { fontSize: 21, color: colors.secondary });
  s1.addNotes(['合成技术样张。先说明设备校准和监测是两个演示场景，再指向脚标和希腊字母。']);

  const s2 = pptx.addSlide();
  page(s2, 2, '01  /  ANALYSIS POPULATION');
  text(s2, '校准试验的分析样本', 'Title', .8, .86, 11.6, .75, { fontSize: 34, bold: true });
  block(pptx, s2, 'Panel', .8, 2.00, 5.52, 2.10, colors.paper, colors.line);
  block(pptx, s2, 'Panel', 6.98, 2.00, 5.52, 2.10, colors.paper, colors.line);
  text(s2, '实验组 24 台', 'ArmA', 1.12, 2.32, 4.72, .55, { fontSize: 23, bold: true });
  text(s2, '对照组 24 台', 'ArmB', 7.30, 2.32, 4.72, .55, { fontSize: 23, bold: true });
  text(s2, '校准流程 A', 'ProtocolA', 1.12, 3.28, 4.72, .41, { fontSize: 18 });
  text(s2, '校准流程 B', 'ProtocolB', 7.30, 3.28, 4.72, .41, { fontSize: 18 });
  text(s2, '主分析样本 n=40 台（双组）', 'AnalysisSize', .80, 4.86, 11.7, .67, { fontSize: 26, color: colors.accent, bold: true });
  s2.addNotes(['主分析样本 n=40 台（双组）。逐组读出设备数，解释这是随机分配的工程校准试验。']);

  const s3 = pptx.addSlide();
  page(s3, 3, '02  /  EDITABLE FIGURE');
  text(s3, '把低清计算示意图转为可编辑对象', 'Title', .8, .85, 11.65, .74, { fontSize: 31, bold: true });
  s3.addImage({ path: path.join(folder, 'diagram.png'), objectName: 'Diagram', x: .8, y: 2.19, w: 6.75, h: 3 });
  text(s3, '校准分数是按规则赋值的示例。', 'DiagramBoundary', 8.00, 2.49, 4.4, .91, { fontSize: 21, color: colors.secondary });
  text(s3, '保留原式与符号。', 'DiagramInstruction', 8.00, 4.01, 4.4, .70, { fontSize: 19 });
  s3.addNotes(['这张示意图演示一条已标注的赋值规则。S = 2×t + 1。请读出符号和公式，说明它是示例计算。']);

  const s4 = pptx.addSlide();
  page(s4, 4, '03  /  MONITORING GROUPS');
  text(s4, '监测组的描述性比较', 'Title', .8, .86, 11.5, .73, { fontSize: 34, bold: true });
  s4.addChart(pptx.ChartType.bar, [{ name: 'Latency', labels: ['A site', 'B site'], values: [18, 21] }],
    { objectName: 'LatencyChart', x: .8, y: 2.1, w: 7.24, h: 3.5, barDir: 'bar',
      chartColors: [colors.accent], showLegend: false, showValue: true, valAxisMinVal: 0, valAxisMaxVal: 30,
      catAxisLabelFontFace: 'Arial', valAxisLabelFontFace: 'Arial', showValAxisTitle: true, valAxisTitle: 'ms' });
  s4.addImage({ path: path.join(folder, 'diagram.png'), objectName: 'OriginalThumbnail', x: 9.36, y: 2.32, w: 2.7, h: 1.2 });
  text(s4, '仅比较监测记录。', 'Scope', 9.36, 4.05, 3, .67, { fontSize: 19, color: colors.secondary });
  s4.addNotes(['这是独立的合成环境监测例。图中是两个点位的平均时延，单位为毫秒。保留描述性结论。']);
  await pptx.writeFile({ fileName: path.join(folder, 'base.pptx') });

  const donor = new PptxGenJS();
  donor.defineLayout({ name: 'FIGURE', width: 6.75, height: 3 });
  donor.layout = 'FIGURE';
  const fig = donor.addSlide();
  block(donor, fig, 'FigureBack', 0, 0, 6.75, 3, colors.paper);
  text(fig, '校准分数 S', 'FigureLabel', .39, .33, 5.9, .58, { fontSize: 24, bold: true });
  text(fig, 'S = 2×t + 1', 'FigureEquation', .39, 1.12, 5.9, .68, { fontFace: 'Arial', fontSize: 35, bold: true, color: colors.accent });
  text(fig, '示例计算', 'FigureScope', .39, 2.23, 5.9, .39, { fontSize: 16, color: colors.secondary });
  await donor.writeFile({ fileName: path.join(folder, 'figure-donor.pptx') });

  const redesign = new PptxGenJS();
  redesign.layout = 'LAYOUT_WIDE';
  const page4 = redesign.addSlide();
  text(page4, '独立授权的替代页面', 'RedesignTitle', .8, .8, 11, .92, { fontSize: 34, bold: true });
  text(page4, '该页仅用于测试整页替换的范围控制。', 'RedesignScope', .8, 2.04, 11, .75);
  await redesign.writeFile({ fileName: path.join(folder, 'page-donor.pptx') });
}

generate().catch(error => { console.error(error); process.exitCode = 1; });
