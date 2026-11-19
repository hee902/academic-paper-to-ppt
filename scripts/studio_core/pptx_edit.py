"""Apply explicit, source-bound edits while preserving unrelated OOXML parts."""

from copy import deepcopy
from io import BytesIO
from pathlib import Path
import math
import os
import posixpath
import re
import shutil
import unicodedata

from lxml import etree as ET
from PIL import Image

from .common import Blocked, read, require, sha, write
from .pptx_parts import (Deck, EMU_PER_PT, NS, SLIDE_TREE, digest, find, findall, image_meta,
                         local_file, name, placeholder, q, rect_of_transform, rels_path,
                         shape_kind, shape_meta, text_of, transform_of, write_package, xml_bytes)


EDIT_SCHEMA = 'pptx-local-edit-v1'
FONT_SLOTS = ('latin', 'ea', 'cs', 'sym')
GEOMETRY = ('rect', 'marginsPt', 'align')
FIELDS = frozenset(('text', 'font', 'fontSizePt', 'textColor', 'fillColor', 'lineColor',
                    'image', 'reconstruction', *GEOMETRY))
FILL_TAGS = ('noFill', 'solidFill', 'gradFill', 'blipFill', 'pattFill', 'grpFill')


def font_key(value):
    return ''.join(c for c in unicodedata.normalize('NFKC', str(value)).casefold() if c.isalnum())


def font_families():
    """Enumerate font families registered in Windows for this account/machine."""
    try:
        import winreg
    except ImportError:
        return {}
    result = {}
    path = r'Software\Microsoft\Windows NT\CurrentVersion\Fonts'
    fonts = Path(os.environ.get('SystemRoot', r'C:\Windows')) / 'Fonts'
    for hive in (winreg.HKEY_LOCAL_MACHINE, winreg.HKEY_CURRENT_USER):
        try:
            with winreg.OpenKey(hive, path) as key:
                for index in range(winreg.QueryInfoKey(key)[1]):
                    label, target, _ = winreg.EnumValue(key, index)
                    if not isinstance(target, str) or not target:
                        continue
                    file = Path(os.path.expandvars(target))
                    if not (file if file.is_absolute() else fonts / file).is_file():
                        continue
                    families = re.sub(r'\s*\([^)]*\)\s*$', '', label).split(' & ')
                    for family in families:
                        if family.strip():
                            result[font_key(family)] = family
        except OSError:
            continue
    for alias, canonical in {'微软雅黑': 'Microsoft YaHei', '等线': 'DengXian',
                             '思源黑体': 'Source Han Sans SC'}.items():
        if font_key(canonical) in result:
            result[font_key(alias)] = result[font_key(canonical)]
    return result


def require_keys(obj, allowed, required, code):
    require(isinstance(obj, dict) and required <= obj.keys() <= allowed, code,
            f'Expected fields {sorted(required)}, with optional fields {sorted(allowed - required)}.')


def region(value):
    require(isinstance(value, list) and len(value) == 4
            and all(type(v) in (int, float) and math.isfinite(v) for v in value),
            'EDIT_REGION', 'Use four finite normalized coordinates [x,y,width,height].')
    x, y, w, h = value
    require(min(x, y) >= 0 and min(w, h) > 0 and max(x + w, y + h) <= 1.000001,
            'EDIT_REGION', 'Region must fit on the slide.')
    return value


def inside(rect, area):
    if not rect:
        return False
    x, y, w, h = rect
    a, b, c, d = area
    tolerance = 1e-5
    return (x >= a - tolerance and y >= b - tolerance and x + w <= a + c + tolerance
            and y + h <= b + d + tolerance)


def visual_bounds(deck, part, shape):
    box = deck.bounds(part, shape)
    if box is None:
        return None
    transform = transform_of(shape)
    angle = int(transform.get('rot', '0')) if transform is not None else 0
    if angle:
        x, y, width, height = box
        sine, cosine = abs(math.sin(math.radians(angle / 60000))), abs(math.cos(math.radians(angle / 60000)))
        w, h = width * cosine + height * sine, height * cosine + width * sine
        box = [x + (width - w) / 2, y + (height - h) / 2, w, h]
    return deck.normalized(box)


def serial(root):
    return ET.tostring(root, method='c14n', with_comments=True)


def mask_objects(deck, part, root, ids):
    root = deepcopy(root)
    for shape in deck.shapes(part, root):
        if shape_meta(shape).get('id') in ids:
            shape.getparent().remove(shape)
    return serial(root)


def fields_for(shape):
    body = find(shape, 'p:txBody')
    require(body is not None and find(body, './/m:oMath') is None and find(body, './/m:oMathPara') is None,
            'EDIT_TEXT_TYPE', 'Expected ordinary text runs; native math objects need a separate verified edit.')
    return body


def runs_for(shape):
    body = fields_for(shape)
    runs = [r for r in findall(body, 'a:p/a:r') if find(r, 'a:t') is not None and find(r, 'a:t').text]
    require(runs and not findall(body, 'a:p/a:fld'), 'EDIT_TEXT_TYPE',
            'Expected editable, nonempty text runs; dynamic fields are preserved.')
    return runs


def replace_text(shape, edit):
    require_keys(edit, {'from', 'to'}, {'from', 'to'}, 'EDIT_TEXT')
    before, after = edit['from'], edit['to']
    require(isinstance(before, str) and isinstance(after, str) and before.strip() and after.strip()
            and before != after and not re.search(r'[\x00-\x1f]', before + after), 'EDIT_TEXT',
            'Use a distinct, nonempty single-run replacement with no control characters.')
    matches = [(find(run, 'a:t'), (find(run, 'a:t').text or '').count(before)) for run in runs_for(shape)]
    require(sum(count for _, count in matches) == 1 and text_of(shape).count(before) == 1, 'EDIT_TEXT_MATCH',
            f'Cannot locate {before!r} as one exact match in a single text run.')
    token = next(token for token, count in matches if count)
    token.text = token.text.replace(before, after, 1)
    return {'from': before, 'to': after}


def font_properties(run):
    prop = find(run, 'a:rPr')
    if prop is None:
        prop = ET.Element(q('a', 'rPr'))
        run.insert(0, prop)
    return prop


def set_font(shape, settings, available):
    settings = {'name': settings} if isinstance(settings, str) else settings
    require_keys(settings, {'name', 'fallback', 'slots'}, {'name'}, 'EDIT_FONT')
    requested = settings['name']
    require(isinstance(requested, str) and requested.strip(), 'EDIT_FONT', 'Use a named font family.')
    face = available.get(font_key(requested))
    if not face and settings.get('fallback'):
        face = available.get(font_key(settings['fallback']))
    require(face, 'FONT_UNAVAILABLE', f'{requested} is unavailable. Use an installed font or specify an approved fallback.')
    slots = settings.get('slots', list(FONT_SLOTS[:3]))
    require(isinstance(slots, list) and slots and len(set(slots)) == len(slots)
            and set(slots) <= set(FONT_SLOTS), 'EDIT_FONT', 'Use explicit latin, ea, cs or sym slots.')
    prior = set()
    count = 0
    for run in runs_for(shape):
        prop = font_properties(run)
        for slot in slots:
            item = find(prop, 'a:' + slot)
            if item is None:
                item = ET.Element(q('a', slot))
                later = set(FONT_SLOTS[FONT_SLOTS.index(slot) + 1:]) | {'hlinkClick', 'hlinkMouseOver', 'rtl', 'extLst'}
                index = next((i for i, child in enumerate(prop) if isinstance(child.tag, str) and name(child) in later), len(prop))
                prop.insert(index, item)
            prior.add((slot, item.get('typeface') or 'inherited'))
            item.set('typeface', face)
            count += 1
    return {'requested': requested, 'applied': face, 'fallbackUsed': font_key(requested) not in available,
            'slots': slots, 'previous': sorted(prior), 'runSlots': count}


def set_solid(parent, color, before):
    require(isinstance(color, str) and re.fullmatch(r'#?[0-9a-fA-F]{6}', color), 'EDIT_COLOR', 'Use an sRGB color such as #214D66.')
    value = color.removeprefix('#').upper()
    previous = None
    for child in list(parent):
        if child.tag in {q('a', tag) for tag in FILL_TAGS}:
            require(name(child) in ('solidFill', 'noFill'), 'EDIT_COLOR_TYPE',
                    'A gradient, image or patterned fill cannot be replaced as a simple color edit.')
            if name(child) == 'solidFill':
                require(len(child) == 1 and all(name(t).startswith('alpha') for t in child[0]),
                        'EDIT_COLOR_TYPE', 'Color transforms other than transparency need a reviewed style change.')
                old = child[0]
                previous = {'type': name(old), 'value': old.get('val')}
                if old.tag == q('a', 'srgbClr'):
                    old.set('val', value)
                    return previous, value
                rgb = ET.Element(q('a', 'srgbClr'), val=value)
                rgb.extend(deepcopy(list(old)))
                rgb.tail = old.tail
                child.replace(old, rgb)
                return previous, value
            previous = name(child)
            parent.remove(child)
    node = ET.Element(q('a', 'solidFill'))
    ET.SubElement(node, q('a', 'srgbClr'), val=value)
    i = next((i for i, child in enumerate(parent) if isinstance(child.tag, str) and name(child) in before), len(parent))
    parent.insert(i, node)
    return previous, value


def set_box(deck, shape, field, value):
    require(shape_kind(shape) in ('shape', 'text', 'picture'), 'EDIT_GEOMETRY', 'Choose a simple text box, shape or picture.')
    if field == 'rect':
        value = region(value)
        transform = transform_of(shape)
        old = rect_of_transform(transform)
        require(old is not None and not int(transform.get('rot', '0')), 'EDIT_GEOMETRY',
                'The rectangle needs an explicit, unrotated transform.')
        x, y, w, h = [round(v * extent) for v, extent in zip(value, (deck.width, deck.height) * 2)]
        if shape_kind(shape) == 'picture':
            require(old[2] > 0 and old[3] > 0 and h > 0 and abs((w / h) / (old[2] / old[3]) - 1) <= .005,
                    'EDIT_IMAGE_ASPECT', 'Resize pictures without changing their original display aspect ratio.')
        find(transform, 'a:off').attrib.update({'x': str(x), 'y': str(y)})
        find(transform, 'a:ext').attrib.update({'cx': str(w), 'cy': str(h)})
        return {'from': deck.normalized(old), 'to': value}
    body = fields_for(shape)
    if field == 'marginsPt':
        require(isinstance(value, list) and len(value) == 4 and all(type(v) in (int, float) and 0 <= v <= 60 for v in value),
                'EDIT_GEOMETRY', 'Use left, top, right and bottom margins in points.')
        node = find(body, 'a:bodyPr')
        old = [node.get(key) for key in ('lIns', 'tIns', 'rIns', 'bIns')]
        for key, number in zip(('lIns', 'tIns', 'rIns', 'bIns'), value):
            node.set(key, str(round(number * EMU_PER_PT)))
        return {'fromEMU': old, 'toPt': value}
    alignments = {'left': 'l', 'center': 'ctr', 'right': 'r'}
    require(value in alignments, 'EDIT_GEOMETRY', 'Alignment must be left, center or right.')
    previous = []
    for paragraph in findall(body, 'a:p'):
        prop = find(paragraph, 'a:pPr')
        if prop is None:
            prop = ET.Element(q('a', 'pPr'))
            paragraph.insert(0, prop)
        previous.append(prop.get('algn'))
        prop.set('algn', alignments[value])
    return {'from': previous, 'to': value}


def locate(deck, original, part, selector):
    candidates = []
    for shape in deck.shapes(part, original):
        meta = shape_meta(shape)
        if 'id' in selector and str(selector['id']) != meta.get('id'):
            continue
        if 'name' in selector and selector['name'] != meta.get('name'):
            continue
        if 'kind' in selector and selector['kind'] != shape_kind(shape):
            continue
        if 'text' in selector and selector['text'] != text_of(shape):
            continue
        if 'region' in selector and not inside(visual_bounds(deck, part, shape), selector['region']):
            continue
        candidates.append(meta.get('id'))
    expected = selector.get('expectedPerSlide', 1)
    require(type(expected) is int and expected > 0 and len(candidates) == expected and len(set(candidates)) == expected,
            'EDIT_TARGET_UNCERTAIN', f'{part}: expected {expected} target(s), found {candidates}. Refine the selector.')
    return candidates


def bound_attachment(plan_dir, details):
    path = local_file(plan_dir / details['path'])
    require(sha(path) == details['sha256'], 'EDIT_ATTACHMENT_CHANGED', f'Attachment hash differs: {path.name}')
    return path


def replace_picture(deck, part, shape, options, plan_dir, relation_roots, added):
    keys = {'path', 'sha256', 'treatment', 'reason'}
    require_keys(options, keys, keys, 'EDIT_IMAGE')
    treatments = ('pixel-enlargement', 'enhancement', 'higher-quality-source')
    require(options['treatment'] in treatments and isinstance(options['reason'], str) and options['reason'].strip(),
            'EDIT_IMAGE', 'Record the actual image treatment and source reason.')
    require(shape_kind(shape) == 'picture' and len(findall(shape, './/a:blip')) == 1,
            'EDIT_IMAGE_TYPE', 'Choose a single embedded, non-SVG picture.')
    old_path = deck.media(part, shape)
    require(old_path is not None, 'EDIT_IMAGE_TYPE', 'A linked or missing picture cannot be edited locally.')
    blip = find(shape, 'p:blipFill/a:blip')
    require(len(blip) == 0 and blip.get(q('r', 'link')) is None, 'EDIT_IMAGE_TYPE',
            'Picture has effects or an alternate media stream; use a reviewed reconstruction.')
    path = bound_attachment(plan_dir, options)
    require(path.stat().st_size <= 100 * 1024**2, 'EDIT_IMAGE_TYPE', 'Replacement image is too large.')
    data = path.read_bytes()
    require(digest(data) == options['sha256'], 'EDIT_ATTACHMENT_CHANGED', 'Replacement image changed while reading.')
    before, after = image_meta(deck.parts[old_path]), image_meta(data)
    require(before and after and after['format'] in ('PNG', 'JPEG') and before['format'] == after['format'],
            'EDIT_IMAGE_TYPE', 'Use a readable embedded PNG or JPEG of the same format.')
    require(abs((after['width'] / after['height']) / (before['width'] / before['height']) - 1) <= .005,
            'EDIT_IMAGE_ASPECT', 'Replacement must preserve the source aspect ratio within 0.5%.')
    with Image.open(BytesIO(data)) as image:
        image.verify()
    image_change = {'from': {**before, 'sha256': digest(deck.parts[old_path])}, 'to': {**after, 'sha256': digest(data)},
                    'treatment': options['treatment'], 'reason': options['reason']}
    if data == deck.parts[old_path]:
        return image_change
    suffix = Path(old_path).suffix
    target = posixpath.join(posixpath.dirname(old_path), 'studio-' + digest(data) + suffix)
    require(target not in deck.parts or deck.parts[target] == data, 'EDIT_IMAGE_TYPE', 'Media path collision.')
    if target not in deck.parts:
        added[target] = data
    relation_path = rels_path(part)
    if relation_path not in relation_roots:
        relation_roots[relation_path] = (deck.root(relation_path), set())
    rels, ids = relation_roots[relation_path]
    existing = {rel.get('Id') for rel in rels}
    serial_no = 1
    while f'rId{serial_no}' in existing:
        serial_no += 1
    rel_id = f'rId{serial_no}'
    ET.SubElement(rels, q('pr', 'Relationship'), Id=rel_id, Type=NS['r'] + '/image',
                  Target=posixpath.relpath(target, posixpath.dirname(part)))
    ids.add(rel_id)
    blip.set(q('r', 'embed'), rel_id)
    return image_change


def donor_shapes(plan_dir, record):
    require_keys(record, {'path', 'sha256', 'slide'}, {'path', 'sha256', 'slide'}, 'EDIT_DONOR')
    donor = Deck(bound_attachment(plan_dir, record))
    require(sha(donor.path) == record['sha256'], 'EDIT_ATTACHMENT_CHANGED', 'Donor changed while reading.')
    donor.check_safe()
    part = donor.slide_part(record['slide'])
    root = donor.root(part)
    require(find(root, 'p:timing') is None, 'EDIT_DONOR', 'Animated donor pages are unsupported.')
    nodes = donor.shapes(part, root)
    require(nodes, 'EDIT_DONOR', 'Donor page has no editable shapes.')
    for node in nodes:
        require(shape_kind(node) in ('text', 'shape', 'connector') and donor.bounds(part, node)
                and inside(visual_bounds(donor, part, node), [0, 0, 1, 1]) and placeholder(node) is None and not any(
                    attr.startswith('{' + NS['r'] + '}') for el in node.iter() for attr in el.attrib),
                'EDIT_DONOR', 'Donor must use standalone native shapes/text, without links, placeholders, media or charts.')
    return donor, [deepcopy(node) for node in nodes]


def unsupported_restructure(root):
    return (find(root, 'p:timing') is not None or find(root, './/a:stCxn') is not None
            or find(root, './/a:endCxn') is not None)


def reconstruct_picture(deck, part, shape, options, plan_dir):
    keys = {'donor', 'originalImageSha256', 'transcription', 'sourceLocator', 'reviewer', 'rationale'}
    require_keys(options, keys, keys, 'EDIT_RECONSTRUCTION')
    require(all(isinstance(options[key], str) and options[key].strip() for key in ('sourceLocator', 'reviewer', 'rationale')),
            'EDIT_RECONSTRUCTION', 'Provide the original locator and a source-based transcription review.')
    require(shape_kind(shape) == 'picture' and not unsupported_restructure(shape.getroottree().getroot()),
            'EDIT_RECONSTRUCTION', 'Select an independent picture on a page without animations or attached connectors.')
    source = deck.media(part, shape)
    require(source and digest(deck.parts[source]) == options['originalImageSha256'], 'EDIT_RECONSTRUCTION',
            'The embedded original picture hash does not match the reviewed original.')
    crop = find(shape, 'p:blipFill/a:srcRect')
    transform = transform_of(shape)
    bounds = rect_of_transform(transform)
    require(bounds and min(bounds[2:]) > 0 and all(transform.get(key) in (None, '0', 'false') for key in ('rot', 'flipH', 'flipV'))
            and (crop is None or not any(int(value) for value in crop.attrib.values())),
            'EDIT_RECONSTRUCTION', 'Only uncropped, unrotated originals can be safely replaced with editable shapes.')
    donor, nodes = donor_shapes(plan_dir, options['donor'])
    require(abs((donor.width / donor.height) / (bounds[2] / bounds[3]) - 1) <= .005,
            'EDIT_RECONSTRUCTION', 'The donor canvas must match the target image aspect ratio.')
    observed = [text_of(node, math_scripts=True) for node in nodes if text_of(node)]
    require(observed and observed == options['transcription'], 'EDIT_RECONSTRUCTION_TEXT',
            'Donor text, order or mathematical scripts differ from the verified transcription.')
    tree = shape.getparent()
    used = {int(el.get('id')) for el in findall(tree, './/p:cNvPr')}
    next_id = max(used) + 1
    for node in nodes:
        shape_meta(node).set('id', str(next_id))
        next_id += 1
    group = ET.Element(q('p', 'grpSp'))
    props = ET.SubElement(group, q('p', 'nvGrpSpPr'))
    props.append(deepcopy(shape_meta(shape)))
    ET.SubElement(props, q('p', 'cNvGrpSpPr'))
    ET.SubElement(props, q('p', 'nvPr'))
    group_transform = ET.SubElement(ET.SubElement(group, q('p', 'grpSpPr')), q('a', 'xfrm'))
    group_transform.extend((deepcopy(find(transform, 'a:off')), deepcopy(find(transform, 'a:ext'))))
    ET.SubElement(group_transform, q('a', 'chOff'), x='0', y='0')
    ET.SubElement(group_transform, q('a', 'chExt'), cx=str(donor.width), cy=str(donor.height))
    group.extend(nodes)
    tree.replace(shape, group)
    return group, {'imageSha256': options['originalImageSha256'], 'donorSha256': options['donor']['sha256'],
                   'editableObjects': len(nodes), 'transcription': observed, 'reviewer': options['reviewer'],
                   'sourceLocator': options['sourceLocator'], 'rationale': options['rationale']}


def revise(input_path, plan_path, output):
    """Stage a patch as a new directory; every mutable object is selected on the base."""
    base = local_file(input_path)
    plan_path = local_file(plan_path)
    plan_hash = sha(plan_path)
    plan = read(plan_path)
    require(sha(plan_path) == plan_hash, 'EDIT_PLAN_CHANGED', 'Edit plan changed while reading.')
    require_keys(plan, {'schema', 'mode', 'baseSha256', 'operations', 'redesign'},
                 {'schema', 'mode', 'baseSha256', 'operations'}, 'EDIT_PLAN')
    mode = plan['mode']
    require(plan['schema'] == EDIT_SCHEMA and mode in ('A', 'B', 'C'), 'EDIT_PLAN', 'Choose edit mode A, B or C.')
    base_hash = sha(base)
    require(base_hash == plan['baseSha256'], 'EDIT_BASE_CHANGED', 'Plan is for another version of the PPTX.')
    output = Path(output).resolve()
    require(not output.exists(), 'EDIT_OUTPUT_EXISTS', 'Use a new output directory for every revision.')
    deck = Deck(base)
    deck.check_safe()
    require(isinstance(plan['operations'], list) and (plan['operations'] or mode == 'C'),
            'EDIT_PLAN', 'Provide explicit edit operations.')
    require((mode == 'C') == bool(plan.get('redesign')), 'EDIT_MODE', 'Full-page replacements must use explicit mode C.')
    roots, original, touched, relation_roots, added = {}, {}, {}, {}, {}
    seen, changes, unchanged, full_pages = set(), [], [], set()
    available = font_families() if any('font' in op.get('set', {}) for op in plan['operations']) else {}

    for op in plan['operations']:
        require_keys(op, {'select', 'set', 'contentChange'}, {'select', 'set'}, 'EDIT_OPERATION')
        selector, values = op['select'], op['set']
        content = op.get('contentChange', 'unspecified')
        require(content in ('unspecified', 'presentation-only', 'study-claim'), 'EDIT_OPERATION',
                'Use presentation-only or study-claim for the content change.')
        require_keys(selector, {'slide', 'slides', 'id', 'name', 'kind', 'text', 'region', 'notes', 'expectedPerSlide'}, set(), 'EDIT_SELECTOR')
        require(bool('slide' in selector) != bool('slides' in selector), 'EDIT_SELECTOR', 'Specify slide or slides, exactly once.')
        slides = [selector['slide']] if 'slide' in selector else selector['slides']
        require(isinstance(slides, list) and slides and len(set(slides)) == len(slides), 'EDIT_SELECTOR', 'Use distinct slide numbers.')
        require_keys(values, FIELDS, set(), 'EDIT_FIELDS')
        require(values, 'EDIT_FIELDS', 'Select at least one field.')
        is_notes = selector.get('notes') is True
        if is_notes:
            require(set(selector) <= {'slide', 'slides', 'notes'} and set(values) == {'text'}, 'EDIT_NOTES',
                    'Notes editing accepts an explicit slide and one exact text replacement.')
        else:
            require(mode != 'C' and set(selector) & {'id', 'name', 'kind', 'text', 'region'},
                    'EDIT_SELECTOR', 'Provide an object identifier, exact content, kind or region.')
            require('region' in selector or mode != 'B', 'EDIT_MODE', 'Mode B requires an authorized region.')
        if 'region' in selector:
            region(selector['region'])
        if 'reconstruction' in values:
            require(mode == 'B' and len(values) == 1, 'EDIT_RECONSTRUCTION', 'Use a dedicated mode B picture operation.')

        for number in slides:
            slide_part = deck.slide_part(number)
            part = slide_part
            if is_notes:
                part, _, body = deck.notes(slide_part)
                require(body is not None, 'EDIT_NOTES', f'Slide {number} has no editable notes body.')
                ids = [shape_meta(body).get('id')]
            if part not in roots:
                original[part] = deck.root(part)
                roots[part] = deepcopy(original[part])
                touched[part] = set()
            if not is_notes:
                ids = locate(deck, original[part], part, selector)
            for shape in deck.shapes(part, roots[part]):
                meta = shape_meta(shape)
                target_id = meta.get('id')
                if target_id not in ids:
                    continue
                tags = {(part, target_id, field) for field in values}
                require(not seen & tags, 'EDIT_OVERLAP', f'The same field is edited twice on slide {number}, shape {target_id}.')
                seen.update(tags)
                before = None if is_notes else visual_bounds(deck, part, shape)
                require(is_notes or before is not None, 'EDIT_GEOMETRY', f'Shape {target_id} has no reliable frame for verification.')
                prior = serial(shape)
                before_text = text_of(shape) if 'text' in values else None
                delta = {}
                if 'text' in values:
                    text = values['text']
                    if isinstance(text, dict) and 'bySlide' in text:
                        require_keys(text, {'bySlide'}, {'bySlide'}, 'EDIT_TEXT')
                        require(set(text['bySlide']) == {str(s) for s in slides} and len(ids) == 1,
                                'EDIT_TEXT', 'Supply one exact replacement per selected slide.')
                        text = text['bySlide'][str(number)]
                    delta['text'] = replace_text(shape, text)
                for field, value in values.items():
                    if field == 'font':
                        delta[field] = set_font(shape, value, available)
                    elif field == 'fontSizePt':
                        require(type(value) in (int, float) and 5 <= value <= 120, 'EDIT_FONT', 'Use a point size between 5 and 120.')
                        props = [font_properties(run) for run in runs_for(shape)]
                        delta[field] = {'fromHundredths': [p.get('sz') for p in props], 'toPt': value}
                        for prop in props:
                            prop.set('sz', str(round(value * 100)))
                    elif field == 'textColor':
                        delta[field] = [set_solid(font_properties(run), value, set(FONT_SLOTS) | {
                            'effectLst', 'effectDag', 'highlight', 'uLnTx', 'uLn', 'uFillTx', 'uFill',
                            'hlinkClick', 'hlinkMouseOver', 'rtl', 'extLst'}) for run in runs_for(shape)]
                    elif field in ('fillColor', 'lineColor'):
                        prop = find(shape, 'p:spPr')
                        require(prop is not None and shape_kind(shape) in ('shape', 'text', 'connector'),
                                'EDIT_COLOR', 'Use a simple native shape for fill or line edits.')
                        if field == 'lineColor':
                            line = find(prop, 'a:ln')
                            if line is None:
                                line = ET.Element(q('a', 'ln'))
                                i = next((i for i, c in enumerate(prop) if isinstance(c.tag, str) and
                                          name(c) in ('effectLst', 'effectDag', 'scene3d', 'sp3d', 'extLst')), len(prop))
                                prop.insert(i, line)
                            delta[field] = set_solid(line, value, {'prstDash', 'custDash', 'round', 'bevel', 'miter', 'headEnd', 'tailEnd', 'extLst'})
                        else:
                            delta[field] = set_solid(prop, value, {'ln', 'effectLst', 'effectDag', 'scene3d', 'sp3d', 'extLst'})
                    elif field in GEOMETRY:
                        delta[field] = set_box(deck, shape, field, value)
                    elif field == 'image':
                        delta[field] = replace_picture(deck, part, shape, value, plan_path.parent, relation_roots, added)
                    elif field == 'reconstruction':
                        shape, delta[field] = reconstruct_picture(deck, part, shape, value, plan_path.parent)
                if serial(shape) == prior:
                    unchanged.append({'slide': number, 'shapeId': target_id, 'name': meta.get('name'), 'fields': sorted(values)})
                    continue
                after = None if is_notes else visual_bounds(deck, part, shape)
                if 'region' in selector:
                    require(inside(before, selector['region']) and inside(after, selector['region']), 'EDIT_REGION_ESCAPE',
                            f'Slide {number}, shape {target_id} leaves the authorized region.')
                touched[part].add(target_id)
                changes.append({'slide': number, 'shapeId': target_id, 'name': meta.get('name'), 'notes': is_notes,
                                'part': part, 'beforeBounds': before, 'afterBounds': after, 'properties': delta,
                                'authorizedRegion': selector.get('region'), 'contentChange': content,
                                **({'beforeText': before_text, 'afterText': text_of(shape)} if before_text is not None else {})})

    for replace in plan.get('redesign', []):
        require_keys(replace, {'slide', 'donor', 'reason'}, {'slide', 'donor', 'reason'}, 'EDIT_RED_DESIGN')
        number = replace['slide']
        part = deck.slide_part(number)
        require(part not in roots and isinstance(replace['reason'], str) and replace['reason'].strip(),
                'EDIT_RED_DESIGN', 'Name the explicitly approved page replacement and its reason.')
        original[part] = deck.root(part)
        root = deepcopy(original[part])
        require(not unsupported_restructure(root), 'EDIT_RED_DESIGN', 'Cannot replace a page with animations or attached connectors.')
        donor, nodes = donor_shapes(plan_path.parent, replace['donor'])
        require((deck.width, deck.height) == (donor.width, donor.height), 'EDIT_RED_DESIGN', 'Donor and recipient canvas sizes must match.')
        tree = find(root, SLIDE_TREE)
        old = deck.shapes(part, root)
        require(len(old) == len([el for el in tree if isinstance(el.tag, str)]) - 2, 'EDIT_RED_DESIGN',
                'The slide tree has extensions or unsupported top-level elements.')
        ids = {shape_meta(node).get('id') for node in old + nodes}
        require('1' not in {shape_meta(node).get('id') for node in nodes}, 'EDIT_RED_DESIGN', 'Donor shape IDs collide with the slide root.')
        for node in old:
            tree.remove(node)
        tree.extend(nodes)
        roots[part], touched[part] = root, ids
        full_pages.add(number)
        changes.append({'slide': number, 'shapeId': None, 'part': part, 'notes': False, 'contentChange': 'whole-slide',
                        'beforeBounds': [0, 0, 1, 1], 'afterBounds': [0, 0, 1, 1],
                        'properties': {'redesign': {'reason': replace['reason'], 'donorSha256': replace['donor']['sha256'],
                                                    'originalObjects': len(old), 'newObjects': len(nodes)}}})

    roots = {part: root for part, root in roots.items() if touched[part]}
    if not changes:
        return {'schema': EDIT_SCHEMA, 'status': 'no-changes', 'mode': mode, 'baseSha256': base_hash,
                'resultSha256': base_hash, 'planSha256': plan_hash, 'changes': [], 'unchangedTargets': unchanged}
    patched = deck.parts.copy()
    for part, root in roots.items():
        # All non-target objects and the enclosing XML must be structurally unchanged.
        require(mask_objects(deck, part, original[part], touched[part]) == mask_objects(deck, part, root, touched[part]),
                'EDIT_SCOPE', f'Unexpected XML change outside targets: {part}')
        patched[part] = xml_bytes(root)
    for part, (root, ids) in relation_roots.items():
        remainder = deepcopy(root)
        for rel in list(remainder):
            if rel.get('Id') in ids:
                remainder.remove(rel)
        require(serial(remainder) == serial(deck.root(part)), 'EDIT_SCOPE', 'Existing image relationships were changed.')
        patched[part] = xml_bytes(root)
    patched.update(added)
    changed_parts = {key for key in patched if key not in deck.parts or patched[key] != deck.parts[key]}
    require(changed_parts == roots.keys() | relation_roots.keys() | added.keys(), 'EDIT_SCOPE', 'Unexpected PPTX part change.')
    require(sha(base) == base_hash and sha(plan_path) == plan_hash, 'EDIT_BASE_CHANGED', 'PPTX or plan changed during revision.')

    output.mkdir(parents=True, exist_ok=False)
    snapshot, result = output / 'input.pptx', output / 'presentation.pptx'
    shutil.copyfile(base, snapshot)
    shutil.copyfile(plan_path, output / 'edit-plan.json')
    require(sha(snapshot) == base_hash and sha(output / 'edit-plan.json') == plan_hash,
            'EDIT_BASE_CHANGED', 'Source snapshot or plan changed while copying.')
    write_package(result, patched)
    edited = Deck(result)
    require(edited.parts == patched and edited.slides == deck.slides, 'EDIT_SCOPE', 'Reopened package differs from the approved patch.')
    report = {'schema': EDIT_SCHEMA, 'status': 'edited-awaiting-review', 'mode': mode,
              'baseSha256': base_hash, 'resultSha256': sha(result), 'planSha256': plan_hash,
              'slides': len(deck.slides), 'fullPageChanges': sorted(full_pages), 'changes': changes,
              'unchangedTargets': unchanged,
              'changedParts': {key: {'before': digest(deck.parts[key]) if key in deck.parts else None,
                                     'after': digest(patched[key])} for key in sorted(changed_parts)},
              'untouchedPartCount': len(deck.parts) - len(changed_parts - added.keys()),
              'pixelDiff': 'requires-actual-powerpoint-render'}
    write(output / 'delta.json', report)
    return report
