"""Source-anchored regressions for the comparison gate. All fixtures are synthetic."""

import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
from studio_core import cross_file
from studio_core.common import WORKSPACE, Blocked, sha, write


class ClaimScopeGuard(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix='claim-scope-', dir=WORKSPACE)
        self.addCleanup(self.temp.cleanup)
        self.folder = Path(self.temp.name)

    def result(self, paper, slide, *, left=None, right=None, literal='worked as intended', quote=None,
               kind='claim', check=None, definition=None, definition_side='paper', quantity=None):
        sources, facts = [], []
        for i, (id_, text, fields) in enumerate((('paper', paper, left or {}), ('slide', slide, right or {}))):
            path = self.folder / f'{id_}.txt'
            lines = [text, definition] if definition and id_ == definition_side else [text]
            path.write_text('\n'.join(lines), encoding='utf-8')
            sources.append({'id': id_, 'role': id_, 'path': path.name, 'sha256': sha(path)})
            if not text:
                facts.append({'id': id_, 'kind': kind, 'status': 'not-provided', 'reason': 'No local source for the claim.'})
                continue
            fact = {'id': id_, 'kind': kind, 'literal': literal[i] if isinstance(literal, tuple) else literal,
                    'at': {'source': id_, 'line': 1}, 'quote': quote or text,
                    'identity': {k: v[0] for k, v in fields.items()}, 'anchors': {k: v[1] for k, v in fields.items()}}
            if kind == 'inference':
                fact['classification'] = 'descriptive'
            if quantity:
                fact.update(quantity)
            facts.append(fact)
        if definition:
            phrase = definition[definition.find('"')+1:definition.rfind('"')] if '"' in definition else definition
            facts.append({'id': 'definition', 'kind': 'definition', 'at': {'source': definition_side, 'line': 2},
                          'quote': phrase, 'literal': phrase})
        comparison = {'id': 'check', 'left': 'paper', 'right': 'slide', **(check or {})}
        manifest = self.folder / 'map.json'
        write(manifest, {'schema': cross_file.SCHEMA, 'sources': sources, 'facts': facts, 'comparisons': [comparison]})
        report = cross_file.evaluate(manifest)
        row = report['comparisons'][0]
        self.assertEqual(report['status'], 'blocked' if row['priority'] == 'P0' else 'checked')
        return row

    def verdict(self, row, decision, priority=None):
        self.assertEqual((row['decision'], row['priority']), (decision, priority), row)

    def test_full_quoted_context_prevents_accepting_shared_outcome(self):
        row = self.result('Only the sampled lathes worked as intended.', 'All equipment worked as intended.',
                          kind='inference')
        self.verdict(row, 'NEEDS_REVIEW', 'P0')
        self.assertEqual(row['scopeReason'], 'CLAIM_SCOPE_UNRESOLVED')

    def test_identically_clipped_quotes_still_use_located_context(self):
        row = self.result('Only the service group worked as intended.', 'The whole fleet worked as intended.',
                          quote='worked as intended', kind='inference')
        self.verdict(row, 'NEEDS_REVIEW', 'P0')

    def test_adults_only_cannot_become_every_participant(self):
        row = self.result('Adults aged 18 or older worked as intended.', 'All participants worked as intended.',
                          left={'population': ('adults-only', 'Adults aged 18 or older'),
                                'inclusion': ('18+', '18 or older')},
                          right={'population': ('full cohort', 'All participants'),
                                 'inclusion': ('no age restriction', 'All participants')})
        self.verdict(row, 'CONFLICT', 'P0')
        self.assertEqual(set(row['identityDifferences']), {'population', 'inclusion'})

    def test_scope_identity_conflicts(self):
        cases = (
            ('subgroup', 'Highland plots', 'All plots'),
            ('quantifier', 'Only part of the vehicles', 'All vehicles'),
            ('exclusion', 'Excluding broken sensors', 'Including broken sensors'),
            ('time', '2017–2020', '2017–2024'),
            ('comparison', 'A versus B', 'B versus A'),
            ('outcome', 'Battery lifetime', 'Peak charge'),
        )
        for field, a, b in cases:
            with self.subTest(field=field):
                row = self.result(f'{a} worked as intended.', f'{b} worked as intended.',
                                  left={field: (a, a)}, right={field: (b, b)})
                self.verdict(row, 'CONFLICT', 'P0')
                self.assertIn(field, row['identityDifferences'])

    def test_same_count_with_different_units_conflicts(self):
        row = self.result('42 devices worked as intended.', '42 runs worked as intended.',
                          left={'sampleCount': ('42', '42'), 'sampleUnit': ('devices', 'devices')},
                          right={'sampleCount': ('42', '42'), 'sampleUnit': ('runs', 'runs')})
        self.verdict(row, 'CONFLICT', 'P0')
        self.assertEqual(row['identityDifferences'], {'sampleUnit': ['devices', 'runs']})

    def test_sample_count_uses_exact_anchor(self):
        with self.assertRaises(Blocked) as caught:
            self.result('110 devices worked as intended.', '10 devices worked as intended.',
                        left={'sampleCount': ('10', '10'), 'sampleUnit': ('devices', 'devices')},
                        right={'sampleCount': ('10', '10'), 'sampleUnit': ('devices', 'devices')})
        self.assertEqual(caught.exception.code, 'CROSS_FILE_SCOPE_COUNT')

    def test_small_word_is_not_a_count_inside_a_compound_number(self):
        with self.assertRaises(Blocked) as caught:
            self.result('Twenty one probes worked as intended.', 'One probe worked as intended.',
                        left={'sampleCount': ('1', 'one'), 'sampleUnit': ('probe', 'probes')},
                        right={'sampleCount': ('1', 'One'), 'sampleUnit': ('probe', 'probe')})
        self.assertEqual(caught.exception.code, 'CROSS_FILE_SCOPE_COUNT')

    def test_explicit_sample_count_change_conflicts(self):
        row = self.result('16 analyzable devices worked as intended.', '19 analyzable devices worked as intended.',
                          left={'sampleCount': ('16', '16'), 'sampleUnit': ('devices', 'devices')},
                          right={'sampleCount': ('19', '19'), 'sampleUnit': ('devices', 'devices')})
        self.verdict(row, 'CONFLICT', 'P0')
        self.assertIn('sampleCount', row['identityDifferences'])

    def test_missing_or_ambiguous_scope_gets_review(self):
        self.verdict(self.result('Island sites worked as intended.', 'The equipment worked as intended.',
                                 left={'subgroup': ('island', 'Island sites')}), 'NEEDS_REVIEW', 'P0')
        self.verdict(self.result('All of these worked as intended.', 'All of these worked as intended.'),
                     'NEEDS_REVIEW', 'P0')
        self.verdict(self.result('The pumps worked as intended.', ''),
                     'NEEDS_REVIEW', 'P0')

    def test_different_design_wording_is_not_a_scoped_fact_conflict_by_itself(self):
        row = self.result('Lakeside stations were eligible.', 'Eligibility applied to lakeside stations.',
                          left={'population': ('lakeside', 'Lakeside stations')},
                          right={'population': ('lakeside', 'lakeside stations')},
                          literal=('were eligible', 'Eligibility applied'), kind='design')
        self.verdict(row, 'NEEDS_REVIEW', 'P0')

    def test_complete_verbatim_statement_needs_no_unrelated_fields(self):
        statement = 'Only shielded probes worked as intended.'
        row = self.result(statement, statement)
        self.verdict(row, 'EQUIVALENT')
        self.assertFalse(row['scopeDimensions'])

    def test_repeated_local_quote_is_not_a_unique_scope_anchor(self):
        statement = 'The pumps worked as intended.'
        row = self.result(statement + ' ' + statement, statement, quote=statement)
        self.verdict(row, 'NEEDS_REVIEW', 'P0')

    def alias(self, definition, side='paper'):
        return self.result('Working-age volunteers worked as intended.',
                           'Adults aged 18 to 64 worked as intended.',
                           left={'population': ('18–64', 'Working-age volunteers')},
                           right={'population': ('18–64', 'Adults aged 18 to 64')},
                           check={'scopeAliases': {'population': 'definition'}},
                           definition=definition, definition_side=side)

    def test_valid_synonym_with_independent_explicit_definition(self):
        row = self.alias('Working-age volunteers means Adults aged 18 to 64.')
        self.verdict(row, 'EQUIVALENT')
        self.assertEqual(row['scopeAliasLocations']['population'], {'source': 'paper', 'line': 2})

    def test_mentions_and_self_definitions_are_not_alias_evidence(self):
        for definition, side in (
            ('Working-age volunteers is not defined as Adults aged 18 to 64.', 'paper'),
            ('The proposed phrase "Working-age volunteers means Adults aged 18 to 64" was rejected.', 'paper'),
            ('Working-age volunteers means Adults aged 18 to 64.', 'slide'),
        ):
            with self.subTest(definition=definition, side=side):
                row = self.alias(definition, side)
                self.verdict(row, 'NEEDS_REVIEW', 'P0')
                self.assertEqual(row['scopeReason'], 'SCOPE_ALIAS_UNVERIFIED')

    def test_scope_hint_cannot_turn_equal_quantities_into_an_unqualified_pass(self):
        common = {k: (v, v) for k, v in {'population': 'patients', 'metric': 'recovered',
                                        'estimand': 'count', 'scale': 'n'}.items()}
        fields = {**common, 'scale': ('count', 'patients'), 'estimand': ('count', 'recovered')}
        row = self.result('Only adult patients recovered: 16 patients.', 'Across all patients, 16 patients recovered.',
                          left=fields, right=fields, kind='quantity', literal='16',
                          quantity={'unit': 'count', 'unitAnchor': 'patients'})
        self.verdict(row, 'NEEDS_REVIEW', 'P0')
        self.assertEqual(row['scopeReason'], 'QUANTITY_SCOPE_UNRESOLVED')

    def test_plain_terminal_punctuation_does_not_change_the_quantity_scope(self):
        text = '同批校验设备24台'
        fields = {'population': ('同批设备', '同批'), 'metric': ('设备数', '设备'),
                  'estimand': ('count', '24台'), 'scale': ('count', '台')}
        row = self.result(text, text + '。备注说明数据来源。', quote=text, left=fields, right=fields,
                          kind='quantity', literal='24', quantity={'unit': 'count', 'unitAnchor': '台'})
        self.verdict(row, 'EQUIVALENT')

    def source_count(self, first, second, stage_a, stage_b):
        a = f'{stage_a} had {first} observations.'
        b = f'{stage_b} had {second} observations.'
        return self.result(a, b, kind='design', literal=(first, second),
                           left={'sampleCount': (first, first), 'sampleUnit': ('observations', 'observations'),
                                 'sampleStage': (stage_a, stage_a)},
                           right={'sampleCount': (second, second), 'sampleUnit': ('observations', 'observations'),
                                  'sampleStage': (stage_b, stage_b)},
                           check={'intent': 'source-consistency'})

    def test_source_conflict_stays_unresolved_with_both_counts(self):
        row = self.source_count('seven', 'eight', 'Final validation', 'Final validation')
        self.verdict(row, 'NEEDS_REVIEW', 'P0')
        self.assertEqual(row['evidenceStatus'], 'SOURCE_CONFLICT')
        self.assertEqual(row['identityDifferences'], {'sampleCount': ['7', '8']})

    def test_different_sample_stages_are_not_a_confirmed_source_conflict(self):
        row = self.source_count('36', '29', 'Recruitment', 'Analysis')
        self.verdict(row, 'NEEDS_REVIEW', 'P0')
        self.assertEqual(row['evidenceStatus'], 'UNRESOLVED')
        self.assertEqual(set(row['identityDifferences']), {'sampleCount', 'sampleStage'})


if __name__ == '__main__':
    unittest.main()
