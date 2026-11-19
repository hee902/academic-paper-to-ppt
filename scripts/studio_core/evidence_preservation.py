"""Opt-in C–F preservation of explicitly reviewed scientific evidence carriers."""
from hashlib import sha256
from math import isfinite
from pathlib import Path

from PIL import Image
from pptx import Presentation
from pptx.enum.shapes import MSO_SHAPE_TYPE

from .common import Blocked, read, require, sha, write

VERSION = 'scientific-evidence-preservation-v1'
PRIORITIES = {'required-visible', 'summary-allowed', 'notes-supplement'}
SOURCE_FIELDS = ('analysisSha256', 'scienceReviewSha256', 'planSha256', 'narrativeReviewSha256')
SOURCE_FILES = ('B/analysis.json', 'B/review.json', 'C/plan.json', 'C/review.json')
RENDER_FIELDS = {'qaSha256', 'pptxSha256', 'specSha256'}


def active(job):
    flag = read(job / 'run.json').get('experimentalEvidencePreservation')
    require(flag is None or flag == VERSION, 'PRESERVATION_VERSION', 'Unknown experimental preservation version.')
    return flag == VERSION


def normalized(value):
    return ' '.join(value.split())


def contract(job):
    path = job / 'C/evidence-preservation.json'
    require(path.is_file(), 'PRESERVATION_CONTRACT', 'An enabled run needs a reviewed C evidence-preservation contract.')
    value = read(path)
    require(value.get('version') == VERSION and normalized(value.get('reviewer', '')),
            'PRESERVATION_CONTRACT', 'Use the current preservation version and identify the scientific reviewer.')
    require(all(value.get(key) == sha(job / file) for key, file in zip(SOURCE_FIELDS, SOURCE_FILES)),
            'PRESERVATION_STALE', 'B/C evidence or review changed; re-review the preservation contract.')
    analysis = read(job / 'B/analysis.json')
    plan = read(job / 'C/plan.json')
    slides = {slide['id']: slide for slide in plan['slides']}
    claims = {claim['id']: claim for claim in analysis['claims']}
    evidence = {item['id']: item for item in analysis['evidence']}
    manifest = job / 'A/assets.json'
    assets = read(manifest) if manifest.is_file() else {}
    items = value.get('items', [])
    identifiers = [item.get('id') for item in items]
    require(all(isinstance(key, str) and key.strip() for key in identifiers)
            and len(set(identifiers)) == len(identifiers)
            and any(item.get('priority') == 'required-visible' for item in items),
            'PRESERVATION_CONTRACT', 'Use unique item IDs and declare at least one required-visible item.')
    required = []
    for item in items:
        cid = item.get('claimId')
        key = item['id']
        refs = item.get('evidenceIds', [])
        priority = item.get('priority')
        require(priority in PRIORITIES and refs and len(refs) == len(set(refs)) and cid in claims
                and set(refs) <= set(claims[cid]['evidenceIds']) & evidence.keys()
                and normalized(item.get('rationale', '')),
                'PRESERVATION_SOURCE', f'{key}: require reviewed claim evidence and a scientific rationale.')
        if priority != 'required-visible':
            continue
        slide = slides.get(item.get('slideId'))
        require(slide is not None and cid in slide['claimIds']
                and normalized(item.get('fallback', '')),
                'PRESERVATION_PLAN', f'{key}: assign an eligible slide and a safe replanning action.')
        carrier = item.get('carrier', {})
        kind = carrier.get('kind')
        required.append(item)
        require(kind in ('text', 'whole-source-asset'), 'PRESERVATION_PLAN', f'{key}: unsupported carrier.')
        if kind == 'text':
            wording = normalized(carrier.get('exactText', ''))
            candidates = [slide['title'], *slide['body'], *slide.get('visual', {}).get('text', {}).values()]
            require(wording and any(wording == normalized(text) for text in candidates),
                    'PRESERVATION_PLAN', f'{key}: required wording is absent from visible C content. {item["fallback"]}')
        else:
            asset_id = carrier.get('assetId')
            asset = assets.get(asset_id, {})
            width = carrier.get('minimumWidth')
            features = carrier.get('requiredFeatures', [])
            require(asset and slide.get('assetId') == asset_id
                    and any(evidence[ref].get('assetId') == asset_id for ref in refs)
                    and carrier.get('assetSha256') == asset.get('sha256')
                    and type(width) in (int, float) and isfinite(width) and 0 < width <= 13.34
                    and isinstance(features, list) and features
                    and all(isinstance(feature, str) and feature.strip() for feature in features),
                    'PRESERVATION_PLAN', f'{key}: bind the complete reviewed asset, its features and reading width. {item["fallback"]}')
    return required


def design_carriers(job):
    items = contract(job)
    spec = read(job / 'D/deck-spec.json')
    slides = {slide['id']: slide['objects'] for slide in spec['slides']}
    theme = spec['theme']
    bindings = []
    for item in items:
        key = item['id']
        slide_id = item['slideId']
        carrier = item['carrier']
        objects = slides.get(slide_id, [])
        if carrier['kind'] == 'text':
            matches = [obj for obj in objects if obj['type'] == 'text' and obj['id'] not in ('sources', 'page')
                       and normalized(obj['text']) == normalized(carrier['exactText'])]
        else:
            matches = [obj for obj in objects if obj['type'] == 'image'
                       and obj.get('assetId') == carrier['assetId'] and obj.get('sha256') == carrier['assetSha256']]
        try:
            require(matches, 'PRESERVATION_MISSING', f'{key}: required carrier was omitted by layout.')
            effective = []
            for obj in matches:
                if not (obj['x'] >= 0 and obj['y'] >= 0 and obj['w'] > 0 and obj['h'] > 0
                        and obj['x'] + obj['w'] <= theme['slideWidthInches'] + .001
                        and obj['y'] + obj['h'] <= theme['slideHeightInches'] + .001):
                    continue
                if carrier['kind'] == 'whole-source-asset':
                    source_path = Path(obj['path'])
                    require(source_path.is_file() and sha(source_path) == carrier['assetSha256'],
                            'PRESERVATION_ASSET', f'{key}: displayed asset bytes changed or are missing.')
                    with Image.open(source_path) as image:
                        aspect = image.width / image.height
                    if (obj['w'] < carrier['minimumWidth']
                            or abs((obj['w'] / obj['h']) / aspect - 1) > .01):
                        continue
                effective.append(obj)
            require(effective, 'PRESERVATION_CAPACITY', f'{key}: required evidence lacks a safe readable box.')
        except Blocked as exc:
            write(job / 'D/evidence-preservation.json', {
                'status': 'replan-required', 'item': key, 'code': exc.code, 'reason': exc.message,
                'fallback': item['fallback'], 'specSha256': sha(job / 'D/deck-spec.json'),
            })
            raise Blocked(exc.code, f'{exc.message} {item["fallback"]}') from exc
        bindings.append({'id': key, 'slideId': slide_id, 'objectId': effective[0]['id'],
                         'carrier': carrier, 'geometry': [effective[0][axis] for axis in ('x', 'y', 'w', 'h')]})
    write(job / 'D/evidence-preservation.json', {
        'status': 'carriers-bound', 'contractSha256': sha(job / 'C/evidence-preservation.json'),
        'specSha256': sha(job / 'D/deck-spec.json'), 'bindings': bindings,
    })
    return bindings


def native_carriers(job):
    bindings = design_carriers(job)
    deck = Presentation(job / 'E/presentation.pptx')
    spec = read(job / 'D/deck-spec.json')
    shapes = {row['id']: {shape.name: shape for shape in slide.shapes}
              for row, slide in zip(spec['slides'], deck.slides)}
    for binding in bindings:
        carrier = binding['carrier']
        shape = shapes.get(binding['slideId'], {}).get(binding['objectId'])
        require(shape is not None, 'PRESERVATION_NATIVE', f'{binding["id"]}: required native object absent.')
        if carrier['kind'] == 'text':
            preserved = shape.has_text_frame and normalized(shape.text) == normalized(carrier['exactText'])
        else:
            preserved = (shape.shape_type == MSO_SHAPE_TYPE.PICTURE
                         and sha256(shape.image.blob).hexdigest() == carrier['assetSha256']
                         and not any((shape.crop_left, shape.crop_top, shape.crop_right, shape.crop_bottom)))
        geometry = [shape.left, shape.top, shape.width, shape.height]
        require(preserved and all(abs(a / 914400 - b) < .001 for a, b in zip(geometry, binding['geometry'])),
                'PRESERVATION_NATIVE', f'{binding["id"]}: content, geometry or crop changed in PPTX.')
    write(job / 'E/evidence-preservation.json', {
        'status': 'native-carriers-bound', 'designSha256': sha(job / 'D/evidence-preservation.json'),
        'pptxSha256': sha(job / 'E/presentation.pptx'), 'bindings': bindings,
    })
    return bindings


def render_packet(job):
    report = read(job / 'F/qa-report.json')
    locked = {'qaSha256': sha(job / 'F/qa-report.json'), 'specSha256': sha(job / 'D/deck-spec.json'),
              'pptxSha256': sha(job / 'E/presentation.pptx'), 'contractSha256': sha(job / 'C/evidence-preservation.json')}
    require(all(locked[k] == report[k] for k in RENDER_FIELDS - {'qaSha256'})
            and report['pdfSha256'] == sha(job / report['pdf']), 'PRESERVATION_RENDER', 'Office PDF or its inputs changed.')
    pages = {page['slideId']: page for page in report['slides']}
    bindings = native_carriers(job)
    for binding in bindings:
        page = pages[binding['slideId']]
        png = job / page['image']
        require(png.is_file() and page['imageSha256'] == sha(png), 'PRESERVATION_RENDER', 'Office PNG changed or is missing.')
        binding.update(image=page['image'], imageSha256=page['imageSha256'], status='pending', reason='')
    return {**locked, 'reviewer': '', 'items': bindings}


def review_render(job):
    packet = render_packet(job)
    path = job / 'F/evidence-preservation-review.json'
    require(path.is_file(), 'PRESERVATION_REVIEW', 'Inspect actual PowerPoint images for every required carrier.')
    review = read(path)
    require(normalized(review.get('reviewer', '')) and all(review.get(k) == packet[k]
            for k in RENDER_FIELDS | {'contractSha256'}), 'PRESERVATION_REVIEW', 'Missing reviewer or stale preservation review.')
    actual = review.get('items', [])
    by_id = {item['id']: item for item in actual}
    require(len(actual) == len(by_id) == len(packet['items']), 'PRESERVATION_REVIEW', 'Review every required item individually.')
    for item in packet['items']:
        reviewed = by_id.get(item['id'], {})
        require(reviewed.get('status') == 'pass' and normalized(reviewed.get('reason', ''))
                and all(reviewed.get(key) == item[key] for key in ('slideId', 'objectId', 'imageSha256')),
                'PRESERVATION_REVIEW', f'{item["id"]}: review pending, failed, or not bound to the actual image.')
