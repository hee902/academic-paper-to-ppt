"""Maintenance comparisons use self-authored source relations, not old papers."""
import copy,sys,unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
from studio_core.common import Blocked
from studio_core.comparison_guard import check_comparisons,pending_comparisons

class ComparisonGuard(unittest.TestCase):
    def data(self,role='within-group-test'):
        self.role=role
        measurement=role=='measurement-procedure'
        quote='The inter-rater agreement in the grading audit was checked independently.' if measurement else 'Within-group pre and post comparisons were evaluated separately.'
        q=dict(id='Q',value=1,unit='test-only',evidenceId='E',semantics={'metric':'grading audit' if measurement else 'within-group test','comparison':'grading procedure' if measurement else 'pre vs post within each group'})
        a={'evidence':[dict(id='E',page=1,kind='text',quote=quote)],'claims':[dict(id='C',quantities=[q])]}
        c=dict(quantityId='Q',role=role,status='source-supported',reason='The self-authored source identifies this test-only relation.',doesNotImply='No between-group treatment inference or real research claim.',
               quantity={k:copy.deepcopy(q[k]) for k in ('value','unit','semantics')},source=dict(evidenceId='E',page=1,quote=quote))
        return a,dict(claims=[dict(id='C',quantityComparisons=[c])])
    def blocked(self,code,a,r):
        with self.assertRaises(Blocked) as e:check_comparisons(a,r)
        self.assertEqual(e.exception.code,code)
    def test_valid_within_group(self):
        a,r=self.data();self.assertEqual(check_comparisons(a,r)[0]['role'],'within-group-test')
    def test_valid_grading_procedure(self):
        a,r=self.data('measurement-procedure');self.assertEqual(len(check_comparisons(a,r)),1)
    def test_within_cannot_borrow_between(self):
        a,r=self.data();a['claims'][0]['quantities'][0]['semantics']['comparison']='between-group treatment vs control';self.blocked('QUANTITY_COMPARISON_CONTRADICTION',a,r)
    def test_agreement_cannot_be_outcome_effect(self):
        a,r=self.data('measurement-procedure');a['claims'][0]['quantities'][0]['semantics']['comparison']='regression association';self.blocked('QUANTITY_COMPARISON_CONTRADICTION',a,r)
    def test_stale_snapshot(self):
        a,r=self.data();a['claims'][0]['quantities'][0]['value']=2;self.blocked('QUANTITY_COMPARISON_REVIEW_STALE',a,r)
    def test_source_page_cannot_change(self):
        a,r=self.data();r['claims'][0]['quantityComparisons'][0]['source']['page']=2;self.blocked('QUANTITY_COMPARISON_SOURCE',a,r)
    def test_unrelated_quote_cannot_approve(self):
        a,r=self.data();r['claims'][0]['quantityComparisons'][0]['source']['quote']='invented source relation';self.blocked('QUANTITY_COMPARISON_SOURCE',a,r)
    def test_missing_per_quantity_review(self):
        a,r=self.data();r['claims'][0]['quantityComparisons']=[];self.blocked('QUANTITY_COMPARISON_REVIEW',a,r)
    def test_pending_is_not_approval(self):
        a,r=self.data();r['claims'][0]['quantityComparisons'][0]['status']='pending';self.blocked('QUANTITY_COMPARISON_REVIEW',a,r)
    def test_unknown_comparison_stops(self):
        a,r=self.data();q=a['claims'][0]['quantities'][0];q['semantics']['comparison']='not-reported';r['claims'][0]['quantityComparisons'][0]['quantity']=copy.deepcopy({k:q[k] for k in ('value','unit','semantics')});self.blocked('QUANTITY_COMPARISON_UNRESOLVED',a,r)
    def test_within_is_not_inapplicable(self):
        a,r=self.data();a['claims'][0]['quantities'][0]['semantics']['comparison']='not-applicable';self.blocked('QUANTITY_COMPARISON_CONTRADICTION',a,r)
    def test_duplicate_approval_rejected(self):
        a,r=self.data();r['claims'][0]['quantityComparisons']*=2;self.blocked('QUANTITY_COMPARISON_REVIEW',a,r)
    def test_legacy_unannotated_quantities_keep_contract(self):
        self.assertEqual(check_comparisons(dict(evidence=[],claims=[dict(id='C',quantities=[dict(value=1,unit='n')])]),dict(claims=[])),[])
    def test_unrelated_statistic_keeps_contract(self):
        a,r=self.data();a['claims'][0]['quantities'][0]['semantics']['metric']='between-group effect';r['claims'][0]['quantityComparisons']=[];self.assertEqual(check_comparisons(a,r),[])
    def test_pending_template_is_not_autoapproved(self):
        a,r=self.data();p=pending_comparisons(a['claims'][0],{'E':a['evidence'][0]});self.assertEqual(p[0]['status'],'pending');self.assertEqual(p[0]['source']['quote'],'')
    def test_malformed_semantics_fails_closed(self):
        a,r=self.data();a['claims'][0]['quantities'][0]['semantics']='not an object';self.blocked('QUANTITY_COMPARISON_FORMAT',a,r)

if __name__=='__main__':unittest.main(verbosity=2)
