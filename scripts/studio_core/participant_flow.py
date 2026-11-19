"""Keep source-bound participant counts attached to the stage and analysis set they describe."""

import re

from .common import require


STAGES = {
    'assessed': r'(?:assessed|screened) for eligibility|资格筛查|接受筛查',
    'eligible': r'eligible|met (?:the )?eligibility criteria|符合纳入条件|符合资格',
    'randomized': r'randomi[sz]ed|randomly (?:assigned|allocated)|随机分配|随机入组',
    'allocated': r'allocated|assigned|分配至',
    'received_intervention': r'received (?:the )?(?:allocated |assigned )?(?:intervention|treatment)|接受(?:了)?(?:干预|治疗)',
    'baseline_evaluable': r'baseline[ -]evaluable|evaluable at baseline|基线可评估',
    'analyzed': (r'analy[sz]ed|included in (?:the )?(?:(?:modified )?intention-to-treat |[\w-]+ )?analysis'
                 r'|纳入(?:统计)?分析'),
    'completed': r'completed|完成(?:了)?(?:随访|研究|干预)',
    'lost_to_follow_up': r'lost to follow[ -]up|失访',
}
STAGE_MARKERS = re.compile(
    r'(?<![A-Za-z])(?:' + '|'.join(f'(?P<{stage}>{terms})' for stage, terms in STAGES.items()) + r')(?![A-Za-z])',
    re.I,
)
ANALYSIS_SETS = re.compile(
    r'\b(?P<modified_itt>mITT|modified[ -](?:ITT|intention[ -]to[ -]treat))\b'
    r'|\b(?P<itt>ITT|intention[ -]to[ -]treat)\b'
    r'|\b(?P<per_protocol>PP|per[ -]protocol)\b|(?P<other>全分析集|安全性分析集)',
    re.I,
)
PEOPLE = re.compile(
    r'participants?|patients?|people|persons?|individuals?|subjects?|volunteers?|students?|adults?|children|'
    r'受试者|参与者|参与人|患者|人|例',
    re.I,
)
UNCERTAIN = re.compile(
    r'\b(?:not|never|expected|planned|targeted|approximately|about|at least|up to|fewer than|more than|'
    r'excluded from)\b|未被|预计|计划|至少|约(?:有)?\s*\d',
    re.I,
)
CLAUSE_BREAK = re.compile(r'[,;.!?](?=\s|$)|[，；。！？]|\b(?:whereas|while)\b', re.I)
SCOPE_KEYS = ('study_id', 'population', 'stage', 'group', 'timepoint', 'analysis_set')
UNKNOWN = {'unknown', 'unspecified', 'not-provided'}
FLOW_CODE = 'CROSS_FILE_PARTICIPANT_FLOW'


def clean(text):
    return ' '.join(text.split())


def stage_wording(text):
    return {match.lastgroup for match in STAGE_MARKERS.finditer(text)}


def analysis_wording(text):
    return {match.lastgroup for match in ANALYSIS_SETS.finditer(text)}


def count_clause(record, text):
    """Find the uniquely located clause containing this exact integer and a participant noun."""
    literal = record['literal']
    if not re.fullmatch(r'(?:0|[1-9]\d*|[1-9]\d{0,2}(?:,\d{3})+)', literal):
        return None
    if record.get('rounding', 'exact') != 'exact':
        return None
    token = re.compile(r'(?<![\d.,+−–—-])' + re.escape(literal) + r'(?![\d%％]|[.,−–—-]\d)')
    hits = [(clause, match) for clause in CLAUSE_BREAK.split(text) for match in token.finditer(clause)]
    if len(hits) != 1:
        return None
    clause, hit = hits[0]
    noun = record['unitAnchor'].strip()
    nouns = list(re.finditer(r'(?<![A-Za-z])' + re.escape(noun) + r'(?![A-Za-z])', clause, re.I))
    if len(nouns) != 1:
        return None
    if UNCERTAIN.search(clause):
        return None
    noun_hit = nouns[0]
    if hit.end() <= noun_hit.start():
        attached = not STAGE_MARKERS.sub('', clause[hit.end():noun_hit.start()]).strip()
    else:
        gap = STAGE_MARKERS.sub('', clause[noun_hit.end():hit.start()]).strip()
        attached = bool(re.fullmatch(r'(?:(?:was|were)\s*)?(?:\(?\s*n\s*=|[:=])|was|were', gap, re.I))
    if not attached:
        return None
    return clause, hit


def is_participant_count(record):
    return (record['kind'] == 'quantity' and record.get('unit') == 'count'
            and bool(PEOPLE.fullmatch(record.get('unitAnchor', '').strip())))


def validate(record):
    """Validate the optional structured mapping without assigning undocumented counts."""
    flow = record['participantFlow']
    fields = {*SCOPE_KEYS, 'count', 'reported_stage', 'anchors'}
    require(is_participant_count(record) and isinstance(flow, dict) and fields <= flow.keys()
            and not set(flow) - fields - {'relations'}, FLOW_CODE,
            'Provide the participant stage mapping on a quantity with a participant-count unit.')
    text_fields = (*SCOPE_KEYS, 'reported_stage')
    require(all(isinstance(flow[key], str) and clean(flow[key]) for key in text_fields)
            and type(flow['count']) is int and flow['count'] >= 0, FLOW_CODE,
            'Participant flow identity fields must be nonempty strings and count an exact non-negative integer.')
    flow = {**flow, **{key: clean(flow[key]) for key in text_fields}}
    stage = flow['stage']
    require(stage in STAGES or stage == 'unknown', FLOW_CODE,
            'Use a supported participant stage or unknown and preserve the source wording.')
    require(re.fullmatch(r'(?:0|[1-9]\d*|[1-9]\d{0,2}(?:,\d{3})+)', record['literal'])
            and int(record['literal'].replace(',', '')) == flow['count'], FLOW_CODE,
            'The structured count must equal the exact integer token bound to the source.')
    require(flow['population'] == record['identity']['population'], FLOW_CODE,
            'The participant flow population must match the anchored population identity.')
    require(record['identity'].get('sampleCount', str(flow['count'])) == str(flow['count']), FLOW_CODE,
            'The stage count and declared sample count disagree.')

    anchors = flow['anchors']
    scoped = {k for k in ('group', 'timepoint', 'analysis_set')
              if flow[k].casefold() not in UNKNOWN | {'not-applicable'}}
    require(isinstance(anchors, dict) and set(anchors) == scoped, FLOW_CODE,
            'Provide a local source phrase for each applicable, known group, timepoint and analysis set.')
    quote = record['quote']
    require(all(isinstance(value, str) and clean(value) and clean(value) in quote
                for value in anchors.values()) and flow['reported_stage'] in quote, FLOW_CODE,
            'The participant stage and scope phrases must occur in the cited source span.')
    relations = flow.get('relations', [])
    require(isinstance(relations, list) and all(
        isinstance(relation, dict) and set(relation) == {'stage', 'relation', 'anchor'}
        and isinstance(relation['stage'], str) and relation['stage'] in STAGES
        and relation['relation'] in ('subset-of', 'disjoint-from', 'same-cohort-as')
        and isinstance(relation['anchor'], str) and clean(relation['anchor'])
        and clean(relation['anchor']) in quote for relation in relations), FLOW_CODE,
        'Stage relationships require an anchored statement. They do not establish any other count.')

    clause = count_clause(record, quote)
    observed = stage_wording(clause[0]) if clause else set()
    label_types = analysis_wording(anchors.get('analysis_set', ''))
    nearby_types = analysis_wording(clause[0]) if clause else set()
    # Keep names such as "Safety set" even without a general analysis-set category.
    analysis_kind = next(iter(label_types), 'reported') if len(label_types) <= 1 else 'unknown'
    canonical = {'itt', 'modified_itt', 'per_protocol'}
    claimed_kind = flow['analysis_set'].partition(':')[0].casefold()
    set_resolved = (
        (stage != 'analyzed' or 'analysis_set' in scoped)
        and len(label_types) <= 1
        and (not nearby_types or nearby_types == label_types)
        and (claimed_kind not in canonical or analysis_kind == claimed_kind)
    )
    declared_stage = stage_wording(flow['reported_stage'])
    declared_identity_stage = record['identity'].get('sampleStage')
    confirmed = (stage != 'unknown' and bool(clause) and flow['reported_stage'] in clause[0]
                 and observed == {stage} and (not declared_stage or declared_stage == observed)
                 and (declared_identity_stage not in STAGES or declared_identity_stage == stage)
                 and all(flow[k].casefold() not in UNKNOWN | {'not-applicable'}
                         for k in ('study_id', 'population', 'group', 'timepoint'))
                 and set_resolved)
    return {**flow, 'analysis_kind': analysis_kind if 'analysis_set' in scoped else None,
            'evidence': 'confirmed' if confirmed else 'unresolved',
            'source_locator': {**record['at'], 'sha256': record['sourceSha256']}}


def legacy_signature(record):
    if not is_participant_count(record):
        return None
    local = record.get('_statement')
    if not stage_wording(local or record['quote']) and 'sampleStage' not in record.get('identity', {}):
        return None
    located = count_clause(record, local) if local else None
    if located is None:
        return 'unknown', None
    clause, hit = located
    stages = stage_wording(clause)
    sets = analysis_wording(clause)
    if len(stages) != 1 or len(sets) > 1:
        return 'unknown', None
    stage = next(iter(stages))
    if stage == 'analyzed' and not sets:
        return stage, None
    masked = clause[:hit.start()] + '<count>' + clause[hit.end():]
    statement = local.replace(clause, masked, 1).rstrip('.。')
    statement = STAGE_MARKERS.sub(lambda match: '<' + match.lastgroup + '>', statement)
    statement = ANALYSIS_SETS.sub(lambda match: '<' + match.lastgroup + '>', statement)
    return stage, clean(statement).casefold()


def comparable(left, right):
    """Return the reason to hold a mapped flow comparison, if any."""
    a, b = (f.get('participantFlow') for f in (left, right))
    if a is not None or b is not None:
        if not a or not b or any(item['evidence'] != 'confirmed' for item in (a, b)):
            return 'PARTICIPANT_STAGE_UNRESOLVED', 'Bind the participant count to a confirmed stage and scope on both sides.'
        if any(a[k] != b[k] for k in (*SCOPE_KEYS, 'analysis_kind')):
            return 'PARTICIPANT_SCOPE_MISMATCH', 'The study, participant stage, group, timepoint or analysis set differs.'
        return None
    signatures = [legacy_signature(f) for f in (left, right)]
    if any(signatures):
        first, second = signatures
        if not first or not second or not first[1] or first != second:
            return 'PARTICIPANT_STAGE_UNRESOLVED', 'The mapped participant count may refer to a different flow stage or analysis population.'
    return None


def confirmed_scope(record):
    flow = record.get('participantFlow')
    if flow and flow['evidence'] == 'confirmed':
        return tuple(flow[key] for key in (*SCOPE_KEYS, 'analysis_kind'))
    return None


def withhold_disputed_counts(facts, comparisons):
    """Carry an explicitly mapped source disagreement into presentations using that count."""
    disputes = {}
    for row in comparisons.values():
        if row['status'] != 'source-conflict' or row['intent'] != 'source-consistency':
            continue
        left, right = (facts[row[side]] for side in ('left', 'right'))
        scope = confirmed_scope(left)
        if scope and scope == confirmed_scope(right):
            disputes.setdefault(scope, []).append(row['id'])
    for row in comparisons.values():
        if row['intent'] != 'must-match':
            continue
        left, right = (confirmed_scope(facts[row[side]]) for side in ('left', 'right'))
        if left and left == right and left in disputes:
            row.update(status='source-conflict', decision='NEEDS_REVIEW', evidenceStatus='SOURCE_CONFLICT',
                       priority='P0', sourceConflictChecks=disputes[left],
                       reason='The linked sources disagree on this participant count. Reconcile the evidence first.')
