"""Synthetic engineering regressions for the stage-aware cross-file guard."""

from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
from studio_core import cross_file
from studio_core.common import Blocked, WORKSPACE, sha, write


class ParticipantFlow(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix='participant-flow-', dir=WORKSPACE)
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name)
        self.sources = []
        self.facts = []

    def fact(self, id_, text, count, *, quote=None, noun='participants', subgroup=None,
             stage=None, wording=None, group='both arms', time='allocation',
             analysis='not-applicable', flow_anchors=None, role='paper', **overrides):
        path = self.path / f'{id_}.txt'
        path.write_text(text, encoding='utf-8')
        self.sources.append({'id': id_, 'role': role, 'path': path.name, 'sha256': sha(path)})
        identity = {'metric': 'participant denominator', 'population': 'trial', 'estimand': 'count', 'scale': 'count'}
        anchors = dict.fromkeys(identity, noun)
        if subgroup:
            identity['subgroup'] = anchors['subgroup'] = subgroup
        record = {'id': id_, 'kind': 'quantity', 'at': {'source': id_, 'line': 1},
                  'quote': quote or text, 'literal': str(count), 'unit': 'count', 'unitAnchor': noun,
                  'identity': identity, 'anchors': anchors}
        if stage is not None:
            record['participantFlow'] = {
                'study_id': 'trial-1', 'population': 'trial', 'stage': stage, 'count': count,
                'reported_stage': wording, 'group': group, 'timepoint': time, 'analysis_set': analysis,
                'anchors': flow_anchors if flow_anchors is not None else {'group': group, 'timepoint': time},
                **overrides,
            }
        self.facts.append(record)
        return record

    def exact(self, id_, count, *, wording='randomized', **options):
        text = f'At allocation in both arms, {count} participants were {wording}.'
        return self.fact(id_, text, count, stage='randomized', wording=wording, **options)

    def evaluate(self, comparisons=None):
        manifest = self.path / 'map.json'
        write(manifest, {'schema': cross_file.SCHEMA, 'sources': self.sources, 'facts': self.facts,
                         'comparisons': comparisons or [{'id': 'x', 'left': 'paper', 'right': 'slide'}]})
        return cross_file.evaluate(manifest)

    def verdict(self, decision, priority):
        result = self.evaluate()
        row = result['comparisons'][0]
        self.assertEqual((row['decision'], row['priority']), (decision, priority), row)
        self.assertEqual(result['status'], 'blocked' if priority == 'P0' else 'checked')
        return result

    def test_same_number_with_different_legacy_stages_is_held(self):
        self.fact('paper', 'Of the 48 eligible participants, 26 returned a survey.', 48,
                  quote='48 eligible participants')
        self.fact('slide', 'The number of randomized participants was 48.', 48)
        self.verdict('NEEDS_REVIEW', 'P0')

    def test_removed_stage_is_held(self):
        self.fact('paper', '48 participants were randomized.', 48)
        self.fact('slide', 'The sample consisted of 48 participants.', 48)
        self.verdict('NEEDS_REVIEW', 'P0')

    def test_counts_at_different_completion_times_do_not_match(self):
        self.fact('paper', '48 participants completed week 4 follow-up.', 48)
        self.fact('slide', '48 participants completed week 12 follow-up.', 48)
        self.verdict('NEEDS_REVIEW', 'P0')

    def test_same_legacy_clause_and_canonical_randomization_paraphrase(self):
        self.fact('paper', '48 participants were randomized.', 48)
        self.fact('slide', '48 participants were randomly assigned.', 48)
        self.verdict('EQUIVALENT', None)

    def test_same_legacy_stage_different_total_with_same_clause_conflicts(self):
        self.fact('paper', '56 participants were randomized.', 56)
        self.fact('slide', '48 participants were randomly assigned.', 48)
        self.verdict('CONFLICT', 'P0')

    def test_legacy_group_context_is_not_removed(self):
        self.fact('paper', '48 participants were randomized in the younger subgroup.', 48)
        self.fact('slide', '48 participants were randomized across both arms.', 48)
        self.verdict('NEEDS_REVIEW', 'P0')

    def test_legacy_group_in_leading_clause_is_not_removed(self):
        self.fact('paper', 'In the treatment arm, 48 participants were randomized.', 48)
        self.fact('slide', 'In the control arm, 48 participants were randomized.', 48)
        self.verdict('NEEDS_REVIEW', 'P0')

    def test_legacy_analyzed_without_a_set_needs_review(self):
        self.fact('paper', '48 participants were analyzed.', 48)
        self.fact('slide', '48 participants were analyzed.', 48)
        self.verdict('NEEDS_REVIEW', 'P0')

    def test_non_flow_count_and_nonparticipant_unit_preserve_behavior(self):
        self.fact('paper', '12 trials were randomized.', 12, noun='trials')
        self.fact('slide', '12 trials were randomized.', 12, noun='trials')
        self.verdict('EQUIVALENT', None)

    def test_legacy_analysis_label_cannot_switch_sets(self):
        self.fact('paper', '24 participants were analyzed in the mITT set.', 24)
        self.fact('slide', '24 participants were analyzed in the per-protocol set.', 24)
        self.verdict('NEEDS_REVIEW', 'P0')

    def test_mapped_same_study_stage_scope_count(self):
        self.exact('paper', 48)
        self.exact('slide', 48, wording='randomly allocated', role='current-deck')
        result = self.verdict('EQUIVALENT', None)
        flow = result['facts'][0]['participantFlow']
        self.assertEqual(flow['source_locator'],
                         {'source': 'paper', 'line': 1, 'sha256': self.sources[0]['sha256']})
        self.assertEqual(flow['evidence'], 'confirmed')

    def test_mapped_exact_same_stage_count_conflict(self):
        self.exact('paper', 56)
        self.exact('slide', 48, role='current-deck')
        self.verdict('CONFLICT', 'P0')

    def test_mapped_missing_timepoint_is_not_auto_accepted(self):
        self.exact('paper', 48)
        self.exact('slide', 48, time='unknown', flow_anchors={'group': 'both arms'})
        self.verdict('NEEDS_REVIEW', 'P0')

    def test_stage_named_from_other_numeric_role_does_not_confirm(self):
        self.fact('paper', 'At allocation in both arms, randomized participants came from 48 centers.',
                  48, stage='randomized', wording='randomized')
        self.exact('slide', 48)
        self.verdict('NEEDS_REVIEW', 'P0')

    def test_two_stages_in_one_clause_do_not_confirm(self):
        self.fact('paper', 'At allocation in both arms, 48 participants were randomized and 32 analyzed.',
                  48, stage='analyzed', wording='analyzed', analysis='reported-primary',
                  flow_anchors={'group': 'both arms', 'timepoint': 'allocation', 'analysis_set': 'analyzed'})
        self.exact('slide', 48)
        self.verdict('NEEDS_REVIEW', 'P0')

    def test_planned_or_approximate_count_is_held(self):
        self.fact('paper', 'At allocation in both arms, 48 participants were planned to be randomized.',
                  48, stage='randomized', wording='randomized')
        self.exact('slide', 48)
        self.verdict('NEEDS_REVIEW', 'P0')

    def test_declared_count_must_equal_source_integer(self):
        record = self.exact('paper', 48)
        record['participantFlow']['count'] = 56
        self.exact('slide', 56)
        with self.assertRaises(Blocked) as caught:
            self.evaluate()
        self.assertEqual(caught.exception.code, 'CROSS_FILE_PARTICIPANT_FLOW')

    def test_author_wording_and_stage_relation_do_not_supply_another_count(self):
        self.fact('paper', 'At allocation in both arms, 48 participants formed the launch cohort.', 48,
                  stage='unknown', wording='launch cohort',
                  relations=[{'stage': 'randomized', 'relation': 'subset-of', 'anchor': 'launch cohort'}])
        self.exact('slide', 48)
        result = self.verdict('NEEDS_REVIEW', 'P0')
        self.assertEqual(result['facts'][0]['participantFlow']['reported_stage'], 'launch cohort')

    def test_reported_analysis_set_name_is_retained(self):
        for id_ in ('paper', 'slide'):
            self.fact(id_, 'At endpoint in both arms, 48 participants were analyzed in the Safety set.', 48,
                      stage='analyzed', wording='analyzed', time='endpoint', analysis='safety-set',
                      flow_anchors={'group': 'both arms', 'timepoint': 'endpoint', 'analysis_set': 'Safety set'})
        result = self.verdict('EQUIVALENT', None)
        self.assertEqual(result['facts'][0]['participantFlow']['analysis_kind'], 'reported')

    def test_mitt_cannot_be_declared_itt(self):
        for id_, label in (('paper', 'mITT'), ('slide', 'ITT')):
            self.fact(id_, f'At endpoint in both arms, 48 participants were analyzed in the {label} set.', 48,
                      stage='analyzed', wording='analyzed', time='endpoint', analysis='itt:primary',
                      flow_anchors={'group': 'both arms', 'timepoint': 'endpoint', 'analysis_set': label})
        self.verdict('NEEDS_REVIEW', 'P0')

    def test_distinct_reported_analysis_sets_are_held(self):
        for id_, name, label in (('paper', 'modified_itt:primary', 'mITT'), ('slide', 'per_protocol:primary', 'PP')):
            self.fact(id_, f'At endpoint in both arms, 48 participants were analyzed in the {label} set.', 48,
                      stage='analyzed', wording='analyzed', time='endpoint', analysis=name,
                      flow_anchors={'group': 'both arms', 'timepoint': 'endpoint', 'analysis_set': label})
        self.verdict('NEEDS_REVIEW', 'P0')

    def test_mapped_source_conflict_also_blocks_linked_presentation(self):
        self.exact('paper', 48)
        self.exact('figure', 46)
        self.exact('slide', 48, role='current-deck')
        result = self.evaluate([
            {'id': 'figure-v-prose', 'left': 'paper', 'right': 'figure', 'intent': 'source-consistency'},
            {'id': 'target', 'left': 'paper', 'right': 'slide'},
        ])
        self.assertEqual(result['status'], 'blocked')
        self.assertEqual([(r['decision'], r['evidenceStatus'], r['priority']) for r in result['comparisons']],
                         [('NEEDS_REVIEW', 'SOURCE_CONFLICT', 'P0')] * 2)
        self.assertEqual(result['comparisons'][1]['sourceConflictChecks'], ['figure-v-prose'])

    def test_mapped_different_study_does_not_establish_conflict(self):
        self.exact('paper', 56)
        self.exact('slide', 48, study_id='another-study')
        self.verdict('NEEDS_REVIEW', 'P0')


if __name__ == '__main__':
    unittest.main()
