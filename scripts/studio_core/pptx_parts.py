"""Read PresentationML in presentation order without rewriting its package."""

from hashlib import sha256
from io import BytesIO
from pathlib import Path
import posixpath
from zipfile import BadZipFile, ZIP_DEFLATED, ZipFile

from lxml import etree as ET
from PIL import Image

from .common import Blocked, require


NS = {
    'p': 'http://schemas.openxmlformats.org/presentationml/2006/main',
    'a': 'http://schemas.openxmlformats.org/drawingml/2006/main',
    'r': 'http://schemas.openxmlformats.org/officeDocument/2006/relationships',
    'pr': 'http://schemas.openxmlformats.org/package/2006/relationships',
    'c': 'http://schemas.openxmlformats.org/drawingml/2006/chart',
    'm': 'http://schemas.openxmlformats.org/officeDocument/2006/math',
    'w': 'http://schemas.openxmlformats.org/wordprocessingml/2006/main',
}
EMU_PER_PT = 12700
SLIDE_TREE = 'p:cSld/p:spTree'
MAX_PART = 100 * 1024**2
MAX_PACKAGE = 450 * 1024**2
SHAPES = frozenset(('sp', 'pic', 'cxnSp', 'graphicFrame', 'grpSp', 'contentPart'))


def q(prefix, name):
    return '{' + NS[prefix] + '}' + name


def find(node, path):
    return node.find(path, NS) if node is not None else None


def findall(node, path):
    return node.findall(path, NS) if node is not None else []


def name(node):
    return ET.QName(node).localname


def local_file(path):
    path = Path(path).expanduser()
    require(not str(path).startswith('\\\\'), 'LOCAL_INPUT', 'Use a local file, not a network share.')
    path = path.resolve()
    require(not str(path).startswith('\\\\') and path.is_file(), 'LOCAL_INPUT',
            f'Provide an existing local file: {path}')
    return path


def digest(data):
    return sha256(data).hexdigest()


def parse_xml(data):
    try:
        root = ET.fromstring(data, parser=ET.XMLParser(resolve_entities=False, no_network=True))
    except ET.XMLSyntaxError as exc:
        raise Blocked('PPTX_XML', f'Invalid Office XML: {exc}') from exc
    require(not root.getroottree().docinfo.doctype, 'PPTX_XML', 'XML DTDs are unsupported.')
    return root


def xml_bytes(root):
    return ET.tostring(root.getroottree(), encoding='UTF-8', xml_declaration=True, standalone=True)


def read_package(path):
    try:
        with ZipFile(path) as archive:
            entries = [x for x in archive.infolist() if not x.is_dir()]
            require(len(entries) <= 12000 and sum(x.file_size for x in entries) <= MAX_PACKAGE,
                    'OFFICE_PACKAGE_LIMIT', 'Office package exceeds the local review limits.')
            parts = {}
            keys = set()
            for entry in entries:
                key = entry.filename
                require(key and not key.startswith('/') and '\\' not in key and ':' not in key
                        and all(part not in ('', '.', '..') for part in key.split('/'))
                        and key.casefold() not in keys, 'OFFICE_PACKAGE_PATH', f'Invalid or duplicate part: {key}')
                require(entry.file_size <= MAX_PART and not entry.flag_bits & 1,
                        'OFFICE_PACKAGE_LIMIT', f'Part too large or encrypted: {key}')
                keys.add(key.casefold())
                parts[key] = archive.read(entry)
            return parts
    except (BadZipFile, RuntimeError, NotImplementedError) as exc:
        raise Blocked('OFFICE_PACKAGE', f'Cannot read Office package: {exc}') from exc


def write_package(path, parts):
    with ZipFile(path, 'x', compression=ZIP_DEFLATED, compresslevel=6) as archive:
        for key, data in parts.items():
            archive.writestr(key, data)


def rels_path(part):
    folder, base = posixpath.split(part)
    return posixpath.join(folder, '_rels', base + '.rels')


def target_part(part, relation):
    target = relation.get('Target', '')
    require(relation.get('TargetMode', 'Internal') == 'Internal' and target and '\\' not in target
            and ':' not in target and '%' not in target, 'PPTX_RELATION', 'Unsupported or external target.')
    normalized = posixpath.normpath(target[1:] if target.startswith('/') else
                                    posixpath.join(posixpath.dirname(part), target))
    require(normalized not in ('.', '..') and not normalized.startswith(('../', '/')),
            'PPTX_RELATION', 'Relationship leaves the Office package.')
    return normalized


def rect_of_transform(transform):
    off, ext = find(transform, 'a:off'), find(transform, 'a:ext')
    if off is None or ext is None:
        return None
    return [int(off.get('x')), int(off.get('y')), int(ext.get('cx')), int(ext.get('cy'))]


def transform_of(shape):
    if name(shape) == 'graphicFrame':
        return find(shape, 'p:xfrm')
    if name(shape) == 'grpSp':
        return find(shape, 'p:grpSpPr/a:xfrm')
    return find(shape, 'p:spPr/a:xfrm')


def shape_meta(shape):
    for child in shape:
        item = find(child, 'p:cNvPr')
        if item is not None:
            return item
    raise Blocked('PPTX_SHAPE', 'Shape has no supported stable non-visual ID.')


def placeholder(shape):
    for child in shape:
        item = find(child, 'p:nvPr/p:ph')
        if item is not None:
            return item
    return None


def paragraph_text(paragraph, math_scripts=False):
    value = []
    for child in paragraph:
        if child.tag == q('a', 'br'):
            value.append('\n')
            continue
        text = find(child, 'a:t')
        if text is None:
            # Preserve the distinction between native OMML and linear text.
            continue
        token = text.text or ''
        prop = find(child, 'a:rPr')
        baseline = int(prop.get('baseline', '0')) if prop is not None else 0
        if math_scripts and baseline and token:
            token = ('^{' if baseline > 0 else '_{') + token + '}'
        value.append(token)
    return ''.join(value)


def text_of(shape, math_scripts=False):
    return '\n'.join(paragraph_text(p, math_scripts) for p in findall(shape, 'p:txBody/a:p'))


def shape_kind(shape):
    node = name(shape)
    if node == 'sp':
        return 'text' if find(shape, 'p:txBody') is not None else 'shape'
    if node == 'graphicFrame':
        if find(shape, './/c:chart') is not None:
            return 'chart'
        if find(shape, './/a:tbl') is not None:
            return 'table'
    return {'pic': 'picture', 'cxnSp': 'connector', 'grpSp': 'group'}.get(node, 'graphic')


def image_meta(data):
    try:
        with Image.open(BytesIO(data)) as image:
            return {'width': image.width, 'height': image.height, 'format': image.format}
    except (OSError, ValueError, Image.DecompressionBombError):
        return None


class Deck:
    def __init__(self, path, parts=None):
        self.path = local_file(path)
        require(self.path.suffix.lower() == '.pptx', 'PPTX_INPUT', 'Only local .pptx input is supported.')
        self.parts = read_package(self.path) if parts is None else parts
        presentation = self.related('', 'officeDocument')
        root = self.root(presentation)
        require(root.tag == q('p', 'presentation'), 'PPTX_NAMESPACE', 'Expected Transitional PresentationML.')
        size = find(root, 'p:sldSz')
        require(size is not None, 'PPTX_SIZE', 'Presentation has no slide size.')
        self.width, self.height = int(size.get('cx')), int(size.get('cy'))
        require(min(self.width, self.height) > 0, 'PPTX_SIZE', 'Presentation has an invalid slide size.')
        self.slides = [self.related(presentation, 'slide', el.get(q('r', 'id')))
                       for el in findall(root, 'p:sldIdLst/p:sldId')]
        require(self.slides and len(set(self.slides)) == len(self.slides), 'PPTX_ORDER',
                'Expected a nonempty presentation with one relationship per slide.')

    def root(self, part):
        require(part in self.parts, 'PPTX_PART', f'Missing Office part: {part}')
        return parse_xml(self.parts[part])

    def relations(self, part):
        path = rels_path(part)
        return list(self.root(path)) if path in self.parts else []

    def related(self, part, kind, rel_id=None, optional=False):
        matches = [r for r in self.relations(part)
                   if r.get('Type', '').rsplit('/', 1)[-1] == kind
                   and (rel_id is None or r.get('Id') == rel_id)]
        if not matches and optional:
            return None
        require(len(matches) == 1, 'PPTX_RELATION', f'{part}: expected one {kind} relationship.')
        result = target_part(part, matches[0])
        require(result in self.parts, 'PPTX_PART', f'Missing target part: {result}')
        return result

    def slide_part(self, number):
        require(type(number) is int and 1 <= number <= len(self.slides), 'PPTX_SLIDE',
                f'Presentation does not have a slide numbered {number}.')
        return self.slides[number - 1]

    def shapes(self, part, root=None):
        tree = find(root if root is not None else self.root(part), SLIDE_TREE)
        require(tree is not None, 'PPTX_SHAPE', f'No slide tree: {part}')
        return [s for s in tree if isinstance(s.tag, str) and s.tag in {q('p', x) for x in SHAPES}]

    def bounds(self, part, shape):
        rect = rect_of_transform(transform_of(shape))
        ph = placeholder(shape)
        if rect is not None or ph is None:
            return rect
        # Placeholders often inherit their frame. Match layout by idx, then master by type.
        layout = self.related(part, 'slideLayout', optional=True)
        for base, attribute in ((layout, 'idx'),
                                (self.related(layout, 'slideMaster', optional=True) if layout else None, 'type')):
            if not base:
                continue
            default = '0' if attribute == 'idx' else 'obj'
            matches = [s for s in self.shapes(base) if placeholder(s) is not None
                       and placeholder(s).get(attribute, default) == ph.get(attribute, default)]
            if len(matches) == 1:
                rect = rect_of_transform(transform_of(matches[0]))
                if rect is not None:
                    return rect
                ph = placeholder(matches[0])
        return None

    def normalized(self, rect):
        return [value / extent for value, extent in zip(rect, (self.width, self.height) * 2)] if rect else None

    def notes(self, part):
        notes_part = self.related(part, 'notesSlide', optional=True)
        if not notes_part:
            return None, None, None
        root = self.root(notes_part)
        bodies = [s for s in self.shapes(notes_part, root) if placeholder(s) is not None
                  and placeholder(s).get('type') == 'body']
        require(len(bodies) <= 1, 'PPTX_NOTES', 'More than one Notes body placeholder.')
        return notes_part, root, bodies[0] if bodies else None

    def media(self, part, shape):
        blip = find(shape, 'p:blipFill/a:blip')
        embed = blip.get(q('r', 'embed')) if blip is not None else None
        return self.related(part, 'image', embed) if embed else None

    def check_safe(self):
        """Reject packages that would invalidate signatures or activate external/embedded code."""
        def check_relations(data, path):
            for rel in parse_xml(data):
                if rel.get('TargetMode') == 'External':
                    require(rel.get('Type', '').endswith('/hyperlink'), 'PPTX_EXTERNAL_RESOURCE',
                            f'External resource requires a safe offline copy: {path}')

        for path, data in self.parts.items():
            lower = path.lower()
            require(not (lower.startswith('_xmlsignatures/') or 'vbaproject' in lower
                         or '/activex/' in lower or '/embeddings/' in lower and not lower.endswith('.xlsx')),
                    'PPTX_ACTIVE_CONTENT', f'Requires an unsigned, passive copy: {path}')
            if lower.endswith('.rels'):
                check_relations(data, path)
            if '/embeddings/' in lower and lower.endswith('.xlsx'):
                for member, payload in read_package(BytesIO(data)).items():
                    key = member.lower()
                    require(not any(marker in key for marker in ('vbaproject', '/activex/', '/externallinks/')),
                            'PPTX_ACTIVE_CONTENT', f'An embedded chart workbook has active or linked content: {path}')
                    if key.endswith('.rels'):
                        check_relations(payload, path + '/' + member)

    def chart_pair(self, part, shape, series, point):
        chart = find(shape, './/c:chart')
        require(chart is not None, 'CHART_LOCATOR', 'Target is not a chart.')
        root = self.root(self.related(part, 'chart', chart.get(q('r', 'id'))))
        series_list = findall(root, './/c:ser')
        require(type(series) is int and 1 <= series <= len(series_list) and type(point) is int and point > 0,
                'CHART_LOCATOR', 'Use 1-based series and point indices in a cached categorical chart.')
        data = series_list[series - 1]
        cache = {}
        for field, tag in (('category', 'cat'), ('value', 'val')):
            points = [p for p in findall(find(data, 'c:' + tag), './/c:pt') if p.get('idx') == str(point - 1)]
            value = find(points[0], 'c:v') if len(points) == 1 else None
            require(value is not None and value.text, 'CHART_LOCATOR', f'No unambiguous cached {field}.')
            cache[field] = value.text
        axes = [''.join(t.text or '' for t in findall(axis, 'c:title//a:t')) for axis in findall(root, './/c:valAx')]
        cache['axisLabel'] = axes[0] if len(axes) == 1 else ''
        cache['seriesLabel'] = ''.join(t.text or '' for t in findall(data, 'c:tx//c:v'))
        return cache
