"""Review a real PowerPoint export, a revision delta and explicit source mappings."""

from collections import defaultdict
from ctypes import create_string_buffer
import math
from pathlib import Path
import re
import shutil
import sys

from PIL import Image, ImageChops, ImageDraw
from pypdf import PdfReader
import pypdfium2 as pdfium
import pypdfium2.raw as pdf_raw

from . import cross_file
from .common import ROOT, Blocked, command, read, require, sha, write
from .editorial_quality import contrast, percent_glyph_rows
from .expert_quality import contact_sheet
from .expert_story import PHRASES, estimate_speech_seconds, policy as story_policy
from .general_quality import actual_text_box, rendered_overlap_candidates
from .pptx_edit import font_key, mask_objects, require_keys
from .pptx_inspect import explicit_hex, finding, inspect, policy
from .pptx_parts import Deck, digest, local_file


POLICY_FILE = ROOT / 'config/precision-review-policy.json'
ROLES = {'cover', 'background', 'question', 'method', 'result', 'comparison', 'conclusion',
         'contribution', 'implication', 'limitation', 'outlook', 'references', 'discussion', 'formula'}
CHROME_NAMES = {'sources', 'source', 'source-caption', 'page', 'page-number', 'sectionnumber', 'eyebrow', 'kicker'}


def bindings(directory, paths):
    return {p.relative_to(directory).as_posix(): sha(p) for p in paths}


def revision_record(revision, subject):
    revision = Path(revision).resolve()
    delta = read(revision / 'delta.json')
    source = local_file(revision / 'input.pptx')
    require(delta.get('status') == 'edited-awaiting-review' and sha(source) == delta['baseSha256']
            and sha(subject) == delta['resultSha256'] and sha(revision / 'edit-plan.json') == delta['planSha256'],
            'EDIT_DELTA_CHANGED', 'Revision audit does not bind the reviewed source, plan and result.')
    previous, current = Deck(source), Deck(subject)
    require(previous.slides == current.slides and previous.parts.keys() <= current.parts.keys(),
            'EDIT_SCOPE', 'The revision changed slide order or removed package parts.')
    changed = {p: {'before': digest(previous.parts[p]) if p in previous.parts else None, 'after': digest(data)}
               for p, data in current.parts.items() if previous.parts.get(p) != data}
    require(changed == delta['changedParts'], 'EDIT_SCOPE', 'The revision differs from its recorded package delta.')
    targets = defaultdict(set)
    full_pages = set(delta['fullPageChanges'])
    for change in delta['changes']:
        if change['slide'] not in full_pages or change['notes']:
            targets[change['part']].add(change['shapeId'])
    for part, ids in targets.items():
        require(mask_objects(previous, part, previous.root(part), ids) == mask_objects(current, part, current.root(part), ids),
                'EDIT_SCOPE', f'Unchanged objects no longer match on {part}.')
    return source, delta


def export(pptx, directory, size):
    deck = Deck(pptx)
    deck.check_safe()
    width = policy()['renderWidth']
    height = round(width * size[1] / size[0])
    command([sys.executable, ROOT / 'scripts/export_powerpoint.py', pptx, '--output', directory,
             '--width', width, '--height', height, '--precision-metrics'], directory.with_suffix('.log'), timeout=900)
    result = read(directory / 'export-result.json')
    pdf = directory / 'deck.pdf'
    images = [directory / 'slides' / f'slide-{i:02}.png' for i in range(1, len(deck.slides) + 1)]
    require(result['slides'] == len(deck.slides) == len(PdfReader(pdf).pages), 'PPTX_EXPORT_COUNT',
            'PowerPoint PDF, PNG and deck slide counts differ. Check hidden slides and export settings.')
    for image in images:
        with Image.open(image) as actual:
            require(actual.size == (width, height), 'PPTX_EXPORT_SIZE', 'PowerPoint export size or aspect ratio differs.')
    return result, pdf, images


def compare_pixels(before, after, rectangles, padding):
    """An exact outside-scope test on actual render pixels, with recorded edge padding."""
    with Image.open(before) as a, Image.open(after) as b:
        require(a.size == b.size, 'EDIT_PIXEL_SIZE', 'Before and after exports have different dimensions.')
        diff = ImageChops.difference(a.convert('RGB'), b.convert('RGB'))
    w, h = diff.size
    scope = Image.new('L', diff.size, 0)
    canvas = ImageDraw.Draw(scope)
    for x, y, width, height in rectangles:
        canvas.rectangle((math.floor(x * w) - padding, math.floor(y * h) - padding,
                          math.ceil((x + width) * w) + padding, math.ceil((y + height) * h) + padding), fill=255)
    r, g, b = diff.split()
    changed = ImageChops.lighter(ImageChops.lighter(r, g), b).point(lambda p: 255 if p else 0)
    outside = ImageChops.subtract(changed, scope)
    return {'differentPixels': changed.histogram()[255], 'outsidePixels': outside.histogram()[255],
            'changedBoundsPx': changed.getbbox(), 'outsideBoundsPx': outside.getbbox(), 'scope': rectangles,
            'edgeTolerancePixels': padding}


def pixel_report(delta, old_images, new_images):
    scope = defaultdict(list)
    for change in delta['changes']:
        if change['notes']:
            continue
        if delta['mode'] == 'B' and change.get('authorizedRegion'):
            scope[change['slide']].append(change['authorizedRegion'])
        else:
            scope[change['slide']].extend((change['beforeBounds'], change['afterBounds']))
    return [{'slide': i, **compare_pixels(old, new, scope[i], policy()['maskTolerancePixels'])}
            for i, (old, new) in enumerate(zip(old_images, new_images, strict=True), 1)]


def pdf_fonts(page):
    seen, fonts = set(), set()

    def collect(resources):
        if not resources:
            return
        resources = resources.get_object()
        if id(resources) in seen:
            return
        seen.add(id(resources))
        for font in resources.get('/Font', {}).get_object().values() if resources.get('/Font') else ():
            value = str(font.get_object().get('/BaseFont', '')).lstrip('/')
            if value:
                fonts.add(value)
        if resources.get('/XObject'):
            for ref in resources['/XObject'].get_object().values():
                obj = ref.get_object()
                if obj.get('/Subtype') == '/Form':
                    collect(obj.get('/Resources'))

    collect(page.get('/Resources'))
    return sorted(fonts)


def related_font(face, resource):
    normalized = font_key(resource.split('+')[-1])
    expected = font_key(face)
    return normalized == expected or normalized.startswith(expected) and normalized[len(expected):] in (
        'mt', 'psmt', 'regular', 'bold', 'boldmt', 'italic', 'italicmt', 'bolditalic', 'bolditalicmt', 'light', 'medium')


def measured_glyphs(page, text, frame):
    """Match a literal visible run near its COM frame and read PDFium glyph fonts."""
    x, y, w, h = frame
    tp = page.get_textpage()
    wanted = ''.join(text.split())
    if not wanted:
        tp.close()
        return None
    try:
        tokens = []
        for index in range(tp.count_chars()):
            char = chr(pdf_raw.FPDFText_GetUnicode(tp.raw, index))
            if not char or char.isspace() or char == '\x00':
                continue
            left, bottom, right, top = tp.get_charbox(index)
            cx, cy = (left + right) / 2, page.get_height() - (bottom + top) / 2
            if x - 3 <= cx <= x + w + 3 and y - 3 <= cy <= y + h + 3:
                tokens.append((char, index, cy))
        text_in_frame = ''.join(ch for ch, _, _ in tokens)
        first = text_in_frame.find(wanted)
        if first < 0 or text_in_frame.find(wanted, first + 1) >= 0:
            return None
        glyphs = []
        for char, index, cy in tokens[first:first + len(wanted)]:
            n = pdf_raw.FPDFText_GetFontInfo(tp.raw, index, None, 0, None)
            family = ''
            if 0 < n <= 1024:
                buffer = create_string_buffer(n)
                pdf_raw.FPDFText_GetFontInfo(tp.raw, index, buffer, n, None)
                family = buffer.value.decode('utf-8', errors='replace')
            glyphs.append({'char': char, 'font': family, 'centerYPt': round(cy, 2)})
        return glyphs
    finally:
        tp.close()


def actual_screens(inv, result, pdf, images, old=None, delta=None):
    review, font_measurements = [], []
    glyphs = pdfium.PdfDocument(pdf)
    reader = PdfReader(pdf)
    previous = {(slide['slide'], run.get('shapeId')): run for slide in (old or {}).get('textMetrics', []) for run in slide['text']}
    changed_fonts = {(c['slide'], c['shapeId']): c['properties']['font'] for c in (delta or {}).get('changes', [])
                     if 'font' in c['properties']}
    tol = policy()['textOverflowTolerancePt']
    try:
        for page, metric, pdf_page, image in zip(inv['pages'], result['textMetrics'], reader.pages, images, strict=True):
            number = page['slide']
            resources = pdf_fonts(pdf_page)
            by_id = {obj['id']: obj for obj in page['objects']}
            graphic = []
            for obj in page['objects']:
                if obj['bounds'] and obj['kind'] in ('picture', 'chart'):
                    graphic.append({'id': obj['id'], 'type': 'image', **dict(zip(('x', 'y', 'w', 'h'),
                        [v * extent / 72 for v, extent in zip(obj['bounds'], inv['sizePt'] * 2)]))})
            overlaps = rendered_overlap_candidates(metric['text'], graphic)
            if overlaps:
                review.append(finding('OVERLAP_REVIEW', 'P1', 'Inspect potential text and figure intersections in the actual PNG.', number, objects=overlaps))
            font_measurements.append({'slide': number, 'pdfResources': resources, 'runs': metric['text'], 'targetGlyphs': {}})
            for run in metric['text']:
                oid = run.get('shapeId')
                obj = by_id.get(oid)
                if not obj:
                    continue
                x, y, w, h = run['frame']
                a, b, c, d = run['textBounds']
                if a < x - tol or b < y - tol or a + c > x + w + tol or b + d > y + h + tol:
                    gp = glyphs[number - 1]
                    try:
                        box = actual_text_box(gp, run['text'], run['frame'])
                    finally:
                        gp.close()
                    if box is not None and (box[0] < x - tol or box[1] < y - tol or box[2] > x + w + tol or box[3] > y + h + tol):
                        review.append(finding('GLYPH_OVERFLOW', 'P0', 'Actual PDF glyphs extend beyond the PowerPoint text box.', number, oid, pdfGlyphBoxPt=box))
                    elif box is None:
                        review.append(finding('TEXT_BOUNDS_UNCERTAIN', 'P1', 'PowerPoint bounds exceed the frame and the exact PDF text was unavailable. Inspect the PNG.', number, oid))
                old_run = previous.get((number, oid), {})
                if old_run.get('lineCount') and run.get('lineCount') and old_run['lineCount'] != run['lineCount']:
                    review.append(finding('WRAP_CHANGED', 'P1', 'Actual PowerPoint line count changed.', number, oid,
                                          before=old_run['lineCount'], after=run['lineCount']))
                if obj['nativeMath'] or any('math' in t['scripts'] or t['baselinePercent'] for t in obj['runs']):
                    if '\ufffd' in run['text'] and '\ufffd' not in obj['text']:
                        review.append(finding('MATH_GLYPH', 'P0', 'A new replacement character appeared in an Office math text range.', number, oid))
                target = changed_fonts.get((number, oid))
                math_run = obj['nativeMath'] or any('math' in t['scripts'] or t['baselinePercent'] for t in obj['runs'])
                if target or math_run:
                    gp = glyphs[number - 1]
                    try:
                        measured = measured_glyphs(gp, run['text'], run['frame'])
                    finally:
                        gp.close()
                    font_measurements[-1]['targetGlyphs'][oid] = measured
                    if math_run and measured is None:
                        review.append(finding('MATH_GLYPHS_UNMEASURED', 'P1', 'Math glyph sequence could not be matched in the PDF. Compare PNG symbols and script positions with the source.', number, oid))
                if target:
                    face = target['applied']
                    runs = [r for r in obj['runs'] if not r['field']]
                    if not runs or any(font_key(r['fonts'].get(slot, '')) != font_key(face) for r in runs for slot in target['slots']):
                        review.append(finding('FONT_ATTRIBUTE_MISMATCH', 'P0', 'The native OOXML font slot differs from the reported edit.', number, oid, family=face))
                    drawn = {g['font'] for g in measured or [] if g['font']}
                    unexpected = sorted(f for f in drawn if not related_font(face, f))
                    if unexpected:
                        review.append(finding('FONT_GLYPH_SUBSTITUTION', 'P1', 'Matched PDF glyphs use an additional font; verify intentional script coverage or fallback.', number, oid, family=face, actual=unexpected))
                    elif not drawn or not any(related_font(face, resource) for resource in resources) or run.get('precisionMeasurementError'):
                        review.append(finding('FONT_RENDER_UNCONFIRMED', 'P1', 'Font is set in XML. Confirm actual glyphs and fallback in the PNG/PDF.', number, oid, family=face))
                    if target['fallbackUsed']:
                        review.append(finding('FONT_EXPLICIT_FALLBACK', 'P1', 'The approved fallback was written to the OOXML, with the original request recorded.', number, oid, **target))
            review.extend(photo_screens(page, image))
    finally:
        glyphs.close()
    for token in percent_glyph_rows(pdf):
        if not token['singleRow']:
            review.append(finding('SPLIT_PERCENT', 'P0', 'The rendered number and percent sign occupy different glyph rows.', token['slide'], token=token['text']))
    return review, font_measurements


def independent_link(link, subject_hash):
    return any(f.get('sourceSha256') and f['sourceSha256'] != subject_hash and f.get('sourceRole') != 'superseded'
               for f in link)


def matches_edited_fact(fact, values):
    if not values:
        return True
    if fact['kind'] == 'quantity':
        return any(fact['literal'] in cross_file.numeric_tokens(text) for text in values)
    literal = fact['literal']
    return any(text in fact['quote'] or literal in text for text in values)


def contextual_mention(text, phrases):
    text = cross_file.compact(text)
    for phrase in map(cross_file.compact, phrases):
        strong = len(phrase) >= 8 or re.search(r'[A-Za-z]\s*[=<>:]\s*[−+\-]?\d', phrase)
        end = r'(?![\d.])' if phrase[-1:].isdigit() else ''
        if strong and re.search(re.escape(phrase) + end, text):
            return True
    return False


def evidence_coverage(science, subject_hash, delta, pages):
    facts = {f['id']: f for f in science['facts']}
    mapped = {}
    supported = {}
    records = [([facts[e['left']], facts[e['right']]], e['status']) for e in science['comparisons']]
    records.extend(([facts[e['expected']], *(facts[i] for i in e['inputs'])], e['status']) for e in science['calculations'])
    for link, status in records:
        if not independent_link(link, subject_hash):
            continue
        subjects = {f['id']: f for f in link if f.get('sourceSha256') == subject_hash}
        mapped.update(subjects)
        if status in ('exact', 'verified-equivalent', 'compatible-with-rounding', 'same-inference-class'):
            supported.update(subjects)

    findings = []
    for change in (delta or {}).get('changes', []):
        if change['contentChange'] != 'study-claim' and 'reconstruction' not in change['properties']:
            continue
        number = change['slide']
        edit = change['properties'].get('text')
        targets = [f for f in supported.values() if f['at'].get('slide') == number and
                   (f['at'].get('notes') is True if change['notes'] else str(f['at'].get('shape')) == change['shapeId'])
                   and matches_edited_fact(f, [edit['to']] if edit else [])]
        if not targets:
            findings.append(finding('EDIT_EVIDENCE_COVERAGE', 'P0', 'A scientific revision or reconstruction needs an independent source check at the edited shape or Notes body.',
                                    number, change['shapeId']))
            continue
        if not edit:
            continue
        page = pages[number - 1]
        other_text = ' '.join(obj['text'] for obj in page['objects']) if change['notes'] else page['notes']
        values = [cross_file.compact(edit['from']), cross_file.compact(edit['to'])]
        phrases = [*values, change.get('beforeText', ''), change.get('afterText', ''), *(f['quote'] for f in targets)]
        if not contextual_mention(other_text, phrases):
            continue
        counterparts = [f for f in mapped.values() if f['at'].get('slide') == number and
                        (f['at'].get('notes') is not True) == change['notes'] and matches_edited_fact(f, values)]
        if not any((target['kind'], target.get('identity')) == (other['kind'], other.get('identity'))
                   for target in targets for other in counterparts):
            findings.append(finding('EDIT_NOTES_COVERAGE', 'P0', 'The same edited claim is mentioned in the other surface. Verify both visible text and Notes against independent evidence.',
                                    number, change['shapeId']))
    return findings


def photo_screens(page, image_path):
    photos = [obj['bounds'] for obj in page['objects'] if obj.get('image') and obj['bounds']
              and min(obj['bounds'][2:]) >= .60]
    has_photo_fill = (page['background'].get('fill') or {}).get('kind') == 'blipFill'
    if not photos and not has_photo_fill:
        return []
    findings = []
    with Image.open(image_path) as native:
        screen = native.convert('RGB')
        w, h = screen.size
        for obj in page['objects']:
            if not obj['bounds'] or not obj['runs'] or explicit_hex(obj['style']['fill']):
                continue
            x, y, width, height = obj['bounds']
            cx, cy = x + width / 2, y + height / 2
            if not has_photo_fill and not any(px <= cx <= px + pw and py <= cy <= py + ph for px, py, pw, ph in photos):
                continue
            colors = {explicit_hex(run['color']) for run in obj['runs']} - {None}
            corners = [(x + i * width, y + j * height) for i in (.05, .95) for j in (.08, .92)]
            bg = ['%02x%02x%02x' % screen.getpixel((int(u * w), int(v * h))) for u, v in corners if 0 <= u < 1 and 0 <= v < 1]
            if colors and bg and min(contrast(fg, pixel) for fg in colors for pixel in bg) < 3:
                findings.append(finding('PHOTO_CONTRAST', 'P1', 'Text over a large photo has a low-contrast pixel sample. Check the visible glyphs.', page['slide'], obj['id']))
    return findings


def plan_screens(inv, plan, delta):
    require_keys(plan, {'slideCount', 'timing', 'narrative', 'priorityClaims', 'alignmentGroups', 'styleGroups', 'optionalCosmetics'}, set(), 'PPTX_REVIEW_PLAN')
    pages = {p['slide']: p for p in inv['pages']}
    objects = {(p['slide'], o['id']): o for p in inv['pages'] for o in p['objects']}
    findings = []
    if 'slideCount' in plan and plan['slideCount'] != inv['slideCount']:
        findings.append(finding('SLIDE_COUNT', 'P0', 'Deck has a different slide count from the requested target.'))
    for group in plan.get('alignmentGroups', []):
        require_keys(group, {'slide', 'ids', 'edges', 'tolerancePt'}, {'slide', 'ids', 'edges'}, 'PPTX_REVIEW_PLAN')
        number = group['slide']
        chosen = [objects[number, str(oid)] for oid in group['ids']]
        tolerance = group.get('tolerancePt', policy()['alignmentTolerancePt'])
        require(len(chosen) >= 2 and group['edges'] and 0 < tolerance <= 10 and all(o['bounds'] for o in chosen),
                'PPTX_REVIEW_PLAN', 'Use visible objects and a bounded alignment tolerance.')
        for edge in group['edges']:
            axis = {'left': (0, False), 'right': (0, True), 'top': (1, False), 'bottom': (1, True)}
            require(edge in axis, 'PPTX_REVIEW_PLAN', 'Specify left, right, top or bottom edges.')
            i, far = axis[edge]
            points = [(o['bounds'][i] + (o['bounds'][i + 2] if far else 0)) * inv['sizePt'][i] for o in chosen]
            if max(points) - min(points) > tolerance:
                findings.append(finding('ALIGNMENT_DRIFT', 'P1', f'Declared peers differ at their {edge} edges.', number,
                                        objects=group['ids'], spreadPt=round(max(points) - min(points), 2)))
    for group in plan.get('styleGroups', []):
        require_keys(group, {'label', 'members', 'fields'}, {'label', 'members', 'fields'}, 'PPTX_REVIEW_PLAN')
        peers = [objects[m['slide'], str(m['id'])] for m in group['members']]
        fields = group['fields']
        require(len(peers) > 1 and fields and set(fields) <= {'fonts', 'sizePt', 'color', 'bold', 'fill', 'stroke', 'chartColors'},
                'PPTX_REVIEW_PLAN', 'Identify comparable objects and their expected visual attributes.')
        for field in fields:
            values = [obj['style'][field] if field in obj['style'] else [r[field] for r in obj['runs']] for obj in peers]
            # A differing number of runs is fine when their properties are uniform.
            if field not in ('fill', 'stroke', 'chartColors'):
                values = [sorted(set(map(str, value))) for value in values]
            if any(value != values[0] for value in values[1:]):
                findings.append(finding('STYLE_PEER_DIFFERENCE', 'P1', f'{group["label"]}: explicitly comparable {field} differs.', members=group['members']))
    narrative = {}
    for item in plan.get('narrative', []):
        require_keys(item, {'slide', 'role', 'claimId', 'purpose', 'reuseReason'}, {'slide', 'role', 'claimId', 'purpose'}, 'PPTX_REVIEW_PLAN')
        require(item['slide'] in pages and item['slide'] not in narrative and item['role'] in ROLES
                and item['purpose'].strip(), 'PPTX_REVIEW_PLAN', 'Specify a unique valid page, role and purpose.')
        narrative[item['slide']] = item
    roles = {'result', 'comparison', 'conclusion', 'contribution'}
    visible_claims = {item['claimId'] for item in narrative.values() if item['role'] in roles and item['claimId']}
    omitted = set(plan.get('priorityClaims', [])) - visible_claims
    if omitted:
        findings.append(finding('PRIORITY_CLAIM_OMITTED', 'P0', 'Priority claims are missing from the visible narrative plan.', claims=sorted(omitted)))
    sentences, claims = {}, {}
    pace = story_policy()['talk']
    timing = plan.get('timing', {})
    require_keys(timing, {'targetMinutes', 'chinesePerMinute', 'englishPerMinute', 'defaultPauseSeconds', 'slidePauseSeconds'}, set(), 'PPTX_REVIEW_PLAN')
    han = timing.get('chinesePerMinute', pace['hanCharactersPerMinute'])
    english = timing.get('englishPerMinute', pace['wordsPerMinute'])
    require(50 <= han <= 600 and 50 <= english <= 400, 'PPTX_REVIEW_PLAN', 'Use a plausible configured speaking rate.')
    pauses = timing.get('slidePauseSeconds', {})
    require(set(pauses) <= {str(i) for i in pages}, 'PPTX_REVIEW_PLAN', 'Pause entries must use a real 1-based slide number.')
    seconds = []
    for number, page in pages.items():
        route = narrative.get(number, {})
        note = page['notes']
        if not note.strip() and route.get('role') != 'references':
            findings.append(finding('NOTES_MISSING', 'P1', 'No speaker text was found in the Notes body.', number))
        words = cross_file.compact(note).casefold()
        generic = sorted({phrase for group in PHRASES.values() for phrase in group if phrase in words})
        if generic:
            findings.append(finding('NOTES_GENERIC_LANGUAGE', 'P1', 'Review generic language for a more specific spoken explanation.', number, phrases=generic))
        claim = route.get('claimId')
        if claim and claim in claims and not route.get('reuseReason'):
            findings.append(finding('REUSED_CLAIM', 'P1', 'A claim reappears without a distinct narrative job.', number, earlier=claims[claim]))
        if claim:
            claims.setdefault(claim, number)
        for obj in page['objects']:
            if (obj['name'] or '').casefold() in CHROME_NAMES or obj['placeholder'] in ('ftr', 'sldNum', 'dt'):
                continue
            for text in dict.fromkeys(obj['text'].splitlines()):
                simple = cross_file.compact(text).casefold().strip('.。!！?？')
                if len(simple) < 24:
                    continue
                if simple in sentences and sentences[simple] != number and not route.get('reuseReason'):
                    findings.append(finding('REPEATED_VISIBLE_TEXT', 'P1', 'Review repeated wording across pages.', number, obj['id'], earlier=sentences[simple]))
                sentences.setdefault(simple, number)
        pause = pauses.get(str(number), timing.get('defaultPauseSeconds', 0))
        require(type(pause) in (int, float) and 0 <= pause <= 180, 'PPTX_REVIEW_PLAN', 'Use finite pauses of 0 to 180 seconds.')
        seconds.append({'slide': number, 'speechSeconds': estimate_speech_seconds(note, han, english), 'pauseSeconds': pause})
    for change in (delta or {}).get('changes', []):
        if 'redesign' in change['properties'] and pages[change['slide']]['notes'].strip() and not any(
                item['notes'] and item['slide'] == change['slide'] for item in delta['changes']):
            findings.append(finding('REDESIGN_NOTES_REVIEW', 'P1', 'The replacement page retains its previous Notes. Verify that they still describe the visible page.', change['slide']))
        if change['notes'] or 'text' not in change['properties']:
            continue
        original, new = (cross_file.compact(change['properties']['text'][key]) for key in ('from', 'to'))
        notes = cross_file.compact(pages[change['slide']]['notes'])
        if (len(original) >= 8 or re.search(r'\d', original)) and original in notes and new not in notes:
            findings.append(finding('STALE_NOTES_CANDIDATE', 'P1', 'Notes retain an exact edited phrase. Verify the underlying claim both ways.',
                                    change['slide'], change['shapeId'], former=original, current=new))
    total = sum(s['speechSeconds'] + s['pauseSeconds'] for s in seconds)
    target = timing.get('targetMinutes')
    if target is not None:
        require(type(target) in (int, float) and 1 <= target <= 120, 'PPTX_REVIEW_PLAN', 'Use a positive target between 1 and 120 minutes.')
        target *= 60
        margin = policy()['rehearsalToleranceFraction']
        if abs(total - target) > target * margin:
            findings.append(finding('SPEECH_SLOT_REVIEW', 'P1', 'Estimated speech plus declared pauses differs from the target. Time a rehearsal.', estimate=total, target=target))
    for optional in plan.get('optionalCosmetics', []):
        require_keys(optional, {'slide', 'message'}, {'slide', 'message'}, 'PPTX_REVIEW_PLAN')
        require(optional['slide'] in pages and optional['message'].strip(), 'PPTX_REVIEW_PLAN', 'Locate the optional adjustment.')
        findings.append(finding('OPTIONAL_COSMETIC', 'P2', optional['message'], optional['slide']))
    return findings, {'targetSeconds': target, 'estimatedSeconds': total, 'perSlide': seconds,
                      'speakingRates': {'chinesePerMinute': han, 'englishPerMinute': english}, 'measured': False}


def review_deck(path, output, revision=None, evidence=None, plan=None):
    path = local_file(path)
    inv = inspect(path)
    source, delta = revision_record(revision, path) if revision is not None else (None, None)
    plan_data = read(plan) if plan else {}
    style_findings, timing = plan_screens(inv, plan_data, delta)
    directory = Path(output).resolve()
    require(not directory.exists(), 'PPTX_REVIEW_OUTPUT', 'Use a new review directory.')
    directory.mkdir(parents=True, exist_ok=False)
    snapshot = directory / 'presentation.pptx'
    shutil.copyfile(path, snapshot)
    require(sha(snapshot) == inv['sha256'], 'PPTX_CHANGED', 'PPTX changed after inventory.')
    write(directory / 'inventory.json', inv)
    write(directory / 'review-plan.json', plan_data)
    findings = inv['findings'] + style_findings
    evidence_path = None
    try:
        require(evidence is not None, 'CROSS_FILE_PENDING', 'Supply the primary sources and mappings for academic finalization.')
        evidence_path = local_file(evidence)
        science = cross_file.evaluate(evidence_path, subject=snapshot)
        for item in science['comparisons'] + science['calculations']:
            if item['priority']:
                findings.append(finding('CROSS_FILE_' + item['status'].upper().replace('-', '_'), item['priority'],
                                        item['reason'], checkId=item['id'], locations=item['locations']))
        findings.extend(evidence_coverage(science, inv['sha256'], delta, inv['pages']))
    except Blocked as exc:
        science = {'status': 'blocked', 'code': exc.code, 'message': exc.message}
        findings.append(finding(exc.code, 'P0', exc.message))
    write(directory / 'cross-file.json', science)

    result, pdf, images = export(snapshot, directory / 'after', inv['sizePt'])
    previous, pixels, old_artifacts = None, None, []
    if source:
        before_snapshot = directory / 'before.pptx'
        shutil.copyfile(source, before_snapshot)
        require(sha(before_snapshot) == delta['baseSha256'], 'EDIT_DELTA_CHANGED', 'Original changed before rendering.')
        previous, before_pdf, old_images = export(before_snapshot, directory / 'before', inv['sizePt'])
        pixels = pixel_report(delta, old_images, images)
        for page in pixels:
            if page['outsidePixels']:
                findings.append(finding('EDIT_OUTSIDE_SCOPE', 'P0', 'Actual PowerPoint pixels changed outside the authorized region.',
                                        page['slide'], changedPixels=page['outsidePixels'], bounds=page['outsideBoundsPx']))
        write(directory / 'edit-delta.json', delta)
        old_artifacts = [before_snapshot, before_pdf, *old_images, directory / 'edit-delta.json', directory / 'before/export-result.json']
    visible_findings, fonts = actual_screens(inv, result, pdf, images, previous, delta)
    findings.extend(visible_findings)
    gallery = directory / 'contact-sheet.png'
    contact_sheet(directory, [{'image': image.relative_to(directory).as_posix(), 'slideId': f'Slide {i}'}
                              for i, image in enumerate(images, 1)], gallery)
    notes_path = directory / 'speaker-notes.md'
    notes_path.write_text('# Speaker Notes\n\n' + '\n\n'.join(f'## Slide {p["slide"]}\n\n{p["notes"]}' for p in inv['pages']) + '\n', encoding='utf-8')
    for i, item in enumerate(findings, 1):
        item['id'] = f'{item["priority"]}-{i:03}-{item["code"]}'
    blocked = any(item['priority'] == 'P0' for item in findings)
    artifacts = [snapshot, pdf, *images, gallery, notes_path, directory / 'inventory.json', directory / 'review-plan.json',
                 directory / 'cross-file.json', directory / 'after/export-result.json', *old_artifacts]
    report = {'contract': policy()['contract'], 'status': 'blocked' if blocked else 'awaiting-page-review', 'deckSha256': inv['sha256'],
              'policySha256': sha(POLICY_FILE), 'powerPointVersion': result['version'], 'scienceStatus': science['status'],
              'evidenceManifest': str(evidence_path) if evidence_path else None, 'evidenceManifestSha256': science.get('manifestSha256'),
              'slides': [{'slide': i, 'image': png.relative_to(directory).as_posix(), 'pngSha256': sha(png),
                          'notesSha256': digest(inv['pages'][i - 1]['notes'].encode('utf-8'))} for i, png in enumerate(images, 1)],
              'findings': findings, 'pixelDiff': pixels, 'timing': timing, 'fonts': fonts,
              'artifacts': bindings(directory, artifacts)}
    report_path = directory / 'review-report.json'
    write(report_path, report)
    template = {'reviewReportSha256': sha(report_path), 'reviewer': '', 'academicCoverage': '',
                'manualP0': [], 'rehearsal': None, 'domainReview': None,
                'pages': [{**page, 'visual': '', 'notes': '', 'science': ''} for page in report['slides']],
                'p1Dispositions': [{'id': i['id'], 'rationale': ''} for i in findings if i['priority'] == 'P1']}
    write(directory / 'page-review.template.json', template)
    return report


def finalize_review(directory, review_path):
    directory = Path(directory).resolve()
    report_path = local_file(directory / 'review-report.json')
    review_path = local_file(review_path)
    review_hash = sha(review_path)
    report, review = read(report_path), read(review_path)
    require(report['status'] == 'awaiting-page-review' and report['scienceStatus'] == 'checked'
            and not any(i['priority'] == 'P0' for i in report['findings']), 'PPTX_FINAL_BLOCKED', 'Resolve P0 findings and produce a fresh render before finalization.')
    require(report['policySha256'] == sha(POLICY_FILE) and review['reviewReportSha256'] == sha(report_path),
            'PPTX_FINAL_STALE', 'Review is for a different policy or export.')
    for relative, checksum in report['artifacts'].items():
        path = (directory / relative).resolve()
        require(path.is_relative_to(directory) and path.is_file() and sha(path) == checksum,
                'PPTX_FINAL_STALE', f'Reviewed artifact changed: {relative}')
    evidence = local_file(report['evidenceManifest'])
    require(sha(evidence) == report['evidenceManifestSha256'] and cross_file.evaluate(evidence, subject=directory / 'presentation.pptx')
            == read(directory / 'cross-file.json'), 'PPTX_FINAL_STALE', 'Source files or verified mappings changed after review.')
    require(isinstance(review['manualP0'], list) and not review['manualP0'], 'PPTX_FINAL_BLOCKED', 'Resolve manually identified P0 issues first.')
    require(review['reviewer'].strip() and review['academicCoverage'].strip(), 'PPTX_FINAL_REVIEW', 'Record substantive scientific coverage and a reviewer.')
    pages = {p['slide']: p for p in review['pages']}
    require(set(pages) == {p['slide'] for p in report['slides']} and len(pages) == len(review['pages']),
            'PPTX_FINAL_REVIEW', 'Review each exported slide exactly once.')
    for expected in report['slides']:
        page = pages[expected['slide']]
        require(all(page.get(k) == v for k, v in expected.items())
                and all(page.get(key, '').strip() for key in ('visual', 'notes', 'science')),
                'PPTX_FINAL_REVIEW', f'Slide {expected["slide"]} needs a current, page-specific review of the render, science and Notes.')
    dispositions = {d['id']: d['rationale'].strip() for d in review['p1Dispositions']}
    required = {item['id'] for item in report['findings'] if item['priority'] == 'P1'}
    require(required == dispositions.keys() and len(dispositions) == len(review['p1Dispositions']) and all(dispositions.values()),
            'PPTX_FINAL_REVIEW', 'Each P1 needs a reason for acceptance, or a new revision. P2 is optional.')
    rehearsal = review.get('rehearsal')
    domain = review.get('domainReview')
    if domain is not None:
        require_keys(domain, {'reader', 'expertise', 'rationale'}, {'reader', 'expertise', 'rationale'}, 'PPTX_FINAL_DOMAIN')
        require(all(isinstance(value, str) and value.strip() for value in domain.values()),
                'PPTX_FINAL_DOMAIN', 'Record the human reader, relevant expertise and findings before delivery.')
    final = 'ready-for-rehearsal'
    target = report['timing']['targetSeconds']
    if rehearsal is not None:
        require_keys(rehearsal, {'measuredSeconds', 'observer', 'conditions'}, {'measuredSeconds', 'observer', 'conditions'}, 'PPTX_FINAL_REHEARSAL')
        seconds = rehearsal['measuredSeconds']
        require(type(seconds) in (int, float) and math.isfinite(seconds) and seconds > 0
                and rehearsal['observer'].strip() and rehearsal['conditions'].strip(),
                'PPTX_FINAL_REHEARSAL', 'Record an actual rehearsal time, observer and conditions.')
        require(target is None or abs(seconds - target) <= target * policy()['rehearsalToleranceFraction'],
                'PPTX_FINAL_REHEARSAL', 'Measured rehearsal differs from the requested duration.')
        final = 'ready-for-delivery' if domain is not None else 'awaiting-domain-review'
    result = {'status': final, 'reviewer': review['reviewer'], 'reportSha256': sha(report_path),
              'pageReviewSha256': review_hash, 'deckSha256': report['deckSha256'],
              'rehearsal': rehearsal, 'domainReview': domain, 'acceptedP1': dispositions,
              'optionalP2': [f['id'] for f in report['findings'] if f['priority'] == 'P2']}
    require(sha(review_path) == review_hash, 'PPTX_FINAL_STALE', 'Page review changed during finalization.')
    stem = {'ready-for-rehearsal': 'rehearsal-ready', 'awaiting-domain-review': 'domain-review-pending',
            'ready-for-delivery': 'final-decision'}[final]
    output = directory / (stem + '.json')
    require(not output.exists(), 'PPTX_FINAL_EXISTS', 'Review is already finalized; create a new revision for changes.')
    write(directory / (stem + '-review.json'), review)
    write(output, result)
    return result
