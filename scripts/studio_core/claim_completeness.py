"""Shared source-reviewed mandatory claims from C through the actual-render gate."""
from collections import Counter
from hashlib import sha256
from math import isfinite
from pathlib import Path

from PIL import Image
from pptx import Presentation
from pptx.enum.shapes import MSO_SHAPE_TYPE

from .common import require, read, sha, write
from .evidence_preservation import normalized

VERSION = 'scientific-claim-completeness-v1'
CONTRACT = 'B/mandatory-completeness.json'
DIMENSIONS = {
    'comparison', 'statistical-identity', 'value-unit', 'sample-support',
    'uncertainty', 'test-result', 'original-figure', 'inference-boundary',
}
ATTESTATIONS = ('present', 'readable', 'semanticallyComplete')


def active(job):
    policy = read(job/'run.json').get('sharedScientificCompleteness')
    if policy is None:
        return False
    require(isinstance(policy, dict) and policy.get('version') == VERSION
            and (job/CONTRACT).is_file() and policy.get('contractSha256') == sha(job/CONTRACT),
            'COMPLETENESS_LOCK', 'Require the preregistered common completeness contract and hash.')
    return True


def source_file(job, relative):
    require(isinstance(relative, str) and relative, 'COMPLETENESS_SOURCE', 'Require a local source path.')
    path = (job/relative).resolve()
    require(not Path(relative).is_absolute() and path.is_relative_to(job.resolve())
            and path.is_file() and Path(relative).parts[0] == 'input',
            'COMPLETENESS_SOURCE', 'Source must be a frozen local input snapshot.')
    return path


def defined(value):
    return isinstance(value, str) and bool(value.strip())


def contract(job):
    require(active(job), 'COMPLETENESS_LOCK', 'Common gate is not enabled.')
    data = read(job/CONTRACT)
    require(data.get('version') == VERSION and defined(data.get('sourceReviewer'))
            and all(data.get(k) == sha(job/p) for k,p in (
                ('analysisSha256','B/analysis.json'),('scienceReviewSha256','B/review.json'))),
            'COMPLETENESS_SOURCE', 'Source review and reviewed B evidence must match the preregistered contract.')
    review = read(job/'B/review.json')
    require(review.get('analysisSha256') == data['analysisSha256'] and defined(review.get('reviewer')),
            'COMPLETENESS_SOURCE', 'Existing B review is missing or stale.')
    analysis = read(job/'B/analysis.json')
    claims = {x['id']:set(x['evidenceIds']) for x in analysis['claims']}
    evidence = {x['id']:x for x in analysis['evidence']}
    verified = {x['id'] for x in review['evidence'] if x.get('status') == 'verified' and defined(x.get('rationale'))}
    supported = {x['id'] for x in review['claims'] if x.get('status') == 'supported' and defined(x.get('rationale'))}
    sources = data.get('sources', {})
    for source in sources.values():
        require(sha(source_file(job,source.get('file'))) == source.get('sha256'),
                'COMPLETENESS_SOURCE', 'Primary or supplementary source changed since preregistration.')
    requirements = data.get('requirements', [])
    require(requirements and all(defined(r.get('id')) for r in requirements)
            and len({r['id'] for r in requirements}) == len(requirements),
            'COMPLETENESS_CONTRACT', 'Require unique preregistered mandatory items.')
    for item in requirements:
        cid = item.get('claimId')
        refs = set(item.get('evidenceIds', []))
        key = item['id']
        locators = item.get('sourceLocators', [])
        require(cid in supported and refs and refs <= claims.get(cid,set()) & evidence.keys() & verified
                and locators and all(loc.get('sourceId') in sources and defined(loc.get('location')) for loc in locators)
                and item.get('sourceStatus') == 'verified' and defined(item.get('sourceRationale')),
                'COMPLETENESS_SOURCE', f'{key}: mandatory identity or actual source is unverified. Return to B.')
        require(item.get('dimensions') and set(item['dimensions']) <= DIMENSIONS
                and defined(item.get('statement')) and item.get('alternatives'),
                'COMPLETENESS_CONTRACT', f'{key}: supply applicable dimensions and reviewed representations.')
        for option in item['alternatives']:
            texts, figures = option.get('texts', []), option.get('figures', [])
            require((texts or figures) and all(defined(t) for t in texts)
                    and defined(option.get('rationale')),
                    'COMPLETENESS_CONTRACT', f'{key}: require a scoped, source-reviewed alternative.')
            for fig in figures:
                width = fig.get('minimumWidth')
                require(any(evidence[ref].get('assetId') == fig.get('assetId') for ref in refs)
                        and defined(fig.get('assetId')) and defined(fig.get('sha256'))
                        and type(width) in (int,float) and isfinite(width) and width > 0
                        and fig.get('features') and all(defined(v) for v in fig['features']),
                        'COMPLETENESS_SOURCE', f'{key}: require a reviewed source asset and necessary figure features.')
    return requirements


def visible_words(plan):
    return [plan['title'], *plan.get('body',[]), *plan.get('visual',{}).get('text',{}).values()]


def frame_inside(obj, theme):
    return (obj['x'] >= 0 and obj['y'] >= 0 and obj['w'] > 0 and obj['h'] > 0
            and obj['x'] + obj['w'] <= theme['slideWidthInches'] + .001
            and obj['y'] + obj['h'] <= theme['slideHeightInches'] + .001)


def review_stage(job, stage, *, strict=True):
    """Return concrete alternatives on one reviewed slide, or an explicit replan."""
    requirements = contract(job)
    plan = read(job/'C/plan.json')
    spec = read(job/'D/deck-spec.json') if stage == 'D' else None
    if spec is not None:
        require(spec.get('planSha256') == sha(job/'C/plan.json'),
                'COMPLETENESS_STALE', 'D result is not bound to the reviewed plan.')
    index = {slide['id']:slide for slide in spec['slides']} if spec else {}
    manifest = read(job/'A/assets.json') if (job/'A/assets.json').is_file() else {}
    plan_review = read(job/'C/review.json')
    require(plan_review.get('planSha256') == sha(job/'C/plan.json') and defined(plan_review.get('reviewer')),
            'COMPLETENESS_STALE', 'Require review for the current C plan.')
    approved = {s['id'] for s in plan_review['slides']
                if s.get('status') == 'supported' and defined(s.get('rationale'))}
    items = []
    for item in requirements:
        bindings = []
        for slide in plan['slides']:
            if item['claimId'] not in slide['claimIds'] or slide['id'] not in approved:
                continue
            display = {normalized(t) for t in visible_words(slide)}
            for option_id, option in enumerate(item['alternatives'],1):
                texts, figures = option.get('texts',[]), option.get('figures',[])
                if not all(normalized(t) in display for t in texts):
                    continue
                if not all(slide.get('assetId') == f['assetId']
                           and manifest.get(f['assetId'],{}).get('sha256') == f['sha256'] for f in figures):
                    continue
                binding = {'slideId':slide['id'],'alternative':option_id,'texts':texts,'figures':figures}
                if spec is not None:
                    objects = [o for o in index.get(slide['id'],{}).get('objects',[])
                               if o['id'] not in ('sources','page') and frame_inside(o,spec['theme'])]
                    selected = match_objects(texts, figures, objects)
                    if selected is None:
                        continue
                    binding['objects'] = selected
                bindings.append(binding)
        items.append({'id':item['id'],'statement':item['statement'],'dimensions':item['dimensions'],
                      'sourceLocators':item['sourceLocators'],'bindings':bindings})
    missing = [i['id'] for i in items if not i['bindings']]
    report = {'stage':stage,'status':'replan-required' if missing else 'bound',
              'action':'return-to-C' if missing else 'continue',
              'contractSha256':sha(job/CONTRACT),'planSha256':sha(job/'C/plan.json'),
              'narrativeReviewSha256':sha(job/'C/review.json'),'items':items,'missing':missing}
    if spec is not None:
        report['specSha256'] = sha(job/'D/deck-spec.json')
    if strict:
        write(job/stage/'claim-completeness.json',report)
        require(not missing,'COMPLETENESS_REPLAN',
                f'{stage}: return to C; required visible content unresolved: ' + ', '.join(missing))
    return report


def match_objects(texts, figures, objects):
    result = []
    for text in texts:
        hit = next((o for o in objects if o['type']=='text'
                    and (normalized(o['text']) == normalized(text)
                         or normalized(text) in [normalized(p) for p in o['text'].split('\n\n')])),None)
        if hit is None:
            return None
        result.append(hit['id'])
    for fig in figures:
        hit = next((o for o in objects if o['type']=='image'
                    and o.get('assetId') == fig['assetId'] and o.get('sha256') == fig['sha256']
                    and o['w'] >= fig['minimumWidth']),None)
        if hit is None or not Path(hit['path']).is_file() or sha(hit['path']) != fig['sha256']:
            return None
        with Image.open(hit['path']) as image:
            if abs((hit['w']/hit['h'])/(image.width/image.height)-1) > .01:
                return None
        result.append(hit['id'])
    return list(dict.fromkeys(result))


def render_packet(job, design=None):
    design = review_stage(job,'D') if design is None else design
    require(not design['missing'],'COMPLETENESS_REPLAN','Resolve D completeness before actual review.')
    qa = read(job/'F/qa-report.json')
    pptx = job/'E/presentation.pptx'
    require(qa['specSha256'] == design['specSha256'] == sha(job/'D/deck-spec.json')
            and qa['pptxSha256'] == sha(pptx) and qa['pdfSha256'] == sha(job/qa['pdf']),
            'COMPLETENESS_STALE', 'Require current actual PowerPoint PDF and native file.')
    spec = read(job/'D/deck-spec.json')
    deck = Presentation(pptx)
    page_ids = [s['id'] for s in spec['slides']]
    require(len(deck.slides) == len(page_ids) and [p['slideId'] for p in qa['slides']] == page_ids,
            'COMPLETENESS_RENDER','Native or exported slide identity changed.')
    shapes = {key:{s.name:s for s in slide.shapes} for key,slide in zip(page_ids,deck.slides,strict=True)}
    frames = {s['id']:{o['id']:o for o in s['objects']} for s in spec['slides']}
    pages = {p['slideId']:p for p in qa['slides']}
    for item in design['items']:
        for binding in item['bindings']:
            sid = binding['slideId']
            objects = [shapes[sid].get(name) for name in binding['objects']]
            native_text = [normalized(p) for shape in objects if shape is not None and shape.has_text_frame
                           for p in [shape.text,*shape.text.split('\n\n')]]
            native_images = {sha256(shape.image.blob).hexdigest() for shape in objects
                             if shape is not None and shape.shape_type == MSO_SHAPE_TYPE.PICTURE
                             and not any((shape.crop_left,shape.crop_right,shape.crop_top,shape.crop_bottom))}
            require(all(shape is not None and all(abs(getattr(shape, native)/914400 - frames[sid][name][layout]) < .001
                        for native, layout in zip(('left','top','width','height'),('x','y','w','h')))
                        for name, shape in zip(binding['objects'],objects,strict=True))
                    and all(normalized(t) in native_text for t in binding['texts'])
                    and all(fig['sha256'] in native_images for fig in binding['figures']),
                    'COMPLETENESS_NATIVE', f'{item["id"]}: required native text or uncropped figure differs.')
            page = pages[sid]
            require(sha(job/page['image']) == page['imageSha256'],
                    'COMPLETENESS_STALE', f'{sid}: actual slide image changed.')
            binding.update(image=page['image'], imageSha256=page['imageSha256'])
    return {'contractSha256':design['contractSha256'],'qaSha256':sha(job/'F/qa-report.json'),
            'designSha256':design['specSha256'],'pptxSha256':qa['pptxSha256'],'reviewer':'',
            'items':design['items']}


def review_render(job):
    packet = render_packet(job)
    target = job/'F/claim-completeness-review.json'
    require(target.is_file(),'COMPLETENESS_REVIEW','Read and review every mandatory claim on actual PNGs.')
    review = read(target)
    require(defined(review.get('reviewer')) and all(review.get(k) == packet[k]
            for k in ('contractSha256','qaSha256','designSha256','pptxSha256')),
            'COMPLETENESS_STALE','Review must match the current contract and actual renders.')
    items = review.get('items',[])
    require(Counter(i.get('id') for i in items) == Counter(i['id'] for i in packet['items']),
            'COMPLETENESS_REVIEW','Require one decision per mandatory claim.')
    reported = {i['id']:i for i in items}
    for item in packet['items']:
        result = reported[item['id']]
        matches = any(all(result.get(k) == b[k] for k in ('slideId','alternative','objects','imageSha256'))
                      for b in item['bindings'])
        require(matches and all(result.get(k) is True for k in ATTESTATIONS) and defined(result.get('reason')),
                'COMPLETENESS_REVIEW',f'{item["id"]}: presence, readability or scientific completeness unverified.')
