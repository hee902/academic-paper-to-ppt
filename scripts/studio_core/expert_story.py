"""Check audience-first structure, scientific identities and script capacity."""
from collections import Counter
from decimal import Decimal
import math
import os
import re

from .common import ROOT, EXPERT_CONTRACT, read, require, sha
from .contracts import normalized, numbers
from .expert_science import nonempty, require_ids
from .research import resolve_layout

ROLES = {'cover', 'background', 'question', 'method', 'formula', 'calculation', 'result',
         'comparison', 'contribution', 'implication', 'limitation', 'conclusion', 'references'}
RESULT_ROLES = {'result', 'comparison', 'contribution', 'conclusion'}
PHRASES = {
    'zh-CN': ('值得注意的是', '具有重要意义', '提供了新的视角', '从某种意义上来说'),
    'en-US': ('it is important to note', 'plays a vital role', 'offers a new perspective', 'in conclusion it is clear'),
}


def policy():
    return read(ROOT/'config/expert-quality-policy.json')


def estimate_speech_seconds(notes, han_per_minute, words_per_minute):
    han = len(re.findall(r'[\u3400-\u9fff]', notes))
    words = len(re.findall(r"[A-Za-z0-9]+(?:[.’'-][A-Za-z0-9]+)*", notes))
    return math.ceil(60 * (han / han_per_minute + words / words_per_minute))


def configure_talk(settings, explicit_slides):
    options = policy()
    talk = options['talk']
    minutes = settings['durationMinutes']
    require(settings.get('theme', 'editorial') in options['themes'], 'THEME', 'Choose a registered visual profile.')
    if 'presentationFont' in settings:
        require(settings['presentationFont'] in options['fonts'], 'FONT', 'Choose a listed presentation font.')
    if settings['purpose'] == 'production':
        low, high = talk['minutes']
        require(low <= minutes <= high, 'DURATION_RANGE', f'Expert talks support {low}–{high} minutes.')
        min_slides, max_slides = talk['slides']
        if not explicit_slides:
            target = math.floor(minutes*talk['slidesPerMinute']+.5)
            settings['slideCount'] = min(max_slides, max(min_slides, target))
        require(min_slides <= settings['slideCount'] <= max_slides, 'SLIDE_RANGE',
                f'Expert production supports {min_slides}–{max_slides} slides.')
        settings['productionMinuteRange'] = [low, high]
        settings['productionSlideRange'] = [min_slides, max_slides]
    else:
        prototype_limit = 4 if (settings['purpose'] == 'visual-prototype'
                                and os.environ.get('ACADEMIC_PPT_FOUR_PAGE_DESIGN_PROBE') == '1') else 3
        require(1 <= settings['slideCount'] <= prototype_limit and 1 <= minutes <= 20, 'TEST_SCOPE',
                f'Prototypes and integration tests support 1–{prototype_limit} slides and 1–20 minutes.')


def validate_chart(slide, claims):
    chart = slide.get('chart')
    if not chart:
        return
    refs = chart.get('quantityRefs', [])
    labels, values = chart['labels'], chart['values']
    require(isinstance(refs, list) and len(refs) == len(labels) and len(set(labels)) == len(labels) and
            all(isinstance(item, dict) for item in refs),
            'CHART_IDENTITY', f'{slide["id"]}: bind each distinct category to its source quantity.')
    contexts = set()
    evidence_ids = set()
    for label, value, ref in zip(labels, values, refs):
        cid, index = ref.get('claimId'), ref.get('index')
        require(cid in slide['claimIds'] and type(index) is int and 0 <= index < len(claims[cid].get('quantities', [])),
                'CHART_IDENTITY', f'{slide["id"]}: category needs a cited, specific quantity.')
        quantity = claims[cid]['quantities'][index]
        identity = quantity.get('identity', {})
        require(identity.get('label') == label and identity.get('estimand') == 'observed-value' and
                quantity['unit'] == chart['unit'] and Decimal(str(quantity['value'])) == Decimal(str(value)),
                'CHART_IDENTITY', f'{slide["id"]}: {label} does not match its source category, value, unit or estimand.')
        contexts.add((identity['metric'], identity['context']))
        evidence_ids.add(quantity['evidenceId'])
    require(len(contexts) == 1, 'CHART_COMPARABILITY', f'{slide["id"]}: shared bars require the same outcome and conditions.')
    require(set(slide['story']['visibleEvidenceIds']) <= evidence_ids, 'VISIBLE_EVIDENCE',
            f'{slide["id"]}: visible chart evidence must be used by the plotted categories.')
    limits = chart.get('axisMax')
    require(limits is None or (type(limits) in (int,float) and math.isfinite(limits) and
            limits >= max(0, *values) and limits > min(0, *values)),
            'CHART_AXIS', f'{slide["id"]}: the bar axis must include zero and every value.')
    step = chart.get('axisStep')
    require(step is None or (type(step) in (int,float) and math.isfinite(step) and step > 0),
            'CHART_AXIS', f'{slide["id"]}: the bar axis step must be positive.')


def validate_interval(slide, claims):
    block = slide.get('visual', {}).get('statisticalInterval')
    if not block:
        return
    claim = claims[block['claimId']]
    roles = block['quantityRoles']
    quantities = claim['quantities']
    mappings = {'point': 'effect-estimate', 'lower': 'interval-endpoint', 'upper': 'interval-endpoint',
                'level': 'interval-level', 'se': 'standard-error'}
    for role, index in roles.items():
        q = quantities[index]
        identity = q.get('identity', {})
        require(identity.get('estimand') == mappings[role] and identity.get('intervalKind') == block['kind'],
                'INTERVAL_IDENTITY', f'{slide["id"]}: quantity identity or reported interval type changed.')
    contexts = {(q['identity']['metric'], q['identity']['group'], q['identity']['context'])
                for q in (quantities[i] for i in roles.values())}
    require(len(contexts) == 1, 'INTERVAL_IDENTITY', f'{slide["id"]}: point and interval must refer to the same estimate.')
    reference = block.get('reference')
    require(reference is None or (type(reference) in (int, float) and math.isfinite(reference) and
            block['axis'][0] <= reference <= block['axis'][1] and
            quantities[roles['point']]['identity'].get('nullValue') == reference),
            'INTERVAL_IDENTITY', f'{slide["id"]}: verify the null/reference on the plotted scale.')


def rendered_strings(slide):
    return [slide['title'], *slide.get('body', []), *slide.get('visual', {}).get('text', {}).values()]


def story_report(job, settings, analysis, plan, reviews):
    narrative = plan['narrative']
    require(nonempty(narrative.get('throughline')) and nonempty(narrative.get('priorKnowledge')),
            'TALK_THROUGHLINE', 'State the scientific argument and what the audience is assumed to know.')
    claims = {c['id']:c for c in analysis['claims']}
    evidence = {e['id']:e for e in analysis['evidence']}
    formulas = {f['id']:f for f in analysis.get('formulaDefinitions', [])}
    facts = analysis['researchFacts']
    findings = facts['main-findings'].get('claimIds', [])
    contributions = facts['author-contribution'].get('claimIds', [])
    priorities = narrative.get('priorityClaimIds')
    require_ids(priorities, set(findings+contributions), 'STORY_PRIORITIES',
                'Prioritize findings/propositions or reported contributions from B.')
    if settings['purpose'] == 'production':
        require((not findings or set(priorities) & set(findings)) and
                (not contributions or set(priorities) & set(contributions)),
                'STORY_PRIORITIES', 'A full talk covers the main findings and its reported contribution.')
    seen, covered, first_use = {}, set(), {}
    timing, issues, role_order, seen_titles = [], [], [], set()
    earlier = set()
    visible_lines = {}
    language = settings['language']
    pace = policy()['talk']
    glossary = analysis.get('glossary', [])
    require(isinstance(glossary, list) and all(nonempty(item.get('term')) and nonempty(item.get('meaning'))
            and item.get('claimId') in claims for item in glossary), 'GLOSSARY', 'Glossary terms require sourced explanations.')
    for slide in plan['slides']:
        sid, role = slide['id'], slide.get('role')
        story = slide.get('story', {})
        primary = story.get('primaryClaimId')
        require(role in ROLES and primary in slide['claimIds'] and nonempty(story.get('question')),
                'SLIDE_ARGUMENT', f'{sid}: identify one question, role and primary claim.')
        require(nonempty(reviews[sid].get('explanationRationale')), 'EXPLANATION_REVIEW',
                f'{sid}: record how terms, values and reasoning were checked.')
        dependencies = story.get('dependsOn', [])
        require(isinstance(dependencies, list) and all(d in earlier for d in dependencies), 'STORY_ORDER',
                f'{sid}: dependencies must point to earlier slides.')
        earlier.add(sid)
        role_order.append(role)
        selected = story.get('visibleEvidenceIds')
        require_ids(selected, claims[primary]['evidenceIds'], 'VISIBLE_EVIDENCE',
                    f'{sid}: visible evidence must support the primary claim.')
        source_labels = slide.get('visual', {}).get('sourceEvidenceIds', selected)
        require_ids(source_labels, selected, 'VISIBLE_EVIDENCE', f'{sid}: on-slide citations must identify the primary visual evidence.')
        if slide.get('assetId'):
            require(any(evidence[e].get('assetId') == slide['assetId'] for e in selected), 'VISIBLE_EVIDENCE',
                    f'{sid}: the shown original must support the primary claim.')
        if role in RESULT_ROLES:
            covered.add(primary)
        if primary in seen:
            require(nonempty(story.get('reuseReason')), 'REPEATED_CLAIM',
                    f'{sid}: explain how reusing {primary} advances the argument after {seen[primary]}.')
        seen[primary] = sid
        title = normalized(slide['title'])
        require(title not in seen_titles, 'DUPLICATE_TITLE', f'{sid}: exact same slide headline already used.')
        seen_titles.add(title)
        require((resolve_layout(slide) == 'data-bars') == bool(slide.get('chart')), 'CHART_LAYOUT',
                f'{sid}: native data bars must have source-matched chart data and a visible chart layout.')
        validate_chart(slide, claims)
        validate_interval(slide, claims)
        visual = slide.get('visual', {})
        if visual.get('task') == 'calculation-steps':
            require(visual.get('calculationBasis') in ('reported', 'source-example'), 'CALCULATION_BASIS',
                    f'{sid}: label reported research or a source-provided illustration.')
        if slide['layout'] == 'formula-explainer' or visual.get('task') == 'formula-explanation':
            formula = formulas.get(visual.get('formulaId'), {})
            require(formula.get('evidenceId') in selected, 'FORMULA_SLIDE_SOURCE',
                    f'{sid}: bind the equation to the primary visual evidence.')
            if formula['representation'] == 'original-image':
                require(slide.get('assetId') == evidence[formula['evidenceId']]['assetId'], 'FORMULA_SLIDE_SOURCE',
                        f'{sid}: use the original checked equation asset.')
            bound = {eid for cid in slide['claimIds'] for eid in claims[cid]['evidenceIds']}
            allowed = set().union(*(numbers(q['value']) for cid in slide['claimIds'] for q in claims[cid].get('quantities', [])))
            require(all(v['evidenceId'] in bound and numbers(v['meaning']) <= allowed for v in formula['variables']),
                    'FORMULA_SLIDE_SOURCE', f'{sid}: symbol definitions must be cited and numerical qualifiers indexed.')
        notes = slide['notes']
        visible = rendered_strings(slide)
        readable = ' '.join([*visible, notes])
        def issue(code, detail):
            issues.append({'id':f'{sid}-{code}-{len(issues)+1}', 'slideId':sid, 'code':code, 'severity':'review', 'detail':detail})
        for phrase in PHRASES[language]:
            if phrase in readable.casefold():
                issue('GENERIC_LANGUAGE', f'Review whether “{phrase}” can be replaced by a specific claim or omitted.')
        for line in dict.fromkeys(visible):
            simple = normalized(line).strip('.。！!？?：:；;')
            if len(simple) < 18 or line == slide['title']:
                continue
            if simple in visible_lines and visible_lines[simple] != sid:
                issue('REPEATED_CONTENT', f'This visible sentence repeats content on {visible_lines[simple]}.')
            visible_lines.setdefault(simple, sid)
        for item in glossary:
            term = item['term']
            if term in first_use:
                continue
            pattern = r'(?<![A-Za-z0-9])'+re.escape(term)+r'(?![A-Za-z0-9])' if term.isascii() else re.escape(term)
            if re.search(pattern, readable, re.IGNORECASE):
                first_use[term] = sid
                if normalized(item['meaning']) not in normalized(readable):
                    issue('TERM_EXPLANATION', f'Check the first-use explanation of {term}.')
        estimate = estimate_speech_seconds(notes, pace['hanCharactersPerMinute'], pace['wordsPerMinute'])
        timing.append({'slideId':sid, 'seconds':slide['seconds'], 'estimatedReadingSeconds':estimate})
        if estimate > slide['seconds']:
            issue('NOTES_OVER_BUDGET', f'Estimated {estimate}s of speech in {slide["seconds"]}s, before pauses.')
        if role not in ('cover', 'references') and estimate < slide['seconds']*pace['minimumScriptFractionForReview']:
            issue('NOTES_SPARSE', f'Estimated {estimate}s of script. Check planned explanation or reading pauses.')
    if settings['purpose'] == 'production':
        require(set(priorities) <= covered, 'PRIMARY_RESULT_OMITTED',
                'Every priority finding/contribution must anchor a result, comparison, contribution or closing slide.')
        require(set(findings) <= covered, 'PRIMARY_RESULT_OMITTED',
                'Every B main finding needs a visible primary takeaway. Put secondary results elsewhere in B.')
    slot = settings['durationMinutes']*60
    estimated = sum(item['estimatedReadingSeconds'] for item in timing)
    transitions = plan.get('deliveryTiming', {}).get('readingAndTransitionSeconds', 0)
    require(type(transitions) is int and transitions>=0, 'TIMING', 'Reading and transition time must be a nonnegative integer.')
    if settings['purpose'] == 'production' and estimated+transitions < slot*pace['minimumDeckFractionForReview']:
        issues.append({'id':'deck-NOTES_UNDER_SLOT','slideId':'deck','code':'NOTES_UNDER_SLOT','severity':'review',
                       'detail':f'Estimated speech and declared transitions take {estimated+transitions}s of {slot}s. Rehearse the reading tasks or choose a shorter slot.'})
    return {'contract':EXPERT_CONTRACT, 'planSha256':sha(job/'C/plan.json'), 'priorities':priorities,
            'covered':sorted(covered), 'roles':dict(Counter(role_order)), 'firstUse':first_use,
            'findings':issues, 'timing':timing, 'estimatedSpeechSeconds':estimated, 'declaredTransitionSeconds':transitions,
            'timingMethod':'Approximate reading rate; excludes unplanned pauses and is not a rehearsal.'}
