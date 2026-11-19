"""Regressions for the new gates. All authored numerical data here are synthetic."""
from pathlib import Path
import sys
import tempfile
import unittest

sys.path[:0]=[str(Path(__file__).resolve().parents[1]/'scripts'),str(Path(__file__).parent)]
from studio_core.common import ROOT, WORKSPACE, Blocked, new_run, read, sha, write
from studio_core.contracts import numbers, validate_science
from studio_core.editorial import bound_bar_preview
from studio_core.editorial_quality import preflight, repair_typography
from studio_core.expert_quality import evaluate
from studio_core.expert_science import FACTS, formula_record, validate_identity
from studio_core.expert_story import configure_talk, policy, story_report, validate_chart, validate_interval
from studio_core.parsing import crop, prepare
from synthetic_fixture import fill_known, make_pdf


class ContractTest(unittest.TestCase):
    def block(self, code, function, *args):
        with self.assertRaises(Blocked) as error:
            function(*args)
        self.assertEqual(error.exception.code,code)


class ExpertChecks(ContractTest):
    def test_budget_adapts_with_legacy_default_preserved(self):
        for minutes, expected in ((5,4),(10,8),(15,12),(17,14),(20,16),(60,36)):
            with self.subTest(minutes=minutes):
                settings=read(ROOT/'config/presentation-defaults.json')
                settings['durationMinutes']=minutes
                configure_talk(settings,False)
                self.assertEqual(settings['slideCount'],expected)
        settings['slideCount']=13
        configure_talk(settings,True)
        self.assertEqual(settings['slideCount'],13)
        settings['durationMinutes']=61
        self.block('DURATION_RANGE',configure_talk,settings,False)

    def identity(self, group, value, context='at follow-up'):
        return {'value':value,'unit':'ms','evidenceId':'E','identity':{
            'estimand':'observed-value','metric':'latency','group':group,'label':group,
            'context':context,'anchor':f'{group} {value} ms'}}

    def chart_fixture(self):
        claims={'C':{'quantities':[self.identity('Alpha',22),self.identity('Beta',18)]}}
        slide={'id':'compare','claimIds':['C'],'story':{'visibleEvidenceIds':['E']},
               'chart':{'labels':['Alpha','Beta'],'values':[22,18],'unit':'ms',
                        'quantityRefs':[{'claimId':'C','index':0},{'claimId':'C','index':1}]}}
        return slide,claims

    def test_same_unit_does_not_allow_swapping_labels(self):
        slide,claims=self.chart_fixture()
        validate_chart(slide,claims)
        slide['chart']['values'].reverse()
        self.block('CHART_IDENTITY',validate_chart,slide,claims)

    def test_same_metric_different_timepoints_block_shared_bars(self):
        slide,claims=self.chart_fixture()
        claims['C']['quantities'][1]['identity']['context']='at baseline'
        self.block('CHART_COMPARABILITY',validate_chart,slide,claims)

    def test_axis_cannot_clip_a_value(self):
        slide,claims=self.chart_fixture()
        slide['chart']['axisMax']=21
        self.block('CHART_AXIS',validate_chart,slide,claims)

    def test_preview_preserves_native_horizontal_order_and_signed_values(self):
        chart={'values':[-2,3],'labels':['较早','较晚'],'color':'355C91','axisMax':4,'unit':'ms'}
        preview=bound_bar_preview(chart,'Microsoft YaHei')
        self.assertLess(preview.index('较晚'),preview.index('较早'))
        self.assertIn('data-value="-2"',preview)
        self.assertIn('>0</text>',preview)
        self.assertIn('>ms</text>',preview)

    def test_local_quantity_anchor_must_keep_group_and_number(self):
        item=self.identity('Alpha',22)
        source={'kind':'text','quote':'Alpha 22 ms; Beta 18 ms'}
        validate_identity(item,source,'C')
        item['identity']['anchor']='Beta 18 ms'
        self.block('QUANTITY_IDENTITY',validate_identity,item,source,'C')

    def test_interval_nature_and_reference_stay_bound(self):
        identity={'group':'A minus B','metric':'difference','context':'follow-up','intervalKind':'confidence','nullValue':0}
        quantities=[{'identity':{**identity,'estimand':kind}} for kind in
                    ('effect-estimate','interval-endpoint','interval-endpoint','interval-level')]
        slide={'id':'difference','visual':{'statisticalInterval':{'claimId':'C','kind':'confidence',
            'axis':[-2,2],'reference':0,'quantityRoles':{'point':0,'lower':1,'upper':2,'level':3}}}}
        validate_interval(slide,{'C':{'quantities':quantities}})
        slide['visual']['statisticalInterval']['kind']='prediction'
        self.block('INTERVAL_IDENTITY',validate_interval,slide,{'C':{'quantities':quantities}})

    def test_native_formula_requires_exact_symbol_and_script_positions(self):
        e={'E':{'kind':'text','quote':'y₂ = αx². y is the response; x is the input; α is the scale.'}}
        item={'id':'f','evidenceId':'E','representation':'editable-text','sourceExpression':'y₂ = αx²',
              'runs':[{'text':'y'},{'text':'2','script':'sub'},{'text':' = αx'},{'text':'2','script':'sup'}],
              'variables':[{'symbol':s,'meaning':m,'evidenceId':'E'} for s,m in [('y','response'),('x','input'),('α','scale')]]}
        review={'status':'verified','rationale':'The displayed equation and every variable match the synthetic source.'}
        self.assertEqual(formula_record(item,e,review),'y2 = αx2')
        item['runs'][1]['script']='sup'
        self.block('FORMULA_FIDELITY',formula_record,item,e,review)

    def test_typographic_minus_does_not_change_range_endpoint_signs(self):
        self.assertEqual(numbers('MD = –0.16 L; CI [–0.25, –0.07]'),{'-0.16','-0.25','-0.07'})
        self.assertEqual(numbers('2.74%–4.62%; 8 –12; 2020–2022'),{'2.74','4.62','8','12','2.02E+3','2022'})
        self.assertEqual(numbers('口播读作负 0.16 升'),{'-0.16'})

    def story_fixture(self):
        claims=[{'id':'C','evidenceIds':['E']}]
        analysis={'claims':claims,'evidence':[{'id':'E'}],'researchFacts':{
            'main-findings':{'claimIds':['C']},'author-contribution':{'claimIds':[]}}}
        slide={'id':'one','title':'A bounded result','claimIds':['C'],'layout':'auto','role':'result','notes':'It is important to note this measured result.',
               'seconds':1,'visual':{'task':'research-question','text':{}},
               'story':{'question':'What was observed?','primaryClaimId':'C','visibleEvidenceIds':['E']}}
        plan={'narrative':{'throughline':'Measure the difference.','priorKnowledge':'Basic sampling.','priorityClaimIds':['C']},'slides':[slide]}
        return analysis,plan

    def test_content_review_distinguishes_repetition_pace_and_omission(self):
        analysis,plan=self.story_fixture()
        settings={'purpose':'production','language':'en-US','durationMinutes':10}
        WORKSPACE.mkdir(parents=True,exist_ok=True)
        with tempfile.TemporaryDirectory(dir=WORKSPACE) as area:
            job=Path(area)
            write(job/'C/plan.json',plan)
            result=story_report(job,settings,analysis,plan,{'one':{'explanationRationale':'The measured output is defined.'}})
            self.assertEqual({f['code'] for f in result['findings']},{'GENERIC_LANGUAGE','NOTES_OVER_BUDGET','NOTES_UNDER_SLOT'})
            plan['slides'][0]['role']='method'
            self.block('PRIMARY_RESULT_OMITTED',story_report,job,settings,analysis,plan,
                       {'one':{'explanationRationale':'The measured output is defined.'}})

    def test_repair_expands_only_into_free_width_and_preserves_content(self):
        text={'id':'body','type':'text','role':'body','text':'The verified claim','x':.8,'y':2,'w':4,'h':1,
              'fontSize':22,'minFontSize':20}
        spec={'theme':{'slideWidthInches':13.33},'expertContract':'test','slides':[{'id':'s','objects':[text]}]}
        issue={'code':'TEXT_RENDER_OVERFLOW','slideId':'s','objectId':'body'}
        self.assertEqual(repair_typography(spec,[issue])[0]['property'],'w')
        self.assertEqual(text['fontSize'],22)
        self.assertEqual(text['text'],'The verified claim')
        text['runs']=[{'text':'formula'}]
        self.assertEqual(repair_typography(spec,[issue]),[])

    def test_low_contrast_blocks_expert_design(self):
        shape={'id':'body','type':'text','role':'body','text':'Visible evidence','x':.8,'y':2,'w':5,'h':1,
               'fontSize':18,'color':'EEEEEE'}
        spec={'expertContract':'test','slides':[{'id':'s','layout':'cover','background':'FFFFFF',
                                               'notes':'Notes','seconds':10,'objects':[shape]}]}
        result=preflight(spec,{'purpose':'visual-prototype'})
        self.assertEqual(result['status'],'blocked')
        self.assertEqual(result['findings'][0]['code'],'TEXT_CONTRAST')

    def rubric(self, role):
        options=policy()
        review={'reviewer':'Synthetic test record only','reviewerRole':role,'criteria':[
            {'id':q['id'],'verdict':'needs-human' if q.get('human') and role=='codex' else 'pass',
             'rationale':'Synthetic rubric fixture, not a real approval.','slides':['s']} for q in options['criteria']]}
        return review,options

    def test_codex_cannot_clear_domain_criterion_or_invent_total(self):
        review,options=self.rubric('codex')
        result=evaluate(review,['s'],{'findings':[]},{},options)
        self.assertEqual(result['status'],'needs-human-review')
        self.assertIsNone(result['total'])
        review['criteria'][1]['verdict']='pass'
        self.block('HUMAN_REVIEW_REQUIRED',evaluate,review,['s'],{'findings':[]},{},options)

    def test_critical_formula_error_blocks_despite_maximum_numeric_score(self):
        review,options=self.rubric('human-domain')
        review['criticalFindings']=[{'code':'critical-formula','slideId':'s','rationale':'Synthetic fault injection.'}]
        result=evaluate(review,['s'],{'findings':[]},{},options)
        self.assertEqual(result['total'],100)
        self.assertEqual(result['status'],'blocked')


class ExpertSourcePipeline(ContractTest):
    @classmethod
    def setUpClass(cls):
        from reportlab.pdfgen import canvas
        WORKSPACE.mkdir(parents=True,exist_ok=True)
        cls.area=tempfile.TemporaryDirectory(dir=WORKSPACE,prefix='expert-contract-')
        cls.addClassCleanup(cls.area.cleanup)
        folder=Path(cls.area.name)
        source=folder/'paper.pdf'
        appendix=folder/'appendix.pdf'
        make_pdf(source)
        pdf=canvas.Canvas(str(appendix))
        pdf.drawString(48,740,'Supplement synthetic calibration confirms the instrument limit.')
        pdf.save()
        settings=read(ROOT/'config/presentation-defaults.json')
        settings.update(workflow='expert',purpose='visual-prototype',slideCount=3,durationMinutes=4)
        cls.job=new_run(source,settings,[appendix])
        prepare(cls.job,'docling-native')
        crop(cls.job,'SyntheticInterval',1,[.06,.44,.97,.87],4)
        fill_known(cls.job)
        analysis=read(cls.job/'B/analysis.json')
        for ev in analysis['evidence']:
            ev['sourceRef']={'document':'P','page':1}
        analysis['evidence'].append({'id':'ES','page':2,'kind':'text','location':'Appendix',
            'quote':'Supplement synthetic calibration confirms the instrument limit.',
            'sourceRef':{'document':'S1','page':1}})
        analysis['researchFacts']={k:{'status':'not-applicable','reason':'Declared technical fixture.'} for k in FACTS}
        analysis['researchFacts'].update({'question':{'status':'reported','claimIds':['CM']},
            'main-findings':{'status':'reported','claimIds':['CQ']}})
        analysis['contributionTypes']={}
        for claim in analysis['claims']:
            claim['inference']='descriptive'
        write(cls.job/'B/analysis.json',analysis)
        review=read(cls.job/'B/review.json')
        review.update(analysisSha256=sha(cls.job/'B/analysis.json'),factsRationale='All declared fixture data were inspected.')
        pages=read(cls.job/'A/paper.json')['pages']
        review['pages'].append({'page':2,'imageSha256':pages[1]['imageSha256'],'status':'reviewed','notes':'Synthetic supplement.'})
        review['evidence'].append({'id':'ES','status':'verified','rationale':'Exact synthetic supplement anchor.'})
        write(cls.job/'B/review.json',review)

    def test_supplement_keeps_original_page_locator_and_high_resolution_crop(self):
        validate_science(self.job)
        result=crop(self.job,'SupplementCrop',2,[0,.05,.8,.35],4)
        self.assertEqual(result['page'],2)
        self.assertEqual(read(self.job/'A/paper.json')['pages'][1]['documentId'],'S1')
        self.assertIn('S1 p.1',(self.job/'B/evidence-report.md').read_text(encoding='utf-8'))

    def test_exact_quote_in_wrong_document_does_not_pass(self):
        path=self.job/'B/analysis.json'
        review_path=self.job/'B/review.json'
        original, original_review=path.read_bytes(),review_path.read_bytes()
        self.addCleanup(path.write_bytes,original)
        self.addCleanup(review_path.write_bytes,original_review)
        analysis=read(path)
        analysis['evidence'][-1]['sourceRef']={'document':'P','page':2}
        write(path,analysis)
        review=read(review_path)
        review['analysisSha256']=sha(path)
        write(review_path,review)
        self.block('SOURCE_DOCUMENT_PAGE',validate_science,self.job)

    def test_causal_inference_cannot_be_promoted_for_theoretical_material(self):
        path=self.job/'B/analysis.json'
        review_path=self.job/'B/review.json'
        self.addCleanup(path.write_bytes,path.read_bytes())
        self.addCleanup(review_path.write_bytes,review_path.read_bytes())
        analysis=read(path)
        analysis['claims'][0]['inference']='causal'
        write(path,analysis)
        review=read(review_path)
        review['analysisSha256']=sha(path)
        write(review_path,review)
        self.block('CAUSAL_SCOPE',validate_science,self.job)


if __name__=='__main__':
    unittest.main()
