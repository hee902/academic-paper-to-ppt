import argparse
import json
from pathlib import Path
from .common import ROOT, VERSION, Blocked, check_source, command, job_path, new_run, read, record, require, sha, source_documents, write
from .parsing import crop, prepare
from .contracts import SECTIONS, validate_plan, validate_science
from .design import compile_design
from .quality import build, finalize, qa, quality_score
from .expert_science import FACTS, active as expert_active
from .expert_story import configure_talk, policy as expert_policy

STAGES={'prepare':('A',prepare),'check-evidence':('B',validate_science),'check-plan':('C',validate_plan),
    'design':('D',compile_design),'build':('E',build),'qa':('F',qa),'finalize':('F',finalize)}

def scaffolds(job):
    paper=read(job/'A/paper.json')
    expert=expert_active(read(job/'run.json'))
    value={'sourceSha256':paper['sourceSha256'],'paperSha256':sha(job/'A/paper.json'),
        'researchDesign':{'primaryType':'','secondaryTypes':[],'inferenceScope':'','rationale':'','evidenceIds':[],'checks':{}},
        'paperTitle':'','sections':{k:{'status':'not-reported','reason':'Pending full-paper review','claimIds':[]} for k in SECTIONS},
        'evidence':[],'claims':[]}
    if expert:
        value['researchFacts']={key:{'status':'pending','claimIds':[],'reason':''} for key in FACTS}
        value['contributionTypes']={}
    write(job/'B/analysis.template.json',value)
    (job/'agent-task.md').write_text('# Continue this run with $academic-paper-to-ppt\n\n'+
        'Read all A/paper.md and all original A/pages images. Write B/analysis.json with source-located evidence and claims; never infer missing statistics. '+
        ('Read references/expert-workflow.md before filling the source-ref, fact, narrative and quality fields. ' if expert else '')+
        'Read bundled third_party/scientific-critical-thinking/guide.md, references/contracts.md and references/research-routing.md. '+
        'Classify the actual design from evidence; select narrative and layout:auto tasks for this paper, not an earlier case outline. '+
        'Then record the actual B/review.json, write C/plan.json and C/review.json using bundled third_party/scientific-slides/guide.md. '+
        'Run scripts/studio.py resume on this directory. Review every actual PowerPoint render, write F/visual-review.json, then finalize. '+
        ('After reviewing PowerPoint PNGs, record the rubric in F/quality-review.json. Domain review remains pending until a domain reader reviews it. ' if expert else '')+
        'Templates do not grant approval. No standalone LLM API is configured. Codex supplies semantic work in this chat.\n',encoding='utf-8')

def review_template(job,kind):
    expert=expert_active(read(job/'run.json'))
    if kind=='science':
        paper=read(job/'A/paper.json');analysis=read(job/'B/analysis.json')
        value={'reviewer':'','analysisSha256':sha(job/'B/analysis.json'),
            'pages':[{'page':p['page'],'imageSha256':p['imageSha256'],'status':'pending','notes':''} for p in paper['pages']],
            'evidence':[{'id':e['id'],'status':'pending','rationale':''} for e in analysis['evidence']],
            'claims':[{'id':c['id'],'status':'pending','rationale':''} for c in analysis['claims']], 'researchDesignReviewed':False}
        from .comparison_guard import pending_comparisons
        evidence={e['id']:e for e in analysis['evidence']}
        for claim,item in zip(analysis['claims'],value['claims']):
            checks=pending_comparisons(claim,evidence)
            if checks:item['quantityComparisons']=checks
        if expert:
            value.update(factsRationale='',formulas=[{'id':f['id'],'status':'pending','rationale':''}
                                                    for f in analysis.get('formulaDefinitions',[])])
        target=job/'B/review.template.json'
    else:
        plan=read(job/'C/plan.json')
        value={'reviewer':'','planSha256':sha(job/'C/plan.json'),'slides':[{'id':s['id'],'status':'pending','notesChecked':False,'rationale':''} for s in plan['slides']]}
        if expert:
            for item in value['slides']:item['explanationRationale']=''
        target=job/'C/review.template.json'
    write(target,value)
    return target

def execute(job,action,args=None):
    stage,function=STAGES[action]
    try:
        prepared = None
        if action == 'design':
            # Direct D entry and resumed runs both admit a fresh, checked C plan.
            stage = 'C'
            prepared = validate_plan(job,with_design=True)
            stage = 'D'
        preservation = None
        completeness = None
        if action in ('check-plan', 'design', 'build', 'qa', 'finalize'):
            from . import claim_completeness, evidence_preservation
            if claim_completeness.active(job):
                completeness = claim_completeness
            if evidence_preservation.active(job):
                preservation = evidence_preservation
        if completeness and action == 'design':
            completeness.review_stage(job, 'C')
        if completeness and action in ('build', 'qa'):
            completeness.review_stage(job, 'D')
        if completeness and action == 'finalize':
            completeness.review_render(job)
        if preservation and action == 'design':
            preservation.contract(job)
        if preservation and action == 'build':
            preservation.design_carriers(job)
        if preservation and action == 'finalize':
            preservation.review_render(job)
        if action == 'prepare':
            result = function(job,parser=args.parser)
        elif action == 'design':
            result = function(job,prepared=prepared)
        else:
            result = function(job)
        if completeness and action == 'check-plan':
            completeness.review_stage(job, 'C')
        if completeness and action == 'design':
            completeness.review_stage(job, 'D')
        if completeness and action == 'qa':
            write(job/'F/claim-completeness-review.template.json', completeness.render_packet(job))
        if preservation and action == 'check-plan':
            preservation.contract(job)
        if preservation and action == 'design':
            preservation.design_carriers(job)
        if preservation and action == 'build':
            preservation.native_carriers(job)
        if preservation and action == 'qa':
            write(job/'F/evidence-preservation-review.template.json', preservation.render_packet(job))
        status='complete' if action=='finalize' else 'awaiting-visual-review' if action=='qa' else 'passed'
        record(job,stage,status,{'action':action})
        if action=='prepare':scaffolds(job)
        return result
    except Blocked as exc:
        record(job,stage,'blocked',{'action':action,'code':exc.code,'message':exc.message})
        raise

def resume(job):
    check_source(job)
    for paths,stage in [(['B/analysis.json','B/review.json'],'B'),(['C/plan.json','C/review.json'],'C')]:
        missing=[p for p in paths if not (job/p).is_file()]
        if missing:
            record(job,stage,'awaiting-codex',{'missing':missing})
            return {'status':'awaiting-codex','run':str(job),'missing':missing,'task':str(job/'agent-task.md')},3
    execute(job,'check-evidence');execute(job,'check-plan')
    execute(job,'design');execute(job,'build');execute(job,'qa')
    result={'status':'awaiting-visual-review','run':str(job),'template':str(job/'F/visual-review.template.json')}
    if expert_active(read(job/'run.json')):
        result['qualityTemplate']=str(job/'F/quality-review.template.json')
    return result,3

def apply_budget(settings, explicit_slides):
    if settings.get('workflow')=='expert':
        configure_talk(settings, explicit_slides)
    elif settings['purpose']=='production':
        require(settings['productionSlideRange'][0]<=settings['slideCount']<=settings['productionSlideRange'][1],
                'SLIDE_RANGE','Legacy production target is 12–16 slides.')
        require(settings['productionMinuteRange'][0]<=settings['durationMinutes']<=settings['productionMinuteRange'][1],
                'DURATION_RANGE','Legacy production target is 15–20 minutes.')
    else:
        require(1<=settings['slideCount']<=3 and 1<=settings['durationMinutes']<=20, 'TEST_SCOPE',
                'A prototype needs 1–3 slides and 1–20 minutes.')

def main(argv=None):
    parser=argparse.ArgumentParser(description='Academic Presentation Studio A-F workflow; semantic stages run in Codex, not an unconfigured paid API.')
    sub=parser.add_subparsers(dest='action',required=True)
    run=sub.add_parser('run');run.add_argument('pdf');run.add_argument('--slides',type=int);run.add_argument('--minutes',type=int)
    run.add_argument('--language',choices=['zh-CN','en-US']);run.add_argument('--purpose',choices=['production','integration-test','visual-prototype'],default='production')
    run.add_argument('--parser',choices=['auto','docling-native','mineru-basic'],default=None)
    run.add_argument('--workflow', choices=['expert','legacy'], default='expert')
    run.add_argument('--supplement', action='append', default=[], help='Additional local text-layer PDF, repeatable')
    run.add_argument('--theme', choices=expert_policy()['themes'], help='Expert palette with the same presentation grid')
    run.add_argument('--font', choices=expert_policy()['fonts'], help='Explicit installed body/display font')
    branch=sub.add_parser('branch',help='New run reusing a hash-verified reviewed extraction; does not reparse or modify the parent')
    branch.add_argument('parent');branch.add_argument('--purpose',choices=['production','visual-prototype'],default='production')
    branch.add_argument('--slides',type=int);branch.add_argument('--minutes',type=int)
    for action in STAGES:
        p=sub.add_parser(action);p.add_argument('run')
        if action=='prepare':p.add_argument('--parser',choices=['auto','docling-native','mineru-basic'],default='auto')
    for action in ('resume','status','review-template','probe-baoyu','quality-score'):
        p=sub.add_parser(action);p.add_argument('run')
        if action=='review-template':p.add_argument('--kind',choices=['science','narrative'],required=True)
    p=sub.add_parser('crop');p.add_argument('run');p.add_argument('--id',required=True);p.add_argument('--page',type=int,required=True);p.add_argument('--bbox',type=float,nargs=4,required=True);p.add_argument('--scale',type=float)
    inspect_deck = sub.add_parser('inspect-deck', help='Read stable object IDs, bounds, text, fonts and raster characteristics')
    inspect_deck.add_argument('pptx'); inspect_deck.add_argument('--out', type=Path)
    edit_deck = sub.add_parser('edit-deck', help='Apply a hash-bound local edit to a new copy')
    edit_deck.add_argument('pptx'); edit_deck.add_argument('plan'); edit_deck.add_argument('--out', required=True)
    cross_check = sub.add_parser('cross-check', help='Compare source-anchored facts and independently check declared arithmetic')
    cross_check.add_argument('manifest'); cross_check.add_argument('--out', type=Path)
    review_deck = sub.add_parser('review-deck', help='Export actual PowerPoint renders and evaluate evidence and delivery findings')
    review_deck.add_argument('pptx'); review_deck.add_argument('--out', required=True)
    review_deck.add_argument('--revision'); review_deck.add_argument('--evidence'); review_deck.add_argument('--plan')
    finalize_deck = sub.add_parser('finalize-deck', help='Recheck the exact render, sources and review before handoff')
    finalize_deck.add_argument('audit'); finalize_deck.add_argument('--review', required=True)
    sub.add_parser('doctor')
    args=parser.parse_args(argv)
    job=None
    try:
        if args.action in ('inspect-deck', 'edit-deck', 'cross-check', 'review-deck', 'finalize-deck'):
            return precision_action(args)
        if args.action=='doctor':
            from .portable import doctor
            output=doctor()
        elif args.action=='branch':
            import shutil
            parent=job_path(args.parent);parent_state=check_source(parent)
            settings=read(ROOT/'config/presentation-defaults.json');settings['purpose']=args.purpose
            for key in ('workflow','language','theme','presentationFont'):
                if key in parent_state['settings']:settings[key]=parent_state['settings'][key]
            for k,v in [('slideCount',args.slides),('durationMinutes',args.minutes)]:
                if v is not None:settings[k]=v
            apply_budget(settings,args.slides is not None)
            supplements=[parent/d['snapshot'] for d in source_documents(parent_state)[1:]]
            job=new_run(parent/'input/paper.pdf',settings,supplements)
            for folder in ['A','B']:shutil.copytree(parent/folder,job/folder)
            validate_science(job,research_required=False)
            write(job/'lineage.json',{'parentRun':str(parent),'reusedFiles':{f:sha(job/f) for f in ['input/paper.pdf','A/paper.json','B/analysis.json','B/review.json']},
                'noReparse':True,'scope':'A/B source-bound review reused; C and visual review must be supplied for this new run.'})
            record(job,'A','reused-reviewed-snapshot',{'parent':str(parent)});record(job,'B','passed',{'reusedReview':True})
            output={'status':'awaiting-codex','run':str(job),'next':'Review/add B.researchDesign for the new contract, then write/review a current-paper C plan; no reparse. Rebind B review after any change.'}
            print(json.dumps(output,ensure_ascii=False));return 3
        elif args.action=='run':
            settings=read(ROOT/'config/presentation-defaults.json');settings['purpose']=args.purpose
            settings['workflow']=args.workflow
            for k,v in [('slideCount',args.slides),('durationMinutes',args.minutes),('language',args.language),
                        ('parser',args.parser),('theme',args.theme),('presentationFont',args.font)]:
                if v is not None:settings[k]=v
            require(args.workflow=='expert' or not (args.supplement or args.theme or args.font),
                    'EXPERT_OPTION','Supplement, theme and font options use the expert workflow.')
            apply_budget(settings,args.slides is not None)
            job=new_run(args.pdf,settings,args.supplement);args.parser=settings['parser'];execute(job,'prepare',args)
            output,code=resume(job)
            print(json.dumps(output,ensure_ascii=False));return code
        else:
            job=job_path(args.run)
            require(read(job/'run.json')['status']!='complete' or args.action=='status','IMMUTABLE_RUN','Finalized runs are immutable; create a new run.')
            if args.action=='resume':
                output,code=resume(job);print(json.dumps(output,ensure_ascii=False));return code
            if args.action=='status':
                check_source(job);output=read(job/'run.json')
                if output['status']=='complete':
                    manifest=read(job/'deliverables/manifest.json')
                    require(all((job/'deliverables'/p).is_file() and sha(job/'deliverables'/p)==digest for p,digest in manifest['files'].items()),
                        'DELIVERY_CHANGED','A finalized deliverable changed; do not treat it as the verified snapshot.')
            elif args.action=='probe-baoyu':
                command(['node',ROOT/'scripts/studio_browser.cjs',job,'--probe-baoyu'],job/'D/baoyu-probe.log')
                output=read(job/'D/baoyu-probe.json')
            elif args.action=='review-template':output={'template':str(review_template(job,args.kind))}
            elif args.action=='crop':output=crop(job,args.id,args.page,args.bbox,args.scale)
            elif args.action=='quality-score':output=quality_score(job)
            else:
                execute(job,args.action,args)
                output={'status':'complete' if args.action=='finalize' else 'awaiting-visual-review' if args.action=='qa' else 'passed','action':args.action,'run':str(job)}
                if args.action=='finalize' and expert_active(read(job/'run.json')):
                    output['qualityStatus']=read(job/'deliverables/manifest.json')['qualityStatus']
        print(json.dumps(output,ensure_ascii=False));return 0
    except Blocked as exc:
        output={'status':'blocked','code':exc.code,'message':exc.message,'run':str(job) if job else None}
        print(json.dumps(output,ensure_ascii=False));return 2
    except (ValueError,KeyError,TypeError,IndexError,OSError) as exc:
        if job:record(job,'contract','blocked',{'code':'MALFORMED_ARTIFACT','message':str(exc)})
        print(json.dumps({'status':'blocked','code':'MALFORMED_ARTIFACT','message':str(exc),'run':str(job) if job else None},ensure_ascii=False));return 2


def precision_action(args):
    if args.action == 'inspect-deck':
        from .pptx_inspect import inspect
        report = inspect(args.pptx)
        if args.out is None:
            output = report
        else:
            require(not args.out.exists(), 'PPTX_INSPECT_OUTPUT', 'Write inventory to a new file.')
            write(args.out, report)
            output = {'status': 'inspected', 'slideCount': report['slideCount'], 'report': str(args.out.resolve())}
    elif args.action == 'edit-deck':
        from .pptx_edit import revise
        report = revise(args.pptx, args.plan, args.out)
        output = {'status': report['status'], 'changes': len(report['changes']),
                  'unchangedTargets': report['unchangedTargets'],
                  'revision': str(Path(args.out).resolve()) if report['changes'] else None}
    elif args.action == 'cross-check':
        from .cross_file import evaluate
        report = evaluate(args.manifest, args.out)
        issues = [r for r in report['comparisons'] + report['calculations'] if r['priority'] == 'P0']
        output = report if args.out is None else {'status': report['status'], 'report': str(args.out.resolve()),
            'blockingCount': len(issues), 'firstBlockingChecks': [
                {key: r[key] for key in ('id', 'reason', 'locations')} for r in issues[:5]]}
    elif args.action == 'review-deck':
        from .pptx_review import review_deck
        report = review_deck(args.pptx, args.out, args.revision, args.evidence, args.plan)
        output = {'status': report['status'], 'audit': str(Path(args.out).resolve()),
                  'P0': sum(item['priority'] == 'P0' for item in report['findings'])}
    else:
        from .pptx_review import finalize_review
        output = finalize_review(args.audit, args.review)
    print(json.dumps(output, ensure_ascii=False))
    return 2 if output.get('status') == 'blocked' else 3 if output.get('status') == 'awaiting-page-review' else 0
