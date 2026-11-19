"""Controlled fixtures with no historical-deck calibration or paper IDs."""
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from PIL import Image
from pptx import Presentation
from pptx.util import Inches

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
from studio_core import claim_completeness as gate
from studio_core.common import Blocked, read, sha, write
from studio_core import pipeline


class ClaimCompletenessTest(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.job = Path(temp.name)
        for directory in ('input','A','B','C','D','E','F'):
            (self.job/directory).mkdir()
        self.source = self.job/'input/synthetic.txt'
        self.words = {
            'exp':'Treatment versus sham reduced 8-week scores by 2 points in 120 randomized adults.',
            'reg':'Adjusted rate ratio 0.82 (95% CI 0.65 to 1.03) for exposed versus unexposed.',
            'nma':'Group X versus usual care: g −0.40 (95% CrI −0.65 to −0.15).',
            'sem':'In the observational SEM (n=90), the path coefficient was 0.32; causal effect is not identified.',
        }
        self.paraphrase = 'Group X vs usual care: Hedges g −0.40, 95% credible interval [−0.65, −0.15].'
        self.picture = self.job/'A/source-panel.png'
        Image.new('RGB',(600,300),'white').save(self.picture)
        self.fig = {'assetId':'curve','sha256':sha(self.picture),'minimumWidth':6,
                    'features':['estimate line','both confidence limits','axis and units']}
        records = [{'id':key} for key in self.words] + [{'id':'curve','assetId':'curve'}]
        keys = [r['id'] for r in records]
        self.source.write_text('\n'.join(self.words.values())+'\nThe line and both confidence limits.',encoding='utf-8')
        write(self.job/'A/assets.json',{'curve':{'sha256':self.fig['sha256']}})
        write(self.job/'B/analysis.json',{'evidence':records,'claims':[{'id':k,'evidenceIds':[k]} for k in keys]})
        write(self.job/'B/review.json',{'reviewer':'test','analysisSha256':sha(self.job/'B/analysis.json'),
            'evidence':[{'id':k,'status':'verified','rationale':'fixture'} for k in keys],
            'claims':[{'id':k,'status':'supported','rationale':'fixture'} for k in keys]})
        self.plan = {'slides':[{'id':k,'title':'Study','body':[s],'claimIds':[k]} for k,s in self.words.items()]}
        self.plan['slides'].append({'id':'curve','title':'Model','claimIds':['curve'],'assetId':'curve'})
        self.spec = {'theme':{'slideWidthInches':13.333,'slideHeightInches':7.5},'slides':[
            {'id':k,'objects':[{'id':'text','type':'text','text':s,'x':1,'y':2,'w':8,'h':1}]}
            for k,s in self.words.items()]}
        self.spec['slides'].append({'id':'curve','objects':[{'id':'panel','type':'image',
            **{k:self.fig[k] for k in ('assetId','sha256')},'path':str(self.picture),'x':1,'y':2,'w':8,'h':4}]})
        roles = {'exp':['comparison','sample-support','value-unit'],'reg':['uncertainty','statistical-identity'],
                 'nma':['comparison','uncertainty'],'sem':['sample-support','inference-boundary']}
        self.items = [self.requirement(k,roles[k],[dict(texts=[s],rationale='Source-scoped sentence')])
                      for k,s in self.words.items()]
        self.items[2]['alternatives'].append(dict(texts=[self.paraphrase],rationale='Source-equivalent approved alternative'))
        self.items += [self.requirement('curve',['original-figure','uncertainty'],
                        [dict(figures=[self.fig],rationale='Keep complete line and both bounds')])]
        self.save_plan()
        self.save_contract()

    def requirement(self, key, dims, options):
        return dict(id=key,claimId=key,evidenceIds=[key],sourceLocators=[dict(sourceId='study',location=f'row {key}')],
                    sourceStatus='verified',sourceRationale='Checked fixture source',statement=f'{key} scoped claim',
                    dimensions=dims,alternatives=options)

    def save_plan(self):
        write(self.job/'C/plan.json',self.plan)
        plan_sha = sha(self.job/'C/plan.json')
        write(self.job/'C/review.json',{'planSha256':plan_sha,'reviewer':'test',
            'slides':[{'id':s['id'],'status':'supported','rationale':'fixture'} for s in self.plan['slides']]})
        self.spec['planSha256'] = plan_sha
        write(self.job/'D/deck-spec.json',self.spec)

    def save_contract(self):
        write(self.job/gate.CONTRACT,{'version':gate.VERSION,'sourceReviewer':'test','requirements':self.items,
            'analysisSha256':sha(self.job/'B/analysis.json'),'scienceReviewSha256':sha(self.job/'B/review.json'),
            'sources':{'study':{'file':'input/synthetic.txt','sha256':sha(self.source)}}})
        write(self.job/'run.json',{'sharedScientificCompleteness':{'version':gate.VERSION,
              'contractSha256':sha(self.job/gate.CONTRACT)}})

    def assert_blocked(self, code, action, *args):
        with self.assertRaises(Blocked) as error:
            action(self.job,*args)
        self.assertEqual(error.exception.code,code)

    def test_complete_experiment_regression_network_and_sem(self):
        for stage in ('C','D'):
            report = gate.review_stage(self.job,stage)
            self.assertEqual(len(report['items']),5)
            self.assertEqual(report['missing'],[])

    def test_preapproved_paraphrase_and_layout_independence(self):
        self.plan['slides'][2]['body'] = [self.paraphrase]
        self.spec['slides'][2]['objects'][0].update(id='different-route',text=self.paraphrase,x=.7)
        self.save_plan()
        self.assertEqual(gate.review_stage(self.job,'D')['items'][2]['bindings'][0]['objects'],['different-route'])

    def test_new_equivalent_wording_is_unresolved_not_silently_approved(self):
        self.plan['slides'][2]['body'] = ['The effect of Group X relative to usual care was −0.40 in Hedges g, '
                                         'with a 95% credible interval running from −0.65 to −0.15.']
        self.save_plan()
        self.assert_blocked('COMPLETENESS_REPLAN',gate.review_stage,'C')

    def test_context_wrong_compare_and_notes_only_are_blocked_before_build(self):
        self.plan['slides'][0]['body'] = ['Sham versus treatment reduced 8-week scores by 2 points in 120 randomized adults.']
        self.plan['slides'][3]['notes'] = self.plan['slides'][3]['body'].pop()
        self.save_plan()
        self.assert_blocked('COMPLETENESS_REPLAN',gate.review_stage,'C')
        self.assertEqual(read(self.job/'C/claim-completeness.json')['missing'],['exp','sem'])

    def test_d_rejects_truncated_ci_and_absent_or_too_small_figure(self):
        self.spec['slides'][1]['objects'][0]['text'] = 'Adjusted rate ratio 0.82.'
        self.spec['slides'][4]['objects'][0]['w'] = 3
        self.save_plan()
        self.assert_blocked('COMPLETENESS_REPLAN',gate.review_stage,'D')
        self.assertEqual(read(self.job/'D/claim-completeness.json')['missing'],['reg','curve'])

    def test_wrong_figure_with_same_id_fails(self):
        Image.new('RGB',(600,300),'black').save(self.picture)
        self.assert_blocked('COMPLETENESS_REPLAN',gate.review_stage,'D')

    def test_missing_source_and_reviewed_scope_are_fail_closed(self):
        self.source.unlink()
        self.assert_blocked('COMPLETENESS_SOURCE',gate.review_stage,'C')

    def test_unverified_locator_cannot_pass_with_complete_text(self):
        self.items[0]['sourceStatus'] = 'unverified'
        self.save_contract()
        self.assert_blocked('COMPLETENESS_SOURCE',gate.review_stage,'C')

    def test_locked_source_contract_cannot_be_swapped(self):
        read_file = self.job/gate.CONTRACT
        read_file.write_text(read_file.read_text(encoding='utf-8')+' ',encoding='utf-8')
        self.assert_blocked('COMPLETENESS_LOCK',gate.active)

    def test_gate_default_off(self):
        write(self.job/'run.json',{})
        self.assertFalse(gate.active(self.job))

    def test_direct_design_does_not_run_when_shared_content_is_missing(self):
        self.plan['slides'][0]['body'] = []
        self.save_plan()
        for with_preservation in (False,True):
            state = read(self.job/'run.json')
            if with_preservation:
                state['experimentalEvidencePreservation'] = 'scientific-evidence-preservation-v1'
            write(self.job/'run.json',state)
            with (self.subTest(with_preservation=with_preservation),
                  patch.object(pipeline,'validate_plan',return_value=self.spec),
                  patch.dict(pipeline.STAGES,{'design':('D',self.fail)})):
                self.assert_blocked('COMPLETENESS_REPLAN',pipeline.execute,'design')

    def test_same_slide_required_for_context(self):
        self.items[0]['alternatives'][0]['texts'].append(self.words['reg'])
        self.save_contract()
        self.assert_blocked('COMPLETENESS_REPLAN',gate.review_stage,'C')

    def create_render_fixture(self):
        deck = Presentation()
        pages = []
        for slide in self.spec['slides']:
            obj = slide['objects'][0]
            panel = deck.slides.add_slide(deck.slide_layouts[6])
            coords = [Inches(obj[k]) for k in ('x','y','w','h')]
            if obj['type']=='image':
                shape = panel.shapes.add_picture(str(self.picture),*coords)
            else:
                shape = panel.shapes.add_textbox(*coords)
                shape.text = obj['text']
            shape.name = obj['id']
            image = self.job/'F'/f'{slide["id"]}.png'
            Image.new('RGB',(40,20),'white').save(image)
            pages.append({'slideId':slide['id'],'image':image.relative_to(self.job).as_posix(),'imageSha256':sha(image)})
        pptx = self.job/'E/presentation.pptx'
        deck.save(pptx)
        pdf = self.job/'F/fixture.pdf'
        pdf.write_bytes(b'Synthetic fixture for hash mechanism only')
        write(self.job/'F/qa-report.json',{'pptxSha256':sha(pptx),'specSha256':sha(self.job/'D/deck-spec.json'),
            'pdf':'F/fixture.pdf','pdfSha256':sha(pdf),'slides':pages})

    def test_f_positive_review_requires_all_three_decisions_and_matching_png(self):
        self.create_render_fixture()
        self.assert_blocked('COMPLETENESS_REVIEW',gate.review_render)
        packet = gate.render_packet(self.job)
        target = self.job/'F/claim-completeness-review.json'
        packet['reviewer'] = 'synthetic. No actual render'
        packet['items'] = [{**item['bindings'][0],'id':item['id'],'present':True,'readable':True,
                            'semanticallyComplete':True,'reason':'Tests contract mechanics only.'}
                           for item in packet['items']]
        write(target,packet)
        gate.review_render(self.job)
        packet['items'][1]['readable'] = False
        write(target,packet)
        self.assert_blocked('COMPLETENESS_REVIEW',gate.review_render)
        packet['items'][1]['readable'] = True
        packet['items'][1]['semanticallyComplete'] = False
        write(target,packet)
        self.assert_blocked('COMPLETENESS_REVIEW',gate.review_render)
        (self.job/'F/exp.png').write_bytes(b'Changed')
        self.assert_blocked('COMPLETENESS_STALE',gate.review_render)

    def test_native_shape_crop_is_detected_even_with_same_source_asset(self):
        self.create_render_fixture()
        path = self.job/'E/presentation.pptx'
        deck = Presentation(path)
        deck.slides[-1].shapes[0].crop_left = .15
        deck.save(path)
        qa = read(self.job/'F/qa-report.json')
        qa['pptxSha256'] = sha(path)
        write(self.job/'F/qa-report.json',qa)
        self.assert_blocked('COMPLETENESS_NATIVE',gate.render_packet)
