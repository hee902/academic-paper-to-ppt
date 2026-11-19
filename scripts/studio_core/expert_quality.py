"""Record inspectable human/Codex judgments separately from automatic gates."""
from collections import defaultdict
from PIL import Image, ImageDraw

from .common import ROOT, read, require, sha, write
from .contracts import indexed
from .expert_science import nonempty
from .expert_story import policy

POLICY = ROOT/'config/expert-quality-policy.json'


def contact_sheet(job, pages, path):
    columns, width, height = min(4, len(pages)), 400, 250
    rows = (len(pages)+columns-1)//columns
    canvas = Image.new('RGB', (columns*width, rows*height), '#e8ecef')
    draw = ImageDraw.Draw(canvas)
    for i, entry in enumerate(pages):
        x, y = (i%columns)*width, (i//columns)*height
        with Image.open(job/entry['image']) as source:
            thumb = source.convert('RGB')
            thumb.thumbnail((384,216), Image.Resampling.LANCZOS)
            canvas.paste(thumb,(x+8,y+8))
        draw.text((x+8,y+230),f'{i+1:02}  {entry["slideId"]}',fill='#233441')
    canvas.save(path)


def bindings(job):
    return {'qaSha256':sha(job/'F/qa-report.json'), 'narrativeReportSha256':sha(job/'C/narrative-report.json'),
            'rubricSha256':sha(POLICY)}


def review_template(job):
    criteria=policy()['criteria']
    narrative=read(job/'C/narrative-report.json')['expert']
    value={**bindings(job), 'visualReviewSha256':'', 'reviewer':'', 'reviewerRole':'',
           'criteria':[{'id':item['id'],'question':item['question'],'verdict':'pending','rationale':'','slides':[]}
                       for item in criteria],
           'languageAndStoryDispositions':[{'id':f['id'],'rationale':''} for f in narrative['findings']],
           'criticalFindings':[]}
    write(job/'F/quality-review.template.json',value)


def evaluate(review, slides, narrative, required_bindings, options):
    for key, value in required_bindings.items():
        require(review.get(key)==value,'STALE_QUALITY_REVIEW','Quality review is not bound to current evidence and renders.')
    role=review.get('reviewerRole')
    require(nonempty(review.get('reviewer')) and role in ('codex','human-domain'), 'QUALITY_REVIEWER',
            'Identify who actually reviewed the deck. Codex cannot grant domain-reader approval.')
    records=indexed(review.get('criteria'),'rubric review')
    require(set(records)=={item['id'] for item in options['criteria']},'QUALITY_RUBRIC','Review each rubric criterion once.')
    valid_findings={item['id'] for item in narrative['findings']}
    dispositions=indexed(review['languageAndStoryDispositions'],'narrative disposition') if review.get('languageAndStoryDispositions') else {}
    require(set(dispositions)==valid_findings and all(nonempty(item.get('rationale')) for item in dispositions.values()),
            'LANGUAGE_REVIEW','Resolve or explain all recorded language, story and estimated-pace findings.')
    allowed=set(slides)
    critical=review.get('criticalFindings',[])
    require(isinstance(critical,list) and all(item.get('code') in options['criticalFindings']
            and item.get('slideId') in allowed and nonempty(item.get('rationale')) for item in critical),
            'QUALITY_BLOCKERS','Record a valid critical issue, affected slide and evidence.')
    points=defaultdict(float)
    maxima=defaultdict(int)
    pending=[]
    adjudicated=[]
    blockers=list(critical)
    for item in options['criteria']:
        key=item['id']
        recorded=records[key]
        judgement=recorded.get('verdict')
        require(judgement in ('pass','partial','fail','needs-human') and nonempty(recorded.get('rationale')),
                'QUALITY_RUBRIC', f'{key}: record an actual judgment and its rationale.')
        selected=recorded.get('slides',[])
        require(isinstance(selected,list) and selected and set(selected)<=allowed and len(selected)==len(set(selected)),
                'QUALITY_RUBRIC', f'{key}: cite specific reviewed slides.')
        require(judgement != 'needs-human' or item.get('human'), 'QUALITY_RUBRIC', f'{key}: complete this review first.')
        require(not item.get('human') or judgement in ('needs-human','fail') or role == 'human-domain',
                'HUMAN_REVIEW_REQUIRED', f'{key}: only a domain reader can clear this criterion.')
        weight=item['points']
        dimension=item['dimension']
        maxima[dimension]+=weight
        if judgement=='needs-human':
            pending.append(key)
            score=None
        else:
            score=weight*{'pass':1,'partial':.5,'fail':0}[judgement]
            points[dimension]+=score
            if judgement=='fail' and item.get('critical'):
                blockers.append({'code':key,'slides':selected,'rationale':recorded['rationale']})
        adjudicated.append({**item,'verdict':judgement,'score':score,'slides':selected,'rationale':recorded['rationale']})
    total=sum(points.values()) if not pending else None
    status='blocked' if blockers else 'needs-human-review' if pending else (
        'passed' if total>=options['minimumScore'] and points['academic']>=options['minimumAcademicScore'] else 'below-threshold'
    )
    return {**required_bindings,'status':status,'total':total,'maximum':100,'reviewer':review['reviewer'],'reviewerRole':role,
            'criteria':adjudicated,'criticalFindings':blockers,'pendingHumanCriteria':pending,
            'dimensions':{name:{'assessedPoints':points[name], 'maximum':maximum,
                                'complete':not any(x['dimension']==name and x['score'] is None for x in adjudicated)}
                          for name,maximum in maxima.items()},
            'boundary':'Recorded judgments and observed renders. Pending domain judgments have no score and no overall total. Automatic failures cannot be offset by points.'}


def assess(job, spec):
    path=job/'F/quality-review.json'
    require(path.is_file(), 'QUALITY_REVIEW_REQUIRED', 'Complete the source-bound quality review after checking the actual images.')
    current={**bindings(job), 'visualReviewSha256':sha(job/'F/visual-review.json')}
    result=evaluate(read(path),[s['id'] for s in spec['slides']],
                    read(job/'C/narrative-report.json')['expert'],current,policy())
    result['qualityReviewSha256']=sha(path)
    write(job/'F/quality-score.json',result)
    return result
