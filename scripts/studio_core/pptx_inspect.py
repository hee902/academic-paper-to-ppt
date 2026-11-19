"""Inventory explicit source design and screen only measurable presentation risks."""

from collections import Counter
import re
import unicodedata

from .common import ROOT, read, require, sha
from .editorial_quality import contrast
from .pptx_edit import font_families, font_key, visual_bounds
from .pptx_parts import Deck, EMU_PER_PT, digest, find, findall, image_meta, local_file, name, placeholder, q, shape_kind, shape_meta, text_of


def policy():
    return read(ROOT / 'config/precision-review-policy.json')


def finding(code, priority, message, slide=None, shape_id=None, **details):
    return {'code': code, 'priority': priority, 'message': message, 'slide': slide, 'shapeId': shape_id, **details}


def color(container):
    fill = find(container, 'a:solidFill')
    if fill is not None and len(fill):
        node = fill[0]
        return {'kind': name(node), 'value': node.get('val'),
                'transforms': [{name(child): child.get('val')} for child in node if isinstance(child.tag, str)]}
    for form in ('noFill', 'gradFill', 'blipFill', 'pattFill', 'grpFill'):
        if find(container, 'a:' + form) is not None:
            return {'kind': form}
    return None


def text_runs(shape):
    result = []
    for run in findall(shape, 'p:txBody/a:p/a:r') + findall(shape, 'p:txBody/a:p/a:fld'):
        prop = find(run, 'a:rPr')
        value = find(run, 'a:t')
        if value is None or not value.text:
            continue
        text = value.text
        scripts = set()
        for char in text:
            label = unicodedata.name(char, '')
            if char.isdecimal() or label.startswith('LATIN'):
                scripts.add('latin')
            if label.startswith(('CJK', 'HIRAGANA', 'KATAKANA', 'HANGUL', 'BOPOMOFO')):
                scripts.add('ea')
            if label.startswith(('ARABIC', 'HEBREW', 'DEVANAGARI', 'THAI')):
                scripts.add('cs')
            if label.startswith(('GREEK', 'MATHEMATICAL')) or unicodedata.category(char) == 'Sm':
                scripts.add('math')
        faces = {slot: el.get('typeface') for slot in ('latin', 'ea', 'cs', 'sym')
                 if (el := find(prop, 'a:' + slot)) is not None and el.get('typeface')}
        attrib = prop.attrib if prop is not None else {}
        size = attrib.get('sz')
        result.append({'text': text, 'scripts': sorted(scripts), 'fonts': faces,
                       'sizePt': int(size) / 100 if size else None,
                       'spacingPt': int(attrib.get('spc', '0')) / 100,
                       'baselinePercent': int(attrib.get('baseline', '0')) / 1000,
                       'bold': attrib.get('b'), 'italic': attrib.get('i'), 'color': color(prop),
                       'field': name(run) == 'fld'})
    return result


def raster(deck, part, shape, pixel_width):
    path = deck.media(part, shape)
    if not path:
        return {'mode': 'linked-or-unmeasured'}
    data = deck.parts[path]
    meta = image_meta(data)
    result = {'part': path, 'sha256': digest(data)}
    if not meta:
        return {**result, 'mode': 'vector-or-unmeasured'}
    crop = find(shape, 'p:blipFill/a:srcRect')
    fractions = {edge: int(crop.get(edge, '0')) / 100000 if crop is not None else 0 for edge in ('l', 'r', 't', 'b')}
    box = deck.bounds(part, shape)
    result.update(meta, mode='raster', crop=fractions)
    if box is not None and min(box[2:]) > 0:
        w = meta['width'] * max(0, 1 - fractions['l'] - fractions['r'])
        h = meta['height'] * max(0, 1 - fractions['t'] - fractions['b'])
        projected = [box[2] / deck.width * pixel_width, box[3] / deck.width * pixel_width]
        result.update(visiblePixels=[round(w), round(h)], renderedPixels=[round(v) for v in projected],
                      ppi=round(min(w / (box[2] / (72 * EMU_PER_PT)), h / (box[3] / (72 * EMU_PER_PT))), 1),
                      pixelRatio=round(min(w / projected[0], h / projected[1]), 3),
                      aspectChange=round((box[2] / box[3]) / (w / h) - 1, 4) if w and h else None)
    return result


def chart_style(deck, part, shape):
    link = find(shape, './/c:chart')
    root = deck.root(deck.related(part, 'chart', link.get(q('r', 'id'))))
    return [{'name': ''.join(t.text or '' for t in findall(series, 'c:tx//c:v')),
             'fill': color(find(series, 'c:spPr')), 'line': color(find(series, 'c:spPr/a:ln')),
             'points': [{'idx': point.get('val'), 'fill': color(find(data, 'c:spPr'))}
                        for data in findall(series, 'c:dPt') if (point := find(data, 'c:idx')) is not None]}
            for series in findall(root, './/c:ser')]


def design_themes(deck):
    themes = []
    for path in deck.parts:
        if not re.search(r'/theme/[^/]+\.xml$', path, re.IGNORECASE):
            continue
        theme = deck.root(path)
        elements = find(theme, 'a:themeElements')
        font_scheme = find(elements, 'a:fontScheme')
        if font_scheme is None:
            continue
        entries = {}
        for section in ('majorFont', 'minorFont'):
            node = find(font_scheme, 'a:' + section)
            entries[section] = {name(el): el.get('typeface') for el in node if el.get('typeface') and name(el) != 'font'} if node is not None else {}
        palette = {}
        colors = find(elements, 'a:clrScheme')
        if colors is not None:
            for node in colors:
                if isinstance(node.tag, str) and len(node):
                    palette[name(node)] = node[0].get('lastClr') or node[0].get('val')
        themes.append({'part': path, 'name': theme.get('name'), 'fonts': entries, 'palette': palette})
    return themes


def background(deck, part, root):
    candidates = [(part, root)]
    layout = deck.related(part, 'slideLayout', optional=True)
    if layout:
        candidates.append((layout, deck.root(layout)))
        master = deck.related(layout, 'slideMaster', optional=True)
        if master:
            candidates.append((master, deck.root(master)))
    for path, doc in candidates:
        node = find(doc, 'p:cSld/p:bg')
        if node is not None:
            return {'part': path, 'fill': color(find(node, 'p:bgPr')), 'themeReference': find(node, 'p:bgRef') is not None}
    return {'part': None, 'fill': None, 'themeReference': True}


def style_inventory(deck, part, node):
    prop = find(node, 'p:spPr')
    line = find(prop, 'a:ln')
    geom = find(prop, 'a:prstGeom')
    body = find(node, 'p:txBody/a:bodyPr')
    return {'geometry': geom.get('prst') if geom is not None else None,
            'geometryAdjustments': [x.get('fmla') for x in findall(geom, 'a:avLst/a:gd')],
            'fill': color(prop), 'stroke': color(line), 'lineWidthEMU': line.get('w') if line is not None else None,
            'effects': [name(el) for el in findall(prop, 'a:effectLst/*') if isinstance(el.tag, str)],
            'marginEMU': {k: body.get(k) for k in ('lIns', 'tIns', 'rIns', 'bIns')} if body is not None else {},
            'wrap': body.get('wrap', 'inherited/default') if body is not None else None,
            'paragraphAlign': [el.get('algn') for el in findall(node, 'p:txBody/a:p/a:pPr')],
            'chartColors': chart_style(deck, part, node) if shape_kind(node) == 'chart' else None}


def explicit_hex(fill):
    if fill and fill.get('kind') == 'srgbClr' and not fill.get('transforms'):
        return fill['value']
    return None


def inspect(path):
    path = local_file(path)
    source_hash = sha(path)
    deck = Deck(path)
    options = policy()
    known = font_families()
    pages, findings = [], []
    all_faces, all_sizes, colors, grid_x, grid_y = Counter(), Counter(), Counter(), Counter(), Counter()
    for number, part in enumerate(deck.slides, 1):
        root = deck.root(part)
        page_bg = background(deck, part, root)
        _, _, notes = deck.notes(part)
        objects = []
        for node in deck.shapes(part, root):
            meta = shape_meta(node)
            object_id = meta.get('id')
            ph = placeholder(node)
            shape = {'id': object_id, 'name': meta.get('name'), 'kind': shape_kind(node),
                     'bounds': visual_bounds(deck, part, node), 'placeholder': ph.get('type', 'obj') if ph is not None else None,
                     'text': text_of(node), 'textWithScripts': text_of(node, math_scripts=True),
                     'nativeMath': find(node, './/m:oMath') is not None, 'runs': text_runs(node),
                     'style': style_inventory(deck, part, node)}
            objects.append(shape)
            rect = shape['bounds']
            if rect:
                x, y, w, h = rect
                grid_x[round(x, 3)] += 1
                grid_y[round(y, 3)] += 1
                if min(x, y) < -.02 or max(x + w, y + h) > 1.02:
                    findings.append(finding('OBJECT_BLEED', 'P1', 'Check intentional bleed or clipping in the actual render.', number, object_id))
            if shape['kind'] == 'picture':
                picture = raster(deck, part, node, options['renderWidth'])
                shape['image'] = picture
                if rect and rect[2] * rect[3] >= options['largeRasterAreaFraction'] and picture.get('ppi') is not None:
                    if picture['ppi'] < options['minimumLargeRasterPpi'] or picture['pixelRatio'] < options['minimumLargeRasterPixelRatio']:
                        findings.append(finding('RASTER_LEGIBILITY', 'P1', 'Few source pixels for the displayed area; inspect small labels at presentation size.', number, object_id))
                if abs(picture.get('aspectChange') or 0) > .025:
                    findings.append(finding('RASTER_ASPECT', 'P1', 'Displayed and visible source aspect ratios differ; check for distortion.', number, object_id))
            elif shape['kind'] == 'group':
                nested = [child for child in node.iter(q('p', 'sp')) if text_of(child)]
                shape['nestedTexts'] = [text_of(child, math_scripts=True) for child in nested]
                shape['nestedTextRuns'] = {shape_meta(child).get('id'): text_runs(child) for child in nested}
            by_script = {script: set() for script in ('latin', 'ea', 'cs', 'math')}
            for run in shape['runs']:
                all_faces.update(run['fonts'].values())
                if run['sizePt'] is not None:
                    all_sizes[run['sizePt']] += 1
                if explicit_hex(run['color']):
                    colors[explicit_hex(run['color'])] += 1
                for script in run['scripts']:
                    face = run['fonts'].get(script if script != 'math' else 'latin')
                    if face and not face.startswith('+'):
                        by_script[script].add(face)
            shape['activeExplicitFonts'] = {k: sorted(v) for k, v in by_script.items() if v}
            missing = sorted({face for faces in by_script.values() for face in faces if known and font_key(face) not in known})
            if missing:
                findings.append(finding('FONT_UNAVAILABLE', 'P1', 'Declared fonts have no matching registered family on this machine.', number, object_id, fonts=missing))
            if any(len({font_key(face) for face in faces}) > 1 for faces in by_script.values()):
                findings.append(finding('MIXED_SCRIPT_FONT', 'P1', 'Multiple fonts occur within one script class. Verify intentional hierarchy or substitution.', number, object_id))
            if any(abs(run['spacingPt']) > options['maximumTrackingReviewPt'] for run in shape['runs']):
                findings.append(finding('WIDE_TRACKING', 'P1', 'Explicit tracking exceeds the review threshold.', number, object_id))
            if any(run['sizePt'] and run['sizePt'] < options['minimumTextSizeReviewPt'] for run in shape['runs']):
                findings.append(finding('SMALL_TYPE', 'P1', 'Explicit run size is below the legibility review threshold.', number, object_id))
            if any(abs(run['baselinePercent']) > 85 for run in shape['runs']):
                findings.append(finding('MATH_BASELINE', 'P1', 'Unusually large superscript/subscript displacement.', number, object_id))
            fill = shape['style']['fill']
            if explicit_hex(fill):
                colors[explicit_hex(fill)] += 1
            fg = {explicit_hex(run['color']) for run in shape['runs']} - {None}
            bg = explicit_hex(fill)
            # The inherited slide background is only applicable when no object sits behind the text.
            if not bg and len(objects) == 1:
                bg = explicit_hex(page_bg['fill'])
            if bg and any(contrast(fg_color, bg) < 3 for fg_color in fg):
                findings.append(finding('LOW_SOLID_CONTRAST', 'P1', 'Explicit foreground/background colors have low contrast.', number, object_id))
        if sum(len(obj['text']) for obj in objects) > options['textDensityReviewCharacters']:
            findings.append(finding('DENSE_VISIBLE_TEXT', 'P1', 'Review visible text density and what can move to Notes.', number))
        pages.append({'slide': number, 'part': part, 'background': page_bg, 'objects': objects,
                      'notes': text_of(notes) if notes is not None else '',
                      'notesRuns': text_runs(notes) if notes is not None else []})
    require(source_hash == sha(path), 'PPTX_CHANGED', 'PPTX changed while it was being inspected.')
    return {'sha256': source_hash, 'sizePt': [deck.width / EMU_PER_PT, deck.height / EMU_PER_PT],
            'slideCount': len(pages), 'pages': pages, 'findings': findings,
            'designProfile': {'themes': design_themes(deck), 'explicitFonts': dict(all_faces),
                              'explicitSizesPt': dict(all_sizes.most_common()), 'literalColors': dict(colors.most_common()),
                              'leftGrid': grid_x.most_common(10), 'topGrid': grid_y.most_common(10),
                              'limits': 'Direct properties and source themes. Inheritance, chart fonts, picture text and actual glyphs need render verification.'}}
