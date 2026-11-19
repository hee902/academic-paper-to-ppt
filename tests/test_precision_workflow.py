"""Deterministic regressions for local editing and mapped evidence. Synthetic inputs only."""

from copy import deepcopy
from pathlib import Path
import os
import sys
import tempfile
import unittest
from zipfile import ZipFile

from PIL import Image, ImageDraw, ImageFont
from reportlab.pdfgen import canvas

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
from studio_core import cross_file
from studio_core.common import ROOT, WORKSPACE, Blocked, command, sha, write
from studio_core.pptx_edit import EDIT_SCHEMA, font_families, font_key, revise
from studio_core.pptx_inspect import inspect
from studio_core.pptx_parts import Deck, find, shape_meta, text_of, write_package, xml_bytes
from studio_core.pptx_review import compare_pixels, evidence_coverage, finalize_review, plan_screens, revision_record


def fixture_sources(directory):
    directory.mkdir(parents=True, exist_ok=True)
    reports = [
        'Synthetic calibration experiment. Both arms, primary analytic sample: 48 devices after calibration.',
        'After calibration, A site latency was 18 ms in the monitoring sample.',
        'Assigned rule for the illustration: S = 2×t + 1. The input t is observed time.',
        'The recorded monitoring relation is descriptive.',
    ]
    pdf = canvas.Canvas(str(directory / 'paper-synthetic.pdf'), invariant=True)
    for i, sentence in enumerate(reports):
        pdf.drawString(36, 748 - 22 * i, sentence)
    pdf.showPage()
    pdf.drawString(36, 748, 'Supplementary page. This page does not report the analytic sample.')
    pdf.save()
    word = directory / 'questionnaire-synthetic.docx'
    with ZipFile(word, 'w') as archive:
        archive.writestr('[Content_Types].xml', '''<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">
<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>
<Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>
</Types>''')
        archive.writestr('_rels/.rels', '''<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/>
</Relationships>''')
        archive.writestr('word/document.xml', '''<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:body>
<w:p><w:r><w:t>温感单题：请按同一刻度报告当前感受。</w:t></w:r></w:p>
<w:p><w:r><w:t>双项环境指数：取温感和湿感两题的均值。</w:t></w:r></w:p>
<w:p><w:r><w:t>即时温感：和温感单题相同，只记录当前温感一个题项。</w:t></w:r></w:p>
</w:body></w:document>''')
    (directory / 'records-synthetic.csv').write_text('Group,Count\ncomplete,12 devices\ntotal,48 devices\n', encoding='utf-8')
    lines = [
        'Analytic devices in baseline set: 1.24 ms.', 'Analytic devices in end set: 1.11 ms.',
        'Example latency reduction for analytic devices: 0.12 ms.', 'Example latency reduction for analytic devices: 0.06 ms.',
        'Elapsed exposure in matched devices: 2 min.', 'Elapsed exposure in matched devices: 120 s.',
        'Adjusted sample parameter: odds ratio 1.60 in matched units.', 'Adjusted sample parameter: log odds 1.60 in matched units.',
        'Difference for analytic units: 95% CI upper bound 3.0 ms.',
        'Difference for analytic units: sensitivity range upper bound 3.0 ms.',
        'Example proportion complete in monitored devices: 25%.',
        'The recorded monitoring relation is causal.', 'Explicit contrast report: range 18-21 ms in both units.',
        'Original equation for the prototype: x_{2}=αt^{2}.', 'Copied equation for the prototype: x^{2}=αt_{2}.',
        'Independent device measurements: mean 4 kg in audited group.',
    ]
    (directory / 'supplement-synthetic.txt').write_text('\n'.join(lines) + '\n', encoding='utf-8')


def fixture_decks(directory):
    font_path = Path(os.environ.get('SystemRoot', r'C:\Windows')) / 'Fonts/msyh.ttc'
    for label, factor in (('diagram', 1), ('diagram-high', 5)):
        image = Image.new('RGB', (216 * factor, 96 * factor), '#F1F5F4')
        draw = ImageDraw.Draw(image)
        for text, y, size, color in [('校准分数 S', 10, 13, '#14323F'), ('S = 2×t + 1', 35, 19, '#19756F'),
                                     ('示例计算', 69, 11, '#335865')]:
            font = ImageFont.truetype(str(font_path), size * factor) if font_path.is_file() else ImageFont.load_default(size * factor)
            draw.text((12 * factor, y * factor), text, fill=color, font=font)
        image.save(directory / (label + '.png'))
    command(['node', ROOT / 'tests/precision_fixture.cjs', directory], directory / 'author.log')


def selector(deck_path, slide, target):
    deck = Deck(deck_path)
    part = deck.slide_part(slide)
    result = [shape_meta(node).get('id') for node in deck.shapes(part) if shape_meta(node).get('name') == target]
    return result


def locator(sid, **at):
    return {'source': sid, **at}


def record(sid, path, role):
    return {'id': sid, 'path': str(path), 'role': role, 'sha256': sha(path)}


def quantity(fid, at, quote, literal, unit, unit_anchor, *, identity=None, anchors=None, rounded=False):
    default = {'metric': 'latency', 'estimand': 'reported-value', 'scale': 'linear', 'population': 'devices'}
    return {'id': fid, 'kind': 'quantity', 'at': at, 'quote': quote, 'literal': literal,
            'unit': unit, 'unitAnchor': unit_anchor, 'identity': default if identity is None else identity,
            'anchors': {key: quote for key in default if identity is None} if anchors is None and identity is None else
                       {key: quote for key in identity} if anchors is None else anchors,
            **({'rounding': 'nearest'} if rounded else {})}


def evidence_plan(directory, deck_path):
    paper = directory / 'paper-synthetic.pdf'
    quote = 'Both arms, primary analytic sample: 48 devices after calibration.'
    current = '主分析样本 n=48 台（双组）'
    notes = Deck(deck_path)
    part = notes.slide_part(2)
    _, _, body = notes.notes(part)
    spoken = '主分析样本 n=48 台（双组）' if current in text_of(body) else '主分析样本 n=40 台（双组）'
    shot = selector(deck_path, 2, 'AnalysisSize')[0]
    node = next(n for n in notes.shapes(part) if shape_meta(n).get('id') == shot)
    current = text_of(node)
    scoped = {'metric': 'analytic sample', 'estimand': 'sample-size', 'scale': 'count', 'population': 'both arms',
              'time': 'after calibration'}
    sources = [record('paper', paper, 'paper'), record('presentation', deck_path, 'current-deck')]
    facts = [
        quantity('source-n', locator('paper', page=1), quote, '48', 'count', 'devices', identity=scoped),
        quantity('slide-n', locator('presentation', slide=2, shape=shot), current, '48' if '48' in current else '40',
                 'count', '台', identity=scoped),
        quantity('notes-n', locator('presentation', slide=2, notes=True), spoken, '48' if '48' in spoken else '40',
                 'count', '台', identity=scoped),
    ]
    checks = [{'id': 'sample-slide', 'left': 'source-n', 'right': 'slide-n'},
              {'id': 'sample-notes', 'left': 'source-n', 'right': 'notes-n'},
              {'id': 'slide-to-notes', 'left': 'slide-n', 'right': 'notes-n'}]
    return {'schema': cross_file.SCHEMA, 'sources': sources, 'facts': facts, 'comparisons': checks}


class PrecisionCase(unittest.TestCase):
    def block(self, code, function, *args, **kwargs):
        with self.assertRaises(Blocked) as error:
            function(*args, **kwargs)
        self.assertEqual(error.exception.code, code)


class PackageEdits(PrecisionCase):
    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory(prefix='precision-edits-', dir=WORKSPACE)
        cls.addClassCleanup(cls.temp.cleanup)
        cls.folder = Path(cls.temp.name)
        fixture_sources(cls.folder)
        fixture_decks(cls.folder)
        cls.base = cls.folder / 'base.pptx'
        cls.inventory = inspect(cls.base)

    def new_edit(self, label, operations, mode='A', path=None, **extra):
        path = path or self.base
        plan = self.folder / f'{label}.json'
        out = self.folder / label
        write(plan, {'schema': EDIT_SCHEMA, 'mode': mode, 'baseSha256': sha(path), 'operations': operations, **extra})
        return path, plan, out

    def test_one_object_edit_preserves_other_parts_and_original(self):
        original = Deck(self.base)
        base_hash = sha(self.base)
        operation = {'select': {'slide': 2, 'name': 'AnalysisSize', 'text': '主分析样本 n=40 台（双组）'},
                     'set': {'text': {'from': 'n=40', 'to': 'n=48'}}}
        _, plan, out = self.new_edit('strict', [operation])
        result = revise(self.base, plan, out)
        changed = Deck(out / 'presentation.pptx')
        self.assertEqual(set(result['changedParts']), {original.slide_part(2)})
        self.assertEqual(sha(self.base), base_hash)
        self.assertEqual(original.notes(original.slide_part(2))[0], changed.notes(changed.slide_part(2))[0])
        self.assertEqual(original.parts[original.notes(original.slide_part(2))[0]], changed.parts[changed.notes(changed.slide_part(2))[0]])
        revision_record(out, out / 'presentation.pptx')

    def test_ambiguous_shape_and_region_escape_block_before_writes(self):
        _, plan, out = self.new_edit('ambiguous', [{'select': {'slide': 2, 'name': 'Panel'}, 'set': {'fillColor': '#D0E6E5'}}])
        self.block('EDIT_TARGET_UNCERTAIN', revise, self.base, plan, out)
        self.assertFalse(out.exists())
        operation = {'select': {'slide': 2, 'name': 'Panel', 'region': [.055, .25, .425, .32]},
                     'set': {'rect': [.10, .27, .45, .28]}}
        _, plan, out = self.new_edit('escape', [operation], mode='B')
        self.block('EDIT_REGION_ESCAPE', revise, self.base, plan, out)
        self.assertFalse(out.exists())

    def test_batch_color_and_page_number_exact_replacement(self):
        operations = [{'select': {'slide': 2, 'name': 'Panel', 'expectedPerSlide': 2}, 'set': {'fillColor': 'D0E6E5'}},
                      {'select': {'slides': [1, 2, 3, 4], 'name': 'SectionNumber'}, 'set': {'text': {'bySlide': {
                          str(i): {'from': f'S-{i:02}', 'to': f'{i:02} / 04'} for i in range(1, 5)}}}}]
        result = revise(*self.new_edit('batch', operations))
        self.assertEqual(len(result['changes']), 6)
        actual = inspect(self.folder / 'batch/presentation.pptx')
        colors = [obj['style']['fill']['value'] for obj in actual['pages'][1]['objects'] if obj['name'] == 'Panel']
        self.assertEqual(colors, ['D0E6E5', 'D0E6E5'])
        for i, page in enumerate(actual['pages'], 1):
            self.assertEqual(next(obj['text'] for obj in page['objects'] if obj['name'] == 'SectionNumber'), f'{i:02} / 04')

    def test_correct_existing_color_is_a_no_op_and_does_not_stop_batch(self):
        already = {'select': {'slide': 2, 'name': 'Panel', 'expectedPerSlide': 2}, 'set': {'fillColor': 'F1F5F4'}}
        result = revise(*self.new_edit('no-change', [already]))
        self.assertEqual(result['status'], 'no-changes')
        self.assertEqual(len(result['unchangedTargets']), 2)
        self.assertFalse((self.folder / 'no-change').exists())
        change = {'select': {'slide': 1, 'name': 'HeaderAccent'}, 'set': {'fillColor': 'E1F0ED'}}
        result = revise(*self.new_edit('mixed-batch', [already, change]))
        self.assertEqual(len(result['changes']), 1)
        self.assertEqual(len(result['unchangedTargets']), 2)

    def test_slide_order_follows_relationships_instead_of_filename(self):
        original = Deck(self.base)
        parts = original.parts.copy()
        part = original.related('', 'officeDocument')
        root = original.root(part)
        slides = find(root, 'p:sldIdLst')
        slides.insert(0, slides[-1])
        parts[part] = xml_bytes(root)
        reordered = self.folder / 'reordered.pptx'
        write_package(reordered, parts)
        deck = Deck(reordered)
        self.assertEqual(deck.slides[0], original.slides[-1])
        self.assertTrue(selector(reordered, 1, 'LatencyChart'))

    def test_exact_font_slots_and_math_scripts(self):
        if font_key('微软雅黑') not in font_families():
            self.skipTest('Microsoft YaHei is not installed on this test machine.')
        operations = [{'select': {'slide': 1, 'name': 'MixedFormula'}, 'set': {'font': '微软雅黑'}}]
        report = revise(*self.new_edit('font', operations))
        self.assertEqual(report['changes'][0]['properties']['font']['applied'], 'Microsoft YaHei')
        result = inspect(self.folder / 'font/presentation.pptx')
        shape = next(o for o in result['pages'][0]['objects'] if o['name'] == 'MixedFormula')
        self.assertIn('x_{2} = αt^{2}', shape['textWithScripts'])
        self.assertTrue(all(r['fonts'][slot] == 'Microsoft YaHei' for r in shape['runs'] for slot in ('latin', 'ea', 'cs')))

    def test_unavailable_font_requires_approved_fallback(self):
        operation = {'select': {'slide': 1, 'name': 'MixedFormula'}, 'set': {'font': 'Unavailable Academic Fixture Font'}}
        self.block('FONT_UNAVAILABLE', revise, *self.new_edit('no-font', [operation]))
        if font_key('Arial') not in font_families():
            self.skipTest('Arial fallback unavailable.')
        operation['set']['font'] = {'name': operation['set']['font'], 'fallback': 'Arial'}
        result = revise(*self.new_edit('font-fallback', [operation]))
        self.assertTrue(result['changes'][0]['properties']['font']['fallbackUsed'])

    def test_shared_media_replacement_is_copy_on_write(self):
        original = Deck(self.base)
        replacement = self.folder / 'diagram-high.png'
        operations = [{'select': {'slide': 3, 'name': 'Diagram'}, 'set': {'image': {
            'path': replacement.name, 'sha256': sha(replacement), 'treatment': 'higher-quality-source',
            'reason': 'Higher pixel density from the same authored source.'}}}]
        result = revise(*self.new_edit('media', operations))
        current = Deck(self.folder / 'media/presentation.pptx')
        self.assertEqual(current.parts[current.slide_part(4)], original.parts[original.slide_part(4)])
        self.assertEqual(current.parts['[Content_Types].xml'], original.parts['[Content_Types].xml'])
        for part, data in original.parts.items():
            if '/media/' in part:
                self.assertEqual(current.parts[part], data)
        self.assertEqual(sum(d['before'] is None for d in result['changedParts'].values()), 1)

    def reconstruction(self):
        pic = self.folder / 'diagram.png'
        donor = self.folder / 'figure-donor.pptx'
        operation = {'select': {'slide': 3, 'name': 'Diagram', 'region': [.055, .28, .52, .43]}, 'set': {'reconstruction': {
            'donor': {'path': donor.name, 'sha256': sha(donor), 'slide': 1}, 'originalImageSha256': sha(pic),
            'transcription': ['校准分数 S', 'S = 2×t + 1', '示例计算'], 'sourceLocator': 'Synthetic fixture diagram',
            'reviewer': 'Fixture author', 'rationale': 'Text and equation compared with the authored source.'}}}
        return operation

    def test_low_resolution_figure_reconstruction_preserves_text_and_neighbors(self):
        self.assertTrue(any(f['code'] == 'RASTER_LEGIBILITY' and f['slide'] == 3 for f in self.inventory['findings']))
        report = revise(*self.new_edit('reconstruction', [self.reconstruction()], mode='B'))
        actual = inspect(self.folder / 'reconstruction/presentation.pptx')
        group = next(obj for obj in actual['pages'][2]['objects'] if obj['name'] == 'Diagram')
        self.assertEqual(group['kind'], 'group')
        self.assertEqual(group['nestedTexts'], ['校准分数 S', 'S = 2×t + 1', '示例计算'])
        self.assertEqual(len(report['changedParts']), 1)
        self.assertFalse(any(f['code'] == 'RASTER_LEGIBILITY' and f['slide'] == 3 for f in actual['findings']))

    def test_reconstruction_with_incorrect_transcription_blocks(self):
        bad = self.reconstruction()
        bad['set']['reconstruction']['transcription'][1] = 'S = 3×t + 1'
        self.block('EDIT_RECONSTRUCTION_TEXT', revise, *self.new_edit('wrong-formula', [bad], mode='B'))

    def test_explicit_page_replacement_preserves_other_slides_and_notes(self):
        donor = self.folder / 'page-donor.pptx'
        details = [{'slide': 4, 'donor': {'path': donor.name, 'sha256': sha(donor), 'slide': 1},
                    'reason': 'Explicit benchmark full-page replacement.'}]
        report = revise(*self.new_edit('redesign', [], mode='C', redesign=details))
        self.assertEqual(report['fullPageChanges'], [4])
        self.assertEqual(set(report['changedParts']), {Deck(self.base).slide_part(4)})

    def test_chain_uses_latest_revision_and_does_not_restore_earlier_values(self):
        operation = {'select': {'slide': 2, 'name': 'AnalysisSize'}, 'set': {'text': {'from': 'n=40', 'to': 'n=48'}}}
        base, first_plan, first = self.new_edit('chain-1', [operation])
        revise(base, first_plan, first)
        later = first / 'presentation.pptx'
        self.block('EDIT_BASE_CHANGED', revise, later, first_plan, self.folder / 'stale-result')
        operation = {'select': {'slide': 2, 'notes': True}, 'set': {'text': {'from': 'n=40', 'to': 'n=48'}}}
        revised = revise(*self.new_edit('chain-2', [operation], path=later))
        self.assertTrue(all(c['notes'] for c in revised['changes']))
        check = evidence_plan(self.folder, self.folder / 'chain-2/presentation.pptx')
        path = self.folder / 'chain-cross.json'
        write(path, check)
        self.assertEqual(cross_file.evaluate(path)['status'], 'checked')

    def test_slide_notes_conflict_detected_after_edit_without_changing_notes(self):
        operation = {'select': {'slide': 2, 'name': 'AnalysisSize'}, 'set': {'text': {'from': 'n=40', 'to': 'n=48'}}}
        delta = revise(*self.new_edit('stale-notes', [operation]))
        new = self.folder / 'stale-notes/presentation.pptx'
        findings, _ = plan_screens(inspect(new), {}, delta)
        self.assertIn('STALE_NOTES_CANDIDATE', {item['code'] for item in findings})
        manifest = self.folder / 'stale-notes-cross.json'
        write(manifest, evidence_plan(self.folder, new))
        checks = cross_file.evaluate(manifest)['comparisons']
        self.assertEqual([c['status'] for c in checks], ['exact', 'conflict', 'conflict'])
        self.assertTrue(all(c['priority'] == 'P0' for c in checks[1:]))

    def test_omitted_notes_mapping_cannot_bypass_a_known_visible_edit_conflict(self):
        operation = {'select': {'slide': 2, 'name': 'AnalysisSize'}, 'set': {'text': {'from': 'n=40', 'to': 'n=48'}},
                     'contentChange': 'study-claim'}
        _, plan, output = self.new_edit('omitted-notes', [operation])
        delta = revise(self.base, plan, output)
        current = output / 'presentation.pptx'
        manifest = self.folder / 'omitted-notes-cross.json'
        spec = evidence_plan(self.folder, current)
        spec['comparisons'] = spec['comparisons'][:1]
        spec['facts'] = spec['facts'][:2]
        write(manifest, spec)
        science = cross_file.evaluate(manifest, subject=current)
        self.assertEqual(science['status'], 'checked')
        findings = evidence_coverage(science, sha(current), delta, inspect(current)['pages'])
        self.assertEqual([(f['code'], f['priority']) for f in findings], [('EDIT_NOTES_COVERAGE', 'P0')])

    def test_aligned_visual_peers_do_not_trigger_false_warning(self):
        ids = selector(self.base, 2, 'Panel')
        plan = {'alignmentGroups': [{'slide': 2, 'ids': ids, 'edges': ['top', 'bottom']}]}
        findings, _ = plan_screens(self.inventory, plan, None)
        self.assertNotIn('ALIGNMENT_DRIFT', {f['code'] for f in findings})
        inv = deepcopy(self.inventory)
        next(o for o in inv['pages'][1]['objects'] if o['id'] == ids[0])['bounds'][1] += .02
        findings, _ = plan_screens(inv, plan, None)
        self.assertTrue(any(f['code'] == 'ALIGNMENT_DRIFT' for f in findings))

    def test_source_footer_repetition_is_not_a_content_defect(self):
        inv = deepcopy(self.inventory)
        for page in inv['pages']:
            page['objects'].append({'id': 'citation', 'name': 'sources', 'text': 'Identical research citation for repeated evidence.', 'placeholder': None})
        findings, _ = plan_screens(inv, {}, None)
        self.assertNotIn('REPEATED_VISIBLE_TEXT', {f['code'] for f in findings})

    def test_native_chart_locator_includes_category_value_and_axis_unit(self):
        base = cross_file.Source(self.folder, record('deck', self.base, 'deck'))
        chart = selector(self.base, 4, 'LatencyChart')[0]
        result = base.content(locator('deck', slide=4, shape=chart, chartPoint={'series': 1, 'point': 1, 'field': 'pair'}))
        self.assertTrue(result.startswith('A site | 18 | ms'), result)


class CrossFiles(PrecisionCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix='precision-sources-', dir=WORKSPACE)
        self.addCleanup(self.temp.cleanup)
        self.folder = Path(self.temp.name)
        fixture_sources(self.folder)
        self.manifest = self.folder / 'cross.json'
        self.src = [record('paper', self.folder / 'paper-synthetic.pdf', 'paper'),
                    record('tool', self.folder / 'questionnaire-synthetic.docx', 'questionnaire'),
                    record('supp', self.folder / 'supplement-synthetic.txt', 'supplement'),
                    record('data', self.folder / 'records-synthetic.csv', 'data')]
        self.lines = (self.folder / 'supplement-synthetic.txt').read_text(encoding='utf-8').splitlines()

    def result(self, facts, comparisons=None, calculations=None):
        write(self.manifest, {'schema': cross_file.SCHEMA, 'sources': self.src, 'facts': facts,
                             'comparisons': comparisons or [], 'calculations': calculations or []})
        return cross_file.evaluate(self.manifest)

    def line(self, name, index, literal, unit, unit_anchor, **opts):
        return quantity(name, locator('supp', line=index), self.lines[index - 1], literal, unit, unit_anchor, **opts)

    def test_variable_conflict_missing_definition_and_reviewed_alias(self):
        a = {'id': 'a', 'kind': 'term', 'literal': '温感单题', 'quote': '温感单题：请按同一刻度报告当前感受。',
             'at': locator('tool', paragraph=1), 'identity': {'construct': 'single item'}, 'anchors': {'construct': '单题'}}
        b = {'id': 'b', 'kind': 'term', 'literal': '双项环境指数', 'quote': '双项环境指数：取温感和湿感两题的均值。',
             'at': locator('tool', paragraph=2), 'identity': {'construct': 'two-item index'}, 'anchors': {'construct': '两题的均值'}}
        c = {'id': 'c', 'kind': 'term', 'literal': '即时温感', 'quote': '即时温感：和温感单题相同，只记录当前温感一个题项。',
             'at': locator('tool', paragraph=3), 'identity': {'construct': 'single item'}, 'anchors': {'construct': '一个题项'}}
        definitions = [{**f, 'id': f['id'] + '-def', 'kind': 'definition', 'defines': f['id'], 'literal': f['quote']} for f in (a, c)]
        checks = [{'id': 'different', 'left': 'a', 'right': 'b'}, {'id': 'unknown', 'left': 'a', 'right': 'c'},
                  {'id': 'alias', 'left': 'a', 'right': 'c', 'equivalence': {'definitions': ['a-def', 'c-def'],
                    'reviewer': 'Fixture review', 'rationale': 'Both definitions point to the same single item and current-time prompt.'}}]
        result = self.result([a, b, c, *definitions], checks)
        self.assertEqual([item['status'] for item in result['comparisons']], ['conflict', 'unverified', 'verified-equivalent'])

    def test_rounded_means_propagate_without_masking_real_arithmetic_error(self):
        values = [self.line('a', 1, '1.24', 'ms', 'ms', rounded=True), self.line('b', 2, '1.11', 'ms', 'ms', rounded=True),
                  self.line('ok', 3, '0.12', 'ms', 'ms', rounded=True), self.line('bad', 4, '0.06', 'ms', 'ms', rounded=True)]
        checks = [{'id': which, 'operation': 'difference', 'inputs': ['a', 'b'], 'expected': which,
                   'basis': 'illustrative-example', 'basisAnchor': 'Example latency reduction'} for which in ('ok', 'bad')]
        result = self.result(values, calculations=checks)
        self.assertEqual([row['status'] for row in result['calculations']], ['compatible-with-rounding', 'conflict'])
        self.assertEqual(result['calculations'][0]['validationLevel'], 'independent-arithmetic-from-provided-values')

    def test_calculation_rejects_different_denominators_by_default(self):
        values = [self.line('a', 1, '1.24', 'ms', 'ms', rounded=True), self.line('b', 2, '1.11', 'ms', 'ms', rounded=True),
                  self.line('ok', 3, '0.12', 'ms', 'ms', rounded=True)]
        values[0]['identity']['denominator'] = 'baseline set'
        values[0]['anchors']['denominator'] = 'baseline set'
        calculation = {'id': 'x', 'operation': 'difference', 'inputs': ['a', 'b'], 'expected': 'ok',
                       'basis': 'illustrative-example', 'basisAnchor': 'Example latency reduction'}
        report = self.result(values, calculations=[calculation])
        self.assertEqual(report['calculations'][0]['priority'], 'P0')
        self.assertIn('denominator', report['calculations'][0]['reason'])

    def test_compound_units_and_typeset_scripts_are_normalized_safely(self):
        self.assertEqual(cross_file.scale('km/h'), ({'length': 1, 'time': -1}, cross_file.Fraction(5, 18)))
        self.assertEqual(cross_file.formula('x₂=αt²'), cross_file.formula('x_{2}=αt^{2}'))
        self.assertNotEqual(cross_file.formula('x²=αt₂'), cross_file.formula('x_{2}=αt^{2}'))

    def test_unit_conversion_and_csv_percentage(self):
        a, b = self.line('minute', 5, '2', 'min', 'min'), self.line('second', 6, '120', 's', 's')
        values = [a, b, quantity('done', locator('data', row=2, column=2), '12 devices', '12', 'count', 'devices'),
                  quantity('all', locator('data', row=3, column=2), '48 devices', '48', 'count', 'devices'),
                  self.line('percent', 11, '25%', '%', '%')]
        result = self.result(values, [{'id': 'time', 'left': 'minute', 'right': 'second'}],
                             [{'id': 'division', 'operation': 'percent', 'inputs': ['done', 'all'], 'expected': 'percent',
                               'basis': 'illustrative-example', 'basisAnchor': 'Example proportion'}])
        self.assertEqual(result['comparisons'][0]['distinction'], 'unit-conversion')
        self.assertEqual(result['calculations'][0]['computed'], ['25', '25', '25'])

    def test_mismatched_model_scales_denominators_and_interval_meanings_block(self):
        common = {'metric': 'adjusted parameter', 'estimand': 'coefficient', 'population': 'matched units'}
        a = self.line('a', 7, '1.60', '1', None, identity={**common, 'scale': 'odds-ratio', 'denominator': 'all'})
        b = self.line('b', 8, '1.60', '1', None, identity={**common, 'scale': 'log-odds', 'denominator': 'subset'})
        common = {'metric': 'difference', 'estimand': 'interval bound', 'scale': 'linear', 'population': 'analytic units', 'bound': 'upper'}
        c = self.line('c', 9, '3.0', 'ms', 'ms', identity={**common, 'intervalKind': 'confidence'})
        d = self.line('d', 10, '3.0', 'ms', 'ms', identity={**common, 'intervalKind': 'sensitivity'})
        result = self.result([a, b, c, d], [{'id': 'scale', 'left': 'a', 'right': 'b'}, {'id': 'uncertainty', 'left': 'c', 'right': 'd'}])
        self.assertEqual(result['status'], 'blocked')
        self.assertEqual(set(result['comparisons'][0]['identityDifferences']), {'scale', 'denominator'})
        self.assertEqual(set(result['comparisons'][1]['identityDifferences']), {'intervalKind'})

    def test_source_wording_blocks_a_misclassified_sensitivity_interval(self):
        identity = {'metric': 'difference', 'estimand': 'interval bound', 'scale': 'linear', 'population': 'analytic units',
                    'intervalKind': 'confidence'}
        unsupported = self.line('not-ci', 10, '3.0', 'ms', 'ms', identity=identity)
        self.block('CROSS_FILE_INTERVAL_KIND', self.result, [unsupported], [{'id': 'x', 'left': 'not-ci', 'right': 'not-ci'}])

    def test_formula_scripts_and_causal_promotion(self):
        formulae = [{'id': fid, 'kind': 'formula', 'quote': self.lines[i - 1], 'at': locator('supp', line=i),
                    'literal': literal} for fid, i, literal in [('original', 14, 'x_{2}=αt^{2}'), ('copy', 15, 'x^{2}=αt_{2}')]]
        claims = [{'id': 'author', 'kind': 'inference', 'at': locator('paper', page=1),
                   'quote': 'The recorded monitoring relation is descriptive.', 'literal': 'descriptive', 'classification': 'descriptive'},
                  {'id': 'change', 'kind': 'inference', 'at': locator('supp', line=12),
                   'quote': self.lines[11], 'literal': 'causal', 'classification': 'causal'}]
        result = self.result(formulae + claims, [{'id': 'math', 'left': 'original', 'right': 'copy'},
                                                {'id': 'inference', 'left': 'author', 'right': 'change'}])
        self.assertEqual([r['priority'] for r in result['comparisons']], ['P0', 'P0'])

    def test_wrong_source_page_wrong_unit_and_range_minus_block(self):
        f = quantity('n', locator('paper', page=2), 'Both arms, primary analytic sample: 48 devices after calibration.', '48', 'count', 'devices')
        checks = [{'id': 'fake', 'left': 'n', 'right': 'n'}]
        self.block('CROSS_FILE_QUOTE', self.result, [f], checks)
        self.block('CROSS_FILE_UNIT', self.result, [self.line('n', 5, '2', 'ms', 'min')], checks)
        self.block('CROSS_FILE_ANCHOR', self.result, [self.line('n', 13, '-21', 'ms', 'ms')], checks)

    def test_source_mutation_invalidates_prior_mapping(self):
        (self.folder / 'supplement-synthetic.txt').write_text('mutated', encoding='utf-8')
        self.block('CROSS_FILE_SOURCE_CHANGED', self.result, [], [])


class ReviewGates(PrecisionCase):
    def test_pixel_diff_outside_scope_is_distinguished(self):
        with tempfile.TemporaryDirectory(prefix='precision-diff-', dir=WORKSPACE) as folder:
            a, b = Path(folder) / 'a.png', Path(folder) / 'b.png'
            image = Image.new('RGB', (100, 100), 'white')
            image.save(a)
            image.putpixel((20, 20), (10, 10, 10))
            image.putpixel((80, 80), (0, 0, 0))
            image.save(b)
            report = compare_pixels(a, b, [[.10, .10, .40, .40]], 0)
            self.assertEqual(report['differentPixels'], 2)
            self.assertEqual(report['outsidePixels'], 1)
            self.assertEqual(report['outsideBoundsPx'], (80, 80, 81, 81))

    def test_p0_prevents_final_even_with_a_review(self):
        with tempfile.TemporaryDirectory(prefix='precision-gate-', dir=WORKSPACE) as folder:
            path = Path(folder)
            write(path / 'review-report.json', {'status': 'blocked', 'scienceStatus': 'blocked',
                                               'findings': [{'priority': 'P0', 'code': 'SCIENTIFIC_CONFLICT'}]})
            write(path / 'human.json', {'reviewer': 'Fixture reviewer'})
            self.block('PPTX_FINAL_BLOCKED', finalize_review, path, path / 'human.json')


if __name__ == '__main__':
    unittest.main()
