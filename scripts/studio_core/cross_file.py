"""Verify explicitly mapped facts against local files and compare their declared identities."""

import csv
from decimal import Decimal
from fractions import Fraction
from pathlib import Path
import re
import unicodedata

from pypdf import PdfReader

from . import participant_flow
from .common import read, require, sha, write
from .pptx_edit import require_keys
from .pptx_parts import Deck, find, findall, local_file, parse_xml, q, read_package, shape_meta, text_of


SCHEMA = 'academic-cross-file-v1'
KINDS = {'term', 'definition', 'quantity', 'formula', 'design', 'inference', 'parameter', 'claim'}
SCOPE_FIELDS = {'population', 'subgroup', 'inclusion', 'exclusion', 'sampleUnit', 'sampleCount',
                'sampleStage', 'denominator', 'time', 'comparison', 'quantifier', 'outcome'}
IDENTITY = SCOPE_FIELDS | {'metric', 'estimand', 'scale', 'model', 'intervalKind', 'level', 'bound',
                           'construct', 'parameterOrigin', 'scenarioRelation'}
STATEMENT_KINDS = {'claim', 'inference', 'design', 'parameter'}
VERIFIED = {'exact', 'verified-equivalent', 'compatible-with-rounding'}
QUANTITY_ID = {'metric', 'population', 'estimand', 'scale'}
NUMBER = re.compile(r'[+−-]?(?:(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?|\.\d+)(?:[eE][+−-]?\d{1,3})?[%％]?')
INFERENCES = {'descriptive', 'associational', 'causal', 'predictive', 'simulated', 'observed-longitudinal',
              'retrospective-recollection', 'modeled-valuation', 'realized-value', 'method-application',
              'theoretical-novelty', 'proposal', 'evaluated-policy', 'evidence-synthesis', 'hypothesis'}
UNITS = {
    '1': ('', 1), 'fraction': ('', 1), '%': ('', Fraction(1, 100)), 'percent': ('', Fraction(1, 100)),
    'percentage-point': ('percentage-point', 1), 'count': ('count', 1),
    'ms': ('time', Fraction(1, 1000)), 's': ('time', 1), 'min': ('time', 60), 'h': ('time', 3600),
    'day': ('time', 86400), 'mm': ('length', Fraction(1, 1000)), 'cm': ('length', Fraction(1, 100)),
    'm': ('length', 1), 'km': ('length', 1000), 'mg': ('mass', Fraction(1, 1000000)),
    'g': ('mass', Fraction(1, 1000)), 'kg': ('mass', 1), 'mL': ('volume', Fraction(1, 1000)), 'L': ('volume', 1),
}
UNIT_ALIASES = {
    'ms': {'ms', 'millisecond', 'milliseconds', '毫秒'}, 's': {'s', 'sec', 'second', 'seconds', '秒'},
    'min': {'min', 'minute', 'minutes', '分钟'}, 'h': {'h', 'hour', 'hours', '小时'},
    'day': {'day', 'days', '天'}, 'm': {'m', 'meter', 'metre', 'meters', 'metres', '米'},
    'km': {'km', 'kilometer', 'kilometers', '公里', '千米'}, 'cm': {'cm', 'centimeter', 'centimeters', '厘米'},
    'mm': {'mm', 'millimeter', 'millimeters', '毫米'}, 'kg': {'kg', 'kilogram', 'kilograms', '千克', '公斤'},
    'g': {'g', 'gram', 'grams', '克'}, 'mg': {'mg', 'milligram', 'milligrams', '毫克'},
    'L': {'L', 'l', 'liter', 'litre', 'liters', 'litres', '升'}, 'mL': {'mL', 'ml', 'milliliters', '毫升'},
    'percentage-point': {'pp', 'percentage point', 'percentage points', '个百分点'},
    '%': {'%', '％', 'percent', '百分比'}, 'percent': {'%', '％', 'percent', '百分比'},
}
INTERVAL_WORDS = {
    'confidence': r'\bCI\b|\bconfidence\b|置信', 'prediction': r'\bPI\b|\bprediction\b|预测区间',
    'credible': r'\bCrI\b|\bcredible\b|可信区间', 'sensitivity': r'\bsensitivity\b|敏感性',
}
UNICODE_SCRIPTS = (('⁰¹²³⁴⁵⁶⁷⁸⁹⁺⁻', '^'), ('₀₁₂₃₄₅₆₇₈₉₊₋', '_'))
STATEMENT_END = re.compile(r'(?<!\b[A-Za-z])(?<!\bFig)(?<!\bDr)(?<!\bvs)[.!?](?=\s|$)|[。！？]')
DEPENDENT_SCOPE = re.compile(
    r'^(?:(?:(?:all|some|none|each|both) of )?(?:them|these|those)\b|'
    r'(?:they|their|it|its|the former|the latter|respectively)\b|without\b[^,;]*$|其中|上述|这些|其余|分别)', re.I)
# Hints can only request review of an otherwise matching quantity. They never establish a population or a conflict.
QUANTITY_SCOPE_HINTS = re.compile(
    r'\b(?:only|exclud(?:e|ed|es|ing)|subgroups?|subsets?|adults?|children|'
    r'whole sample|full sample|overall sample|(?:all|every) (?:participants?|patients?|people|records?|samples?|items?|units?|sites?)|'
    r'(?:19|20)\d{2}\s*[-–—]\s*(?:19|20)\d{2})\b|仅限|仅纳入|排除|亚组|全样本|全部受试者|成年人|儿童',
    re.I)
SMALL_COUNT_WORDS = dict(zip(
    'zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen seventeen eighteen nineteen'.split(),
    map(str, range(20)), strict=True))
COMPOUND_COUNT_PREFIX = re.compile(
    r'\b(?:twenty|thirty|forty|fifty|sixty|seventy|eighty|ninety|hundred|thousand|million|billion)(?:\s+and)?\s+$', re.I)


def compact(value):
    """Normalize whitespace, never collapse superscripts, digits, signs or case."""
    return ' '.join(unicodedata.normalize('NFC', value).split())


def located_statement(content, quote):
    """Get the unique local span around the quote, including its subject and qualifiers."""
    start = content.index(quote)
    if content.find(quote, start + 1) != -1:
        return None
    before, end = 0, start + len(quote)
    for boundary in STATEMENT_END.finditer(content):
        stop = boundary.end()
        if stop <= start:
            before = stop
        elif stop >= end:
            return content[before:stop].strip()
    return content[before:].strip()


def statement_key(text):
    if not text or text.endswith(('...', '…')):
        return None
    return text[:-1].rstrip() if text.endswith(('.', '。')) else text


def count_value(token):
    """Normalize a single printed count, without interpreting ranges or implied units."""
    token = compact(token).casefold()
    if re.fullmatch(r'(?:0|[1-9][0-9]*|[1-9][0-9]{0,2}(?:,[0-9]{3})+)', token):
        return token.replace(',', '')
    return SMALL_COUNT_WORDS.get(token)


def formula(value):
    result = ''.join(compact(value).replace('−', '-').split())
    for glyphs, mark in UNICODE_SCRIPTS:
        mapping = str.maketrans(glyphs, '0123456789+-')
        result = re.sub('[' + glyphs + ']+', lambda m: mark + '{' + m.group().translate(mapping) + '}', result)
    return result


def keys(value, choices, mandatory, code='CROSS_FILE_LOCATOR'):
    require_keys(value, set(choices), set(mandatory), code)


def ordinal(value, available, field):
    require(type(value) is int and 1 <= value <= len(available), 'CROSS_FILE_LOCATOR',
            f'{field} must be between 1 and {len(available)}.')
    return available[value - 1]


class Source:
    def __init__(self, base, record):
        keys(record, ('id', 'role', 'path', 'sha256'), ('id', 'role', 'path', 'sha256'), 'CROSS_FILE_SOURCE')
        self.id, self.role = record['id'], record['role']
        self.path = local_file(base / record['path'])
        self.sha256 = sha(self.path)
        require(record['sha256'] == self.sha256, 'CROSS_FILE_SOURCE_CHANGED', f'{self.id}: source SHA-256 differs.')
        self.kind = self.path.suffix.lower()
        if self.kind == '.pptx':
            self.data = Deck(self.path)
        elif self.kind == '.pdf':
            reader = PdfReader(self.path)
            require(not reader.is_encrypted, 'CROSS_FILE_SOURCE', f'{self.id}: encrypted PDF is unsupported.')
            self.data = reader
        elif self.kind == '.docx':
            parts = read_package(self.path)
            require('word/document.xml' in parts, 'CROSS_FILE_SOURCE', f'{self.id}: no main document body.')
            root = parse_xml(parts['word/document.xml'])
            self.data = [''.join(t.text or '' for t in findall(p, './/w:t'))
                         for p in findall(root, 'w:body//w:p')]
        elif self.kind == '.csv':
            with self.path.open(encoding='utf-8-sig', newline='') as stream:
                self.data = list(csv.reader(stream, strict=True))
        elif self.kind in ('.md', '.txt'):
            self.data = self.path.read_text(encoding='utf-8-sig').splitlines()
        else:
            require(False, 'CROSS_FILE_SOURCE', f'{self.id}: use PDF, PPTX, DOCX, UTF-8 CSV, TXT or Markdown.')

    def summary(self):
        return {'id': self.id, 'role': self.role, 'file': self.path.name, 'sha256': self.sha256, 'format': self.kind}

    def content(self, at):
        at = {key: value for key, value in at.items() if key != 'source'}
        if self.kind == '.pdf':
            keys(at, ('page',), ('page',))
            return ordinal(at['page'], self.data.pages, 'PDF page').extract_text() or ''
        if self.kind == '.docx':
            keys(at, ('paragraph',), ('paragraph',))
            return ordinal(at['paragraph'], self.data, 'Word paragraph')
        if self.kind == '.csv':
            keys(at, ('row', 'column'), ('row', 'column'))
            return ordinal(at['column'], ordinal(at['row'], self.data, 'CSV row'), 'CSV column')
        if self.kind != '.pptx':
            keys(at, ('line',), ('line',))
            return ordinal(at['line'], self.data, 'text line')

        keys(at, ('slide', 'shape', 'notes', 'tableCell', 'chartPoint', 'scripts'), ('slide',))
        deck = self.data
        part = deck.slide_part(at['slide'])
        if at.get('notes') is True:
            keys(at, ('slide', 'notes', 'scripts'), ('slide', 'notes'))
            _, _, body = deck.notes(part)
            return text_of(body, math_scripts=at.get('scripts', False)) if body is not None else ''
        shapes = deck.shapes(part)
        if 'shape' not in at:
            keys(at, ('slide', 'scripts'), ('slide',))
            return '\n'.join(text_of(s, math_scripts=at.get('scripts', False)) for shape in shapes
                             for s in shape.iter(q('p', 'sp')))
        matches = [s for s in shapes if shape_meta(s).get('id') == str(at['shape'])]
        require(len(matches) == 1, 'CROSS_FILE_LOCATOR', f'PPTX slide {at["slide"]} has no unique shape {at["shape"]}.')
        shape = matches[0]
        require(not ('tableCell' in at and 'chartPoint' in at), 'CROSS_FILE_LOCATOR', 'Choose a table cell or a chart point.')
        if 'tableCell' in at:
            row, column = at['tableCell']
            rows = findall(shape, './/a:tbl/a:tr')
            cell = ordinal(column, findall(ordinal(row, rows, 'table row'), 'a:tc'), 'table column')
            return '\n'.join(''.join(t.text or '' for t in findall(p, './/a:t')) for p in findall(cell, 'a:txBody/a:p'))
        if 'chartPoint' in at:
            point = at['chartPoint']
            keys(point, ('series', 'point', 'field'), ('series', 'point', 'field'))
            pair = deck.chart_pair(part, shape, point['series'], point['point'])
            require(point['field'] in ('pair', 'category', 'value', 'axisLabel', 'seriesLabel'), 'CROSS_FILE_LOCATOR',
                    'Select category, value, pair, axisLabel or seriesLabel.')
            if point['field'] == 'pair':
                return ' | '.join(pair[k] for k in ('category', 'value', 'axisLabel', 'seriesLabel') if pair[k])
            return pair[point['field']]
        return '\n'.join(text_of(s, math_scripts=at.get('scripts', False)) for s in shape.iter(q('p', 'sp')))


def numerical(literal):
    require(isinstance(literal, str) and NUMBER.fullmatch(literal), 'CROSS_FILE_NUMBER', f'Invalid numeric literal: {literal!r}.')
    token = literal.replace('−', '-').replace(',', '').rstrip('%％')
    number = Decimal(token)
    require(abs(number.adjusted()) <= 300 and abs(number.as_tuple().exponent) <= 300, 'CROSS_FILE_NUMBER', 'Numeric exponent is out of bounds.')
    return Fraction(number), Fraction(10) ** number.as_tuple().exponent


def numeric_tokens(quote):
    # A hyphen between digits is a range delimiter. A minus glyph remains signed.
    quote = re.sub(r'(?<=\d)-(?=\d)', ' – ', quote)
    return NUMBER.findall(quote)


def fact_record(sources, fact):
    allowed = {'id', 'kind', 'at', 'quote', 'literal', 'identity', 'anchors', 'unit', 'unitAnchor',
               'rounding', 'classification', 'defines', 'status', 'reason', 'participantFlow'}
    keys(fact, allowed, ('id', 'kind'), 'CROSS_FILE_FACT')
    require(fact['kind'] in KINDS, 'CROSS_FILE_FACT', f'{fact["id"]}: unsupported fact kind.')
    if fact.get('status') == 'not-provided':
        require(set(fact) == {'id', 'kind', 'status', 'reason'} and compact(fact['reason']), 'CROSS_FILE_FACT',
                'Use a reason and no invented locator for missing evidence.')
        return fact.copy()
    require('status' not in fact, 'CROSS_FILE_FACT', 'Omit status for a fact anchored in a source.')
    at, quote, literal = fact['at'], compact(fact['quote']), compact(fact['literal'])
    source = sources[at['source']]
    content = compact(source.content(at))
    require(quote and quote in content, 'CROSS_FILE_QUOTE', f'{fact["id"]}: quote does not occur at {at}.')
    kind = fact['kind']
    if kind == 'quantity':
        require(literal and literal in numeric_tokens(quote), 'CROSS_FILE_ANCHOR',
                f'{fact["id"]}: exact signed numeric token is absent from the anchored quote.')
        numerical(literal)
        unit, unit_anchor = fact['unit'], fact.get('unitAnchor')
        require(isinstance(unit, str) and unit.strip(), 'CROSS_FILE_UNIT', f'{fact["id"]}: declare the unit.')
        if literal.endswith(('%', '％')):
            require(unit in ('%', 'percent'), 'CROSS_FILE_UNIT', f'{fact["id"]}: percent token is not an absolute percentage-point unit.')
        require((unit_anchor and compact(unit_anchor) in quote) or unit == '1', 'CROSS_FILE_UNIT',
                f'{fact["id"]}: unit anchor must be in the quote (including an explicit count noun).')
        if unit in UNIT_ALIASES:
            require(compact(unit_anchor) in UNIT_ALIASES[unit], 'CROSS_FILE_UNIT',
                    f'{fact["id"]}: unit anchor {unit_anchor!r} does not name {unit}.')
        require(fact.get('rounding', 'exact') in ('nearest', 'exact'), 'CROSS_FILE_NUMBER', 'Use nearest or exact rounding.')
    else:
        locate = formula(literal) in formula(quote) if kind == 'formula' else literal in quote
        require(literal and locate, 'CROSS_FILE_ANCHOR', f'{fact["id"]}: literal does not occur in the quote.')
        if kind == 'inference':
            require(fact.get('classification') in INFERENCES, 'CROSS_FILE_INFERENCE', 'Declare the inference type assessed from the source.')

    identity = fact.get('identity', {})
    anchors = fact.get('anchors', {})
    keys(identity, IDENTITY, QUANTITY_ID if kind == 'quantity' else (), 'CROSS_FILE_IDENTITY')
    require(isinstance(anchors, dict) and anchors.keys() == identity.keys(), 'CROSS_FILE_IDENTITY',
            f'{fact["id"]}: every identity field needs a local source phrase.')
    for field, value in identity.items():
        require(isinstance(value, str) and value.strip() and isinstance(anchors[field], str)
                and compact(anchors[field]) and compact(anchors[field]) in quote, 'CROSS_FILE_IDENTITY',
                f'{fact["id"]}: unresolved identity field {field}. Expand or correct the source quote.')
    if 'sampleCount' in identity:
        anchor = compact(anchors['sampleCount'])
        count = count_value(identity['sampleCount'])
        token = (r'(?<![0-9A-Za-z.+−–—-])' + re.escape(anchor)
                 + r'(?![0-9A-Za-z%％]|[.,–—-]\d|\s+(?:hundred|thousand|million|billion)\b)')
        observed = any(not (anchor.isalpha() and COMPOUND_COUNT_PREFIX.search(quote[:match.start()]))
                       for match in re.finditer(token, quote, re.I))
        require('sampleUnit' in identity and count is not None and count == count_value(anchor)
                and observed, 'CROSS_FILE_SCOPE_COUNT',
                f'{fact["id"]}: bind the exact count token and its source-supported sample unit.')
        identity = {**identity, 'sampleCount': count}
    if 'intervalKind' in identity:
        require(identity['intervalKind'] in ('confidence', 'prediction', 'credible', 'sensitivity', 'descriptive', 'unknown'),
                'CROSS_FILE_IDENTITY', 'Use an explicit interval interpretation.')
        recognized = {kind for kind, pattern in INTERVAL_WORDS.items() if re.search(pattern, anchors['intervalKind'], re.I)}
        require(not recognized or recognized == {identity['intervalKind']}, 'CROSS_FILE_INTERVAL_KIND',
                f'{fact["id"]}: the source interval wording conflicts with the declared kind or mixes several kinds.')
    if 'parameterOrigin' in identity:
        require(identity['parameterOrigin'] in ('observed', 'assigned', 'external-assumption', 'estimated'),
                'CROSS_FILE_IDENTITY', 'Distinguish observed, assigned, externally assumed and estimated parameters.')
    if 'scenarioRelation' in identity:
        require(identity['scenarioRelation'] in ('parallel-alternatives', 'sequential-cumulative', 'unknown'),
                'CROSS_FILE_IDENTITY', 'Distinguish alternative specifications from cumulative steps.')
    record = {**fact, 'literal': literal, 'quote': quote, **({'identity': identity} if 'identity' in fact else {}),
              'sourceRole': source.role, 'sourceSha256': source.sha256,
              '_statement': located_statement(content, quote) if kind in STATEMENT_KINDS | {'quantity', 'definition'} else None}
    if 'participantFlow' in record:
        record['participantFlow'] = participant_flow.validate(record)
    return record


def scale(unit):
    """Use only known physical units or exact custom names. No FX or inferred estimands."""
    dimension, factor = {}, Fraction(1)
    if not re.fullmatch(r'[^*/^\s]+(?:\^-?[1-6])?(?:[*/][^*/^\s]+(?:\^-?[1-6])?)*', unit):
        return {'literal:' + unit: 1}, factor
    sign = 1
    for token in re.split(r'([*/])', unit):
        if token in ('*', '/'):
            sign = -1 if token == '/' else 1
            continue
        base, _, power = token.partition('^')
        label, multiplier = UNITS.get(base, ('literal:' + base, 1))
        power = int(power or '1') * sign
        if label:
            dimension[label] = dimension.get(label, 0) + power
        factor *= Fraction(multiplier) ** power
    return {key: value for key, value in dimension.items() if value}, factor


def interval(record):
    value, step = numerical(record['literal'])
    radius = step / 2 if record.get('rounding') == 'nearest' else Fraction(0)
    dimensions, factor = scale(record['unit'])
    return value * factor, (value - radius) * factor, (value + radius) * factor, dimensions


def overlap(left, right):
    return max(left[1], right[1]) <= min(left[2], right[2])


def scope_statements(facts, check, left, right):
    """Substitute only whole, explicitly defined scope aliases from independent evidence."""
    a, b = left['_statement'], right['_statement']
    aliases = check.get('scopeAliases', {})
    keys(aliases, SCOPE_FIELDS, (), 'CROSS_FILE_SCOPE_ALIAS')
    for field, def_id in sorted(aliases.items()):
        require(isinstance(def_id, str) and def_id, 'CROSS_FILE_SCOPE_ALIAS', 'Use a fact ID for each scope definition.')
        definition = facts.get(def_id)
        first = compact(left.get('anchors', {}).get(field, ''))
        second = compact(right.get('anchors', {}).get(field, ''))
        # No equivalence by co-occurrence or a definition quoted by the presentation under test.
        if (field not in left.get('identity', {}) or not a or not b or not first or not second or first == second or a.count(first) != 1
                or b.count(second) != 1 or not definition or definition['kind'] != 'definition'
                or not definition.get('_statement') or definition['sourceSha256'] == right['sourceSha256']
                or definition['sourceRole'] == 'superseded'):
            return None, None, False
        declared = definition['_statement'].rstrip('.。')
        meanings = {x + verb + y
                    for x, y in ((first, second), (second, first))
                    for verb in (' means ', ' is defined as ', ' refers to ', '即', '指')}
        if declared not in meanings:
            return None, None, False
        marker = f'⟪{field}⟫'
        a, b = a.replace(first, marker, 1), b.replace(second, marker, 1)
    return a, b, True


def compare(facts, check):
    allowed = ('id', 'left', 'right', 'intent', 'equivalence', 'scopeAliases')
    keys(check, allowed, ('id', 'left', 'right'), 'CROSS_FILE_COMPARISON')
    left, right = facts[check['left']], facts[check['right']]
    require(left['id'] != right['id'], 'CROSS_FILE_COMPARISON', 'Compare distinct anchored facts.')
    intent = check.get('intent', 'must-match')
    require(intent in ('must-match', 'contrast', 'source-consistency'), 'CROSS_FILE_COMPARISON',
            'Choose must-match, contrast or source-consistency.')
    priority_review = 'P1' if intent == 'contrast' else 'P0'
    first, second = left.get('identity', {}), right.get('identity', {})
    scope = sorted((first.keys() | second.keys()) & SCOPE_FIELDS)
    result = {'id': check['id'], 'left': left['id'], 'right': right['id'], 'intent': intent,
              'locations': [left.get('at'), right.get('at')]}

    def report(status, reason, priority=None, **details):
        out = {**result, 'status': status, 'reason': reason, 'priority': priority, **details}
        if status != 'different-values':
            decision = 'EQUIVALENT' if status in VERIFIED else 'CONFLICT' if status == 'conflict' else 'NEEDS_REVIEW'
            evidence = 'SOURCE_CONFLICT' if status == 'source-conflict' else (
                'UNRESOLVED' if decision == 'NEEDS_REVIEW' else 'ANCHORED')
            out.update(decision=decision, evidenceStatus=evidence, scopeDimensions=scope)
        return out

    if any(f.get('status') == 'not-provided' for f in (left, right)):
        return report('unverified', 'Missing source evidence; compare after obtaining it.', priority_review)
    if intent == 'source-consistency':
        positions = [{k: v for k, v in fact['at'].items() if k != 'source'} for fact in (left, right)]
        require(left['sourceSha256'] != right['sourceSha256'] or positions[0] != positions[1],
                'CROSS_FILE_COMPARISON', 'Compare distinct evidence locations for source consistency.')
    if left['kind'] != right['kind']:
        if intent == 'source-consistency':
            return report('unverified', 'Evidence locations report different kinds of information.', 'P0')
        return report('conflict', 'Different kinds of scientific information.', 'P0')
    kind = left['kind']
    missing = sorted(first.keys() ^ second.keys())
    if missing:
        return report('unverified', 'A comparison identity is unspecified on one side.', priority_review, fields=missing)
    unresolved = [field for field in scope if any(compact(values[field]).casefold() in
                  ('unknown', 'unspecified', 'not-provided') for values in (first, second))]
    if unresolved:
        return report('unverified', 'The source does not establish the declared scope.', priority_review, fields=unresolved)
    different = {k: [first[k], second[k]] for k in first if first[k] != second[k]}
    if different:
        if intent == 'source-consistency':
            if different.keys() == {'sampleCount'} and {'sampleStage', 'sampleUnit'} <= first.keys():
                return report('source-conflict', 'Sources report different counts for the same mapped sample stage and unit.',
                              'P0', identityDifferences=different)
            return report('unverified', 'Sources have different comparison identities. Reconcile their scope first.',
                          'P0', identityDifferences=different)
        return report('different-context' if intent == 'contrast' else 'conflict',
                      'Different comparison identity; do not compare as the same estimate or term.',
                      'P1' if intent == 'contrast' else 'P0', identityDifferences=different)
    if first.get('intervalKind') == 'unknown':
        return report('unverified', 'The interval interpretation is unknown.', priority_review)
    a_statement, b_statement, aliases_ok = scope_statements(facts, check, left, right)
    if not aliases_ok:
        return report('unverified', 'A proposed scope alias lacks a matching source definition or a unique local anchor.',
                      priority_review, scopeReason='SCOPE_ALIAS_UNVERIFIED')
    a_key = statement_key(a_statement)
    same_statement = bool(a_key and a_key == statement_key(b_statement))

    def quantity_scope_unresolved():
        if left['quote'] == right['quote'] and not same_statement:
            return True

        def hints(text):
            return {compact(match.group().casefold()) for match in QUANTITY_SCOPE_HINTS.finditer(text)}

        return hints(a_statement or left['quote']) != hints(b_statement or right['quote'])

    def matched_quantity(status, reason, **details):
        if quantity_scope_unresolved():
            return report('unverified', 'Located quantity statements contain different possible scope qualifiers.',
                          priority_review, scopeReason='QUANTITY_SCOPE_UNRESOLVED')
        return report(status, reason, **details)

    if kind == 'quantity':
        hold = participant_flow.comparable(left, right)
        if hold:
            code, reason = hold
            return report('unverified', reason, priority_review, scopeReason=code)
        a, b = interval(left), interval(right)
        if a[3] != b[3]:
            if intent == 'source-consistency':
                return report('unverified', 'The source units are not comparable.', 'P0')
            return report('conflict' if intent == 'must-match' else 'different-context', 'Units are incompatible.', 'P0' if intent == 'must-match' else 'P1')
        if a[0] == b[0]:
            if left['unit'] != right['unit']:
                return matched_quantity('verified-equivalent', 'Known exact unit conversion.', distinction='unit-conversion')
            return matched_quantity('exact', 'Same normalized quantity and comparison identity.')
        if overlap(a, b):
            return matched_quantity('compatible-with-rounding', 'Explicit nearest-rounding intervals overlap; the unrounded statistic is not independently known.',
                                    distinction='rounding')
        if intent == 'contrast':
            return report('different-values', 'Comparable quantities intentionally differ; the comparison does not establish significance.')
        if intent == 'source-consistency':
            if quantity_scope_unresolved():
                return report('unverified', 'Scope may differ between the quantity sources.', 'P0',
                              scopeReason='QUANTITY_SCOPE_UNRESOLVED')
            return report('source-conflict', 'Sources report incompatible values under the mapped scope and unit.', 'P0')
        return report('conflict', 'Values differ beyond the declared rounding allowance.', 'P0', distinction='numeric-mismatch')

    if kind == 'inference' and left['classification'] != right['classification']:
        return report('conflict', 'Inference category changed between the sources.', 'P0',
                      inference=[left['classification'], right['classification']])
    if kind in STATEMENT_KINDS and (left['literal'] == right['literal'] or check.get('scopeAliases')):
        if not same_statement or DEPENDENT_SCOPE.search(a_statement):
            return report('unverified', 'A shared phrase or proposed alias does not establish the same complete scoped statement.',
                          priority_review, scopeReason='CLAIM_SCOPE_UNRESOLVED')
        if check.get('scopeAliases'):
            return report('verified-equivalent', 'The located statements match after source-defined scope alias substitution.',
                          scopeAliasLocations={key: facts[value]['at'] for key, value in check['scopeAliases'].items()})
    if kind == 'inference' and left['literal'] != right['literal']:
        return report('same-inference-class', 'The mapped inference category matches. Verify the interpretation of the paraphrase.', 'P1',
                      inference=left['classification'])
    if kind == 'formula':
        if formula(left['literal']) != formula(right['literal']):
            return report('conflict', 'Formula transcription differs in symbols, signs or order; equivalence requires source review.', 'P0')
        return report('exact', 'Formula transcription matches, including script notation; algebraic equivalence was not inferred.')
    if left['literal'] == right['literal']:
        return report('exact', 'Source literals match under the declared identity.')
    if kind == 'term' and 'equivalence' in check:
        review = check['equivalence']
        keys(review, ('definitions', 'reviewer', 'rationale'), ('definitions', 'reviewer', 'rationale'), 'CROSS_FILE_DEFINITION')
        definitions = [facts[key] for key in review['definitions']]
        require(compact(review['reviewer']) and compact(review['rationale']) and len(definitions) == 2
                and {d.get('defines') for d in definitions} == {left['id'], right['id']}
                and all(d['kind'] == 'definition' and d.get('at') and facts[d['defines']]['literal'] in d['quote']
                        for d in definitions), 'CROSS_FILE_DEFINITION',
                'Verify a definition for each term in the sources, with a rationale.')
        return report('verified-equivalent', 'Different terms have source definitions linked by a substantive review.',
                      definitionLocations=[d['at'] for d in definitions], review=review)
    if kind in ('design', 'parameter') and intent == 'must-match' and not scope:
        return report('conflict', 'Different explicit design or parameter declarations.', 'P0')
    return report('unverified', 'Different wording requires source definitions or a substantive paraphrase check.',
                  priority_review)


def combine_dims(a, b, subtract=False):
    dims = a.copy()
    for unit, exponent in b.items():
        dims[unit] = dims.get(unit, 0) + (-exponent if subtract else exponent)
    return {unit: exponent for unit, exponent in dims.items() if exponent}


def calculate(facts, spec):
    names = ('id', 'operation', 'inputs', 'expected', 'basis', 'basisAnchor')
    keys(spec, (*names, 'identityPolicy'), names, 'CROSS_FILE_CALCULATION')
    basis, anchor = spec['basis'], compact(spec['basisAnchor'])
    require(basis in ('reported-inputs', 'illustrative-example') and anchor, 'CROSS_FILE_CALCULATION',
            'Distinguish a published derivation from an example; provide the result label.')
    values, expected = [facts[i] for i in spec['inputs']], facts[spec['expected']]
    require(len(values) == 2 and all(f['kind'] == 'quantity' and f.get('at') for f in [*values, expected])
            and expected['id'] not in spec['inputs'] and anchor in expected['quote'],
            'CROSS_FILE_CALCULATION', 'Use two source-bound inputs, a distinct result and its source label.')
    if basis == 'illustrative-example':
        require(re.search(r'(?i)\bexample\b|illustrat|示例|举例', anchor), 'CROSS_FILE_CALCULATION',
                'The result must explicitly be described as an example.')
    a, b, target = *(interval(x) for x in values), interval(expected)
    operation = spec['operation']
    same_dimension = a[3] == b[3]
    out = {'id': spec['id'], 'basis': basis, 'operation': operation, 'inputs': spec['inputs'],
           'expected': expected['id'], 'locations': [x['at'] for x in [*values, expected]],
           'validationLevel': 'independent-arithmetic-from-provided-values'}

    def fail(reason):
        return {**out, 'status': 'conflict', 'priority': 'P0', 'reason': reason}

    scope = SCOPE_FIELDS | {'model'}
    if operation in ('sum', 'difference'):
        scope |= {'metric', 'scale'}
    if 'identityPolicy' in spec:
        rule = spec['identityPolicy']
        keys(rule, ('vary', 'rationale'), ('vary', 'rationale'), 'CROSS_FILE_CALCULATION')
        require(isinstance(rule['vary'], list) and rule['vary'] and set(rule['vary']) <= scope
                and compact(rule['rationale']), 'CROSS_FILE_CALCULATION', 'Document any intended differences in calculation scope.')
        scope -= set(rule['vary'])
        out['identityPolicy'] = rule
    differences = sorted(field for field in scope if len({x.get('identity', {}).get(field) for x in [*values, expected]}) > 1)
    if differences:
        return fail('Calculation inputs and result have different or incomplete identities: ' + ', '.join(differences) + '.')

    if operation in ('sum', 'difference'):
        if not same_dimension:
            return fail('Inputs have incompatible units.')
        dims = a[3]
        result = (a[0] + b[0], a[1] + b[1], a[2] + b[2]) if operation == 'sum' else (
            a[0] - b[0], a[1] - b[2], a[2] - b[1])
        if operation == 'difference' and all(x['unit'] in ('%', 'percent') for x in values):
            dims = {'percentage-point': 1}
            result = tuple(value * 100 for value in result)
    elif operation == 'product':
        endpoints = [x * y for x in a[1:3] for y in b[1:3]]
        result, dims = (a[0] * b[0], min(endpoints), max(endpoints)), combine_dims(a[3], b[3])
    elif operation in ('ratio', 'percent'):
        if b[1] <= 0 <= b[2]:
            return fail('Denominator could be zero.')
        if operation == 'percent' and (not same_dimension or expected['unit'] not in ('%', 'percent')):
            return fail('A proportion needs comparable units and an explicitly percent result.')
        endpoints = [x / y for x in a[1:3] for y in b[1:3]]
        result, dims = (a[0] / b[0], min(endpoints), max(endpoints)), combine_dims(a[3], b[3], subtract=True)
    else:
        require(False, 'CROSS_FILE_CALCULATION', 'Use sum, difference, product, ratio or percent.')
    if dims != target[3]:
        return fail('Result units do not follow from the input units and operation.')
    if not overlap(result, target):
        return fail('Independent arithmetic differs beyond the declared rounding allowance.')
    _, factor = scale(expected['unit'])
    return {**out, 'status': 'exact' if result[0] == target[0] else 'compatible-with-rounding',
            'priority': None, 'computed': [str(n / factor) for n in result], 'unit': expected['unit']}


def evaluate(path, output=None, subject=None):
    path = local_file(path)
    manifest_hash = sha(path)
    spec = read(path)
    keys(spec, ('schema', 'sources', 'facts', 'comparisons', 'calculations'), ('schema', 'sources', 'facts', 'comparisons'),
         'CROSS_FILE_MANIFEST')
    require(spec['schema'] == SCHEMA, 'CROSS_FILE_MANIFEST', 'Unsupported source comparison schema.')

    def index(items, build, label):
        require(isinstance(items, list), 'CROSS_FILE_MANIFEST', f'Expected a list of {label}.')
        result = {}
        for item in items:
            identity = item.get('id')
            require(isinstance(identity, str) and identity and identity not in result, 'CROSS_FILE_ID',
                    f'Missing or duplicate ID in {label}: {identity}.')
            result[identity] = build(item)
        return result

    sources = index(spec['sources'], lambda s: Source(path.parent, s), 'sources')
    facts = index(spec['facts'], lambda f: fact_record(sources, f), 'facts')
    comparisons = index(spec['comparisons'], lambda c: compare(facts, c), 'comparisons')
    participant_flow.withhold_disputed_counts(facts, comparisons)
    calculations = index(spec.get('calculations', []), lambda c: calculate(facts, c), 'calculations')
    require(sources and facts and (comparisons or calculations), 'CROSS_FILE_MANIFEST', 'Provide source-bound facts and checks.')
    require(sha(path) == manifest_hash and all(sha(src.path) == src.sha256 for src in sources.values()),
            'CROSS_FILE_SOURCE_CHANGED', 'An input changed during source review.')
    if subject is not None:
        subject = local_file(subject)
        subject_hash = sha(subject)
        links = [[facts[c['left']], facts[c['right']]] for c in comparisons.values()]
        links.extend([facts[key] for key in [*c['inputs'], c['expected']]] for c in calculations.values())
        require(any(any(f.get('sourceSha256') == subject_hash for f in link)
                    and any(f.get('sourceSha256') and f['sourceSha256'] != subject_hash and f['sourceRole'] != 'superseded'
                            for f in link) for link in links), 'CROSS_FILE_SUBJECT',
                'Link at least one fact in this exact PPTX revision directly to independent source evidence.')

    items = list(comparisons.values()) + list(calculations.values())
    report = {'schema': SCHEMA, 'manifestSha256': manifest_hash,
              'status': 'blocked' if any(i['priority'] == 'P0' for i in items) else 'checked',
              'sources': [src.summary() for src in sources.values()],
              'facts': [{k: v for k, v in fact.items() if k != '_statement'} for fact in facts.values()],
              'comparisons': list(comparisons.values()), 'calculations': list(calculations.values()),
              'scope': 'File consistency and declared arithmetic. Coverage, definitions and scientific interpretation require source review; model fitting was not reproduced.'}
    if output is not None:
        output = Path(output).resolve()
        require(not output.exists(), 'CROSS_FILE_OUTPUT', 'Write the report to a new path.')
        write(output, report)
    return report
