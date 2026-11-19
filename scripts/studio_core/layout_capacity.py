"""Opt-in evidence-safe, measured text-frame recovery for the editorial engine."""
from collections import defaultdict
from copy import deepcopy
from math import isfinite
from .common import read, require, sha, write

VERSION = 'evidence-aware-layout-v1'
GEOMETRY = ('x', 'y', 'w', 'h')
GAP = .08
PAD = .17
ALTERNATIVES = {'wide-column', 'full-figure', 'partitioned', 'return-to-C'}


def configuration(job):
    flag = read(job/'run.json').get('experimentalLayoutRecovery')
    if flag is None:
        return None
    require(flag == VERSION, 'CAPACITY_VERSION', 'Unknown capacity recovery version.')
    path = job/'C/layout-capacity.json'
    require(path.is_file(), 'CAPACITY_CONTRACT', 'A source-bound C capacity contract is required.')
    data = read(path)
    require(data.get('version') == VERSION and data.get('planSha256') == sha(job/'C/plan.json')
            and data.get('reviewSha256') == sha(job/'C/review.json'),
            'CAPACITY_CONTRACT', 'Review and bind the capacity contract to the current C plan.')
    return data


def check_contract(job, spec):
    data = configuration(job)
    if data is None:
        return
    pages = {s['id']: {o['id']: o for o in s['objects']} for s in spec['slides']}
    layout = data.get('slides', {})
    require(isinstance(layout, dict) and layout.keys() <= pages.keys(), 'CAPACITY_CONTRACT', 'Unknown slide in capacity contract.')
    for sid, policy in layout.items():
        objects = pages[sid]
        require(policy.get('splitPolicy') in ('keep-together', 'review-in-C')
                and policy.get('permittedRepresentation') == 'exact-objects'
                and policy.get('relationship')
                and set(policy.get('replanOptions', [])) <= ALTERNATIVES,
                'CAPACITY_CONTRACT', f'{sid}: co-visibility, representation and review boundary are required.')
        for group in policy.get('sameScreenGroups', []):
            require(len(group) > 1 and set(group) <= objects.keys(),
                    'CAPACITY_CONTRACT', f'{sid}: invalid same-screen evidence group.')
        require(all(key in objects and objects[key]['type'] == 'text'
                    for key in policy.get('singleLine', [])),
                'CAPACITY_CONTRACT', f'{sid}: single-line declarations require text carriers.')
        for key, option in policy.get('approvedFrames', {}).items():
            frame = option.get('frame', {})
            require(key in objects and objects[key]['type'] == 'text'
                    and option.get('kind') in ALTERNATIVES - {'return-to-C'}
                    and set(frame) == set(GEOMETRY)
                    and all(type(v) in (int,float) and isfinite(v) and v >= 0 for v in frame.values())
                    and frame['w'] > 0 and frame['h'] > 0,
                    'CAPACITY_CONTRACT', f'{sid}/{key}: an approved alternative needs one valid text frame.')
        for key, item in policy.get('figures', {}).items():
            obj = objects.get(key, {})
            width = item.get('minimumWidth')
            require(obj.get('type') == 'image' and item.get('sha256') == obj.get('sha256')
                    and item.get('wholeAsset') is True and item.get('retainedFeatures')
                    and type(width) in (int,float) and isfinite(width) and 0 < width <= obj['w'] + .001
                    and all(k in objects and objects[k]['type'] == 'text' for k in item.get('captionIds', [])),
                    'CAPACITY_EVIDENCE', f'{sid}/{key}: whole source figure, caption or reading width does not fit. Return to C.')
    spec['layoutCapacity'] = {
        'version': VERSION, 'contractSha256': sha(job/'C/layout-capacity.json'),
        'singleLine': {sid: pol.get('singleLine', []) for sid, pol in layout.items() if pol.get('singleLine')},
    }


def edges(obj):
    return (obj['x'], obj['y'], obj['x'] + obj['w'], obj['y'] + obj['h'])


def intersects(a, b, gap=0):
    return all(a[i] < b[i+2] + gap and b[i] < a[i+2] + gap for i in (0, 1))


def contains(a, b):
    return all(a[i] <= b[i] + 1e-6 and a[i+2] >= b[i+2] - 1e-6 for i in (0, 1))


def fits(candidate, obj, others, theme):
    old = edges(obj)
    box = edges(candidate)
    if not contains((.60, .28, theme['slideWidthInches']-.60, theme['slideHeightInches']-.22), box):
        return False
    for other in others:
        if other is obj or (other['type'] == 'text' and not other.get('text')):
            continue
        occupied = edges(other)
        if other['type'] == 'rect' and contains(occupied, old) and contains(occupied, box):
            continue
        # Existing intentional adjacency can remain, but increasing encroachment is prohibited.
        if intersects(box, occupied, GAP) and not (
            intersects(old, occupied, GAP) and contains(old, box)
        ):
            return False
    return True


def candidate_frames(obj, issue, ratio, strict, allow_move, option):
    before = dict(zip(GEOMETRY, (obj[x] for x in GEOMETRY)))
    x, y, w, h = (before[v] for v in GEOMETRY)
    metrics = issue.get('capacityMetrics', {})
    if strict and metrics.get('naturalWidth') is None:
        return
    vertical = max(metrics.get('inkHeight',0), issue.get('scrollHeight',0))
    horizontal = max(metrics.get('naturalWidth',0) if strict else 0,
                     issue.get('scrollWidth',0) if strict or issue.get('scrollWidth',0) > issue.get('width',0)+2 else 0)
    height = h if strict else max(h, vertical/ratio + PAD)
    width = max(w, horizontal/ratio + (.11 if strict else .07)) if horizontal else w
    # With strict labels, keep room for a whole unwrapped line and its glyphs.
    if strict:
        height = max(h, obj['fontSize']/72 * 1.25 + .08)
    dw, dh = width-w, height-h
    if dw <= .001 and dh <= .001:
        return
    if dw <= .85 and dh <= .65:
        yield 'frame-growth', dict(x=x, y=y, w=width, h=height)
        if allow_move:
            for take_x, take_y in ((0,.125),(0,.25),(0,.5),(0,1),(.25,0),(.5,0),(.75,0),(1,0),(.5,.5),(1,1)):
                if max(dw*take_x, dh*take_y) <= .35:
                    yield 'local-reflow', dict(x=x-dw*take_x, y=y-dh*take_y, w=width, h=height)
    if option:
        box = option['frame']
        if box['w'] >= width and box['h'] >= height:
            yield option['kind'], box


def recover(spec, issues, data, *, stage, scale, attempt):
    """Return only geometric changes or explicit reasons to go back to C."""
    slides = {s['id']:s for s in spec['slides']}
    changes, unresolved = [], []
    prepared = deepcopy(spec)
    targets = defaultdict(list)
    for issue in issues:
        targets[issue.get('slideId')].append(issue)
    for sid, faults in targets.items():
        policy = data.get('slides', {}).get(sid, {})
        slide = slides.get(sid, {})
        for issue in faults:
            oid = issue.get('objectId')
            obj = next((o for o in slide.get('objects', []) if o['id']==oid and o['type']=='text'), None)
            strict = oid in policy.get('singleLine', [])
            if policy and obj and issue.get('code') in ('text-overflow','capacity-line-wrap','TEXT_RENDER_OVERFLOW'):
                options = candidate_frames(obj, issue, scale, strict, policy.get('allowLocalMove',True),
                                           policy.get('approvedFrames', {}).get(oid))
                frame = next(((kind,box) for kind,box in options if fits(box,obj,slide['objects'],spec['theme'])), None)
                if frame:
                    kind, proposed = frame
                    after = {k:round(v,6) for k,v in proposed.items()}
                    before = {k:obj[k] for k in GEOMETRY}
                    obj.update(after)
                    changes.append({'slide':sid,'id':oid,'kind':kind,'before':before,'after':after,
                                    'reason':issue['code'],'fontSize':obj['fontSize'],
                                    'sameScreenGroups':policy.get('sameScreenGroups', []),'figureGeometry':'unchanged'})
                    continue
            unresolved.append({'slideId':sid,'objectId':oid,'code':issue.get('code'),
                               'relationship':policy.get('relationship','Current reviewed visible evidence'),
                               'sameScreenGroups':policy.get('sameScreenGroups', []),
                               'splitPolicy':policy.get('splitPolicy','review-in-C'),
                               'allowedReplanOptions':policy.get('replanOptions',['return-to-C'])})
    # No text, Notes, source, font, images or slide structure may change.
    for old,new in zip(prepared['slides'],spec['slides']):
        for lhs,rhs in zip(old['objects'],new['objects']):
            if lhs['type'] == 'text':
                lhs.update({key:rhs[key] for key in GEOMETRY})
        require(old==new, 'CAPACITY_EVIDENCE', 'Recovery cannot mutate scientific content or figure geometry.')
    return {'version':VERSION,'stage':stage,'attempt':attempt,'changes':changes,'unresolved':unresolved,
            'requiresCReview':bool(unresolved),'addedPages':0}


def record(job, packet):
    write(job/f'D/capacity-{packet["stage"].lower()}-{packet["attempt"]}.json',packet)


def office_faults(screen):
    results = []
    details = {(d['slideId'],d['objectId']):d for d in
               screen.get('generalizedScreens',{}).get('textBoundInvestigations', [])}
    for fault in screen['findings']:
        if fault['severity'] != 'error':
            continue
        d = details.get((fault['slideId'],fault.get('objectId')),{})
        pdf = d.get('actualPdfGlyphBox')
        # Actual PDF box endpoints are in points.
        item = dict(fault)
        if pdf:
            item['scrollHeight'] = pdf[3]-pdf[1]
        elif d.get('comBounds'):
            item['scrollHeight'] = d['comBounds'][3]
        results.append(item)
    return results


def check_office_lines(job, spec, screen, export):
    strict = spec['layoutCapacity']['singleLine']
    result = []
    for index, (slide, measurement) in enumerate(zip(spec['slides'],export['textMetrics']),1):
        for label in strict.get(slide['id'], []):
            obj = next((o for o in measurement['text'] if o['id']==label), {})
            item={'slideId':slide['id'], 'objectId':label, 'slide':index, 'lineCount':obj.get('lineCount')}
            result.append(item)
            if obj.get('lineCount') != 1:
                screen['findings'].append({**item,'code':'CAPACITY_OFFICE_LINE','severity':'error',
                    'message':'Required label is not verified as a single Office line. Review in C.'})
                screen['status']='blocked'
    screen['requiredSingleLine']=result
    write(job/'F/editorial-quality.json',screen)
