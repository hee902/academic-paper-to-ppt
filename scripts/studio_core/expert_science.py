"""Validate facts and source-bound scientific representations for new runs."""
import re
import unicodedata

from .common import EXPERT_CONTRACT, require
from .contracts import indexed, normalized, numbers

FACTS = (
    'question', 'theory-and-gap', 'hypotheses', 'study-material', 'design-and-methods',
    'formula-and-calculation', 'main-findings', 'author-contribution', 'application', 'limitations',
)
INFERENCE = {'descriptive', 'associational', 'causal', 'predictive', 'hypothetical',
             'theoretical', 'qualitative', 'evidence-synthesis'}
CONTRIBUTION = {'theoretical', 'methodological', 'empirical', 'engineering', 'practical'}
SUP = str.maketrans('0123456789+-=()', '⁰¹²³⁴⁵⁶⁷⁸⁹⁺⁻⁼⁽⁾')
SUB = str.maketrans('0123456789+-=()', '₀₁₂₃₄₅₆₇₈₉₊₋₌₍₎')


def active(state):
    mode = state['settings'].get('workflow', 'legacy')
    require(mode in ('legacy', 'expert') and
            (state.get('expertContract') == EXPERT_CONTRACT) == (mode == 'expert'),
            'EXPERT_CONTRACT', 'The recorded workflow and expert contract must agree.')
    return mode == 'expert'


def nonempty(value):
    return isinstance(value, str) and bool(value.strip())


def require_ids(values, index, code, message):
    require(isinstance(values, list) and values and all(isinstance(v, str) and v in index for v in values)
            and len(set(values)) == len(values), code, message)


def formula_record(entry, evidence, review):
    """Return the presentation text, while retaining native run positions."""
    fid = entry['id']
    e = evidence.get(entry.get('evidenceId'), {})
    method = entry.get('representation')
    require(method in ('editable-text', 'original-image') and e, 'FORMULA_SOURCE', f'{fid}: cite the original equation.')
    if method == 'original-image':
        require(e['kind'] == 'formula' and not entry.get('runs'), 'FORMULA_SOURCE', f'{fid}: retain the reviewed formula crop.')
        display = None
    else:
        runs = entry.get('runs', [])
        require(isinstance(runs, list) and 0 < len(runs) <= 24 and all(
            isinstance(r, dict) and isinstance(r.get('text'), str) and r['text'] and
            r.get('script', 'base') in ('base', 'sub', 'sup') and not re.search(r'[\r\n\t]', r['text'])
            for r in runs
        ), 'FORMULA_RUNS', f'{fid}: use short inline text runs; retain complex equations as original images.')
        display = ''.join(r['text'] for r in runs)
        require(len(display) <= 100 and re.search(r'[=≈≤≥<>∝∼]', display) and
                not re.search(r'[\\{}\[\]∫∑√⁰¹²³⁴⁵⁶⁷⁸⁹₀₁₂₃₄₅₆₇₈₉]', display),
                'FORMULA_RUNS', f'{fid}: inline expressions only; keep complex notation in the original.')
        source = entry.get('sourceExpression', '')
        compact = lambda s: ''.join(unicodedata.normalize('NFC', s).split())
        require(e['kind'] == 'text' and nonempty(source) and compact(source) in compact(e['quote']),
                'FORMULA_SOURCE', f'{fid}: editable notation needs the exact expression in a verified text quote.')
        unicode_parts, linear_parts = [], []
        for i, run in enumerate(runs):
            script = run.get('script', 'base')
            value = run['text']
            if script == 'base':
                unicode_parts.append(value)
                linear_parts.append(value)
                continue
            require(i and runs[i-1].get('script', 'base') == 'base' and
                    runs[i-1]['text'][-1].isalnum() and re.fullmatch(r'[0-9+\-=()]+', value),
                    'FORMULA_RUNS', f'{fid}: attach a numeric script to a base symbol.')
            unicode_parts.append(value.translate(SUP if script == 'sup' else SUB))
            linear_parts.append(('^' if script == 'sup' else '_') + (value if len(value) == 1 else '{'+value+'}'))
        require(compact(source) in {compact(''.join(unicode_parts)), compact(''.join(linear_parts))},
                'FORMULA_FIDELITY', f'{fid}: sign, symbol or script position differs from the source.')
    variables = entry.get('variables', [])
    require(isinstance(variables, list) and 0 < len(variables) <= 6, 'FORMULA_VARIABLES', f'{fid}: explain each shown symbol.')
    seen = set()
    for var in variables:
        symbol = var.get('symbol')
        variable_evidence = evidence.get(var.get('evidenceId'), {})
        source_term = var.get('sourceTerm', symbol)
        require(nonempty(symbol) and symbol not in seen and nonempty(var.get('meaning')) and variable_evidence
                and nonempty(source_term), 'FORMULA_VARIABLES', f'{fid}: use unique symbols with source-linked meanings.')
        if variable_evidence['kind'] == 'text':
            require(normalized(source_term) in normalized(variable_evidence['quote']), 'FORMULA_VARIABLES',
                    f'{fid}: symbol {symbol} is absent from its cited variable definition.')
        seen.add(symbol)
    require(nonempty(review.get('rationale')) and review.get('status') == 'verified', 'FORMULA_REVIEW',
            f'{fid}: record an actual source review of transcription and variable meanings.')
    return display


def validate_facts(analysis, review, claims, evidence):
    facts = analysis.get('researchFacts', {})
    require(isinstance(facts, dict) and set(facts) == set(FACTS), 'RESEARCH_FACTS',
            'Review every research fact category; mark absent or inapplicable information with a reason.')
    for key, fact in facts.items():
        status = fact.get('status')
        require(status in ('reported', 'not-reported', 'not-applicable'), 'RESEARCH_FACTS', f'{key}: unknown fact status.')
        if status == 'reported':
            require_ids(fact.get('claimIds'), claims, 'RESEARCH_FACTS', f'{key}: cite distinct, supported claims.')
        else:
            require(nonempty(fact.get('reason')) and not fact.get('claimIds'), 'RESEARCH_FACTS', f'{key}: explain the missing information.')
    require(facts['question']['status'] == 'reported', 'RESEARCH_FACTS', 'Locate the research question in the supplied material.')
    require(facts['main-findings']['status'] == 'reported' or facts['author-contribution']['status'] == 'reported',
            'RESEARCH_FACTS', 'Locate the central finding, proposition or reported contribution before making slides.')
    scope = analysis['researchDesign']['inferenceScope']
    for claim in claims.values():
        inference = claim.get('inference')
        require(inference in INFERENCE, 'CLAIM_INFERENCE', f'{claim["id"]}: declare the actual inference.')
        require(inference != 'causal' or scope == 'causal-identification-claimed', 'CAUSAL_SCOPE',
                f'{claim["id"]}: a causal claim exceeds the stated research design.')
        for quantity in claim.get('quantities', []):
            if 'identity' in quantity:
                validate_identity(quantity, evidence[quantity['evidenceId']], claim['id'])
    contribution_ids = facts['author-contribution'].get('claimIds', [])
    contributions = analysis.get('contributionTypes', {})
    require(isinstance(contributions, dict) and set(contributions) == set(contribution_ids) and
            all(value in CONTRIBUTION for value in contributions.values()), 'CONTRIBUTION_TYPE',
            'Classify each reported contribution by its actual type; originality remains a domain review.')
    require(nonempty(review.get('factsRationale')), 'FACTS_REVIEW', 'Record how the full text supports the facts and what remains uncertain.')
    formulas = indexed(analysis['formulaDefinitions'], 'formula') if analysis.get('formulaDefinitions') else {}
    formula_reviews = indexed(review['formulas'], 'formula review') if review.get('formulas') else {}
    require(set(formula_reviews) == set(formulas), 'FORMULA_REVIEW', 'Review exactly the recorded formulas.')
    for fid, entry in formulas.items():
        formula_record(entry, evidence, formula_reviews[fid])
    return {'facts': facts, 'contributionTypes': contributions, 'formulas': list(formulas)}


def validate_identity(quantity, evidence, claim_id):
    identity = quantity['identity']
    require(isinstance(identity, dict) and all(nonempty(identity.get(k)) for k in ('metric', 'group', 'context', 'label')) and
            identity.get('estimand') in ('observed-value', 'effect-estimate', 'interval-endpoint', 'interval-level', 'standard-error'),
            'QUANTITY_IDENTITY', f'{claim_id}: define metric, group, context, label and estimand.')
    if evidence['kind'] == 'text':
        anchor = identity.get('anchor', '')
        require(nonempty(anchor) and normalized(anchor) in normalized(evidence['quote']) and
                normalized(identity['group']) in normalized(anchor) and numbers(quantity['value']) <= numbers(anchor),
                'QUANTITY_IDENTITY', f'{claim_id}: group and value need the same local source anchor.')
    return identity
