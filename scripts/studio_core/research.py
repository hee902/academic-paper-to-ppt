"""Source-bound research classification and content-driven, domain-neutral routing.

Classification and entailment are supplied by the invoking Codex session. The
validator checks coverage/provenance, never infers research design from keywords.
"""
from .common import ROOT,read,require,write,sha
from .visual_decisions import RECIPES, layout_for, validate as validate_decision

CONTRACT='generalized-editorial-v1'
TASK_LAYOUTS={'process':'research-flow','study-overview':'study-overview',
    'evidence-matrix':'evidence-matrix','argument':'argument','statistical-interval':'statistical-interval',
    'original-figure':'figure','simple-comparison':'interval','cover':'cover','conclusion':'conclusion',
    'scenario-contrast':'scenario-matrix','distribution-analysis':'distribution-analysis',
    'figure-commentary':'figure-commentary',
    'research-question':'focus-statement','research-background':'study-overview',
    'formula-explanation':'formula-explainer','calculation-steps':'research-flow',
    'model-comparison':'evidence-matrix','data-comparison':'data-bars',
    'research-finding':'figure','theoretical-contribution':'argument',
    'practical-implication':'focus-statement','limitations-and-outlook':'focus-statement'}
GENERIC_LAYOUTS=tuple(TASK_LAYOUTS.values())+tuple(RECIPES.values())

def profiles():return read(ROOT/'config/research-profiles.json')['profiles']

def active(state):return state.get('workflowContract')==CONTRACT

def validate_research(analysis,review):
    config=profiles();d=analysis.get('researchDesign',{})
    primary=d.get('primaryType');secondary=d.get('secondaryTypes',[])
    require(primary in config and isinstance(secondary,list) and len(set(secondary))==len(secondary)
        and all(x in config and x!=primary for x in secondary),'RESEARCH_TYPE','Select source-supported primary/secondary research types; do not copy a case outline.')
    evidence={e['id'] for e in analysis['evidence']}
    refs=d.get('evidenceIds')
    require(d.get('rationale') and isinstance(refs,list) and refs and len(refs)==len(set(refs)) and set(refs)<=evidence,
        'RESEARCH_SOURCE','Explain classification using current-paper evidence.')
    require(d.get('inferenceScope') in ('descriptive','associational','causal-identification-claimed','predictive','qualitative','evidence-synthesis','theoretical'),
        'INFERENCE_SCOPE','Declare the actual scope of inference; method names do not establish causation.')
    checks=d.get('checks',{})
    for key in {k for t in [primary,*secondary] for k in config[t]['checks']}:
        item=checks.get(key,{})
        require(item.get('status') in ('reported','not-reported','not-applicable') and item.get('reason'),
            'RESEARCH_CHECK','Review applicable study-design issue: '+key)
        if item.get('status')=='reported':
            require(isinstance(item.get('evidenceIds'),list) and item['evidenceIds'] and set(item['evidenceIds'])<=evidence,'RESEARCH_SOURCE','Design check needs current evidence: '+key)
    require(review.get('researchDesignReviewed') is True,'RESEARCH_REVIEW','Classification and inference scope need substantive source-bound review.')
    return d

def resolve_layout(slide):
    if slide.get('layout')!='auto':return slide.get('layout')
    decision_layout=layout_for(slide)
    if decision_layout:return decision_layout
    task=slide.get('visual',{}).get('task')
    require(task in TASK_LAYOUTS,'LAYOUT_TASK','Auto layout requires an explicit scientific communication task.')
    return TASK_LAYOUTS[task]

def validate_new_plan(job,analysis,plan):
    require(plan.get('designSystem')=='modern-scientific-editorial','DESIGN_SYSTEM','New runs use the accepted design system.')
    require(plan.get('researchDesignSha256')==sha(job/'B/analysis.json'),'RESEARCH_PLAN','Reconsider narrative after current-paper classification.')
    narrative=plan.get('narrative',{})
    require(narrative.get('rationale') and narrative.get('audience') and narrative.get('centralQuestion'),
        'NARRATIVE_STRATEGY','Explain audience, central question and content-dependent sequence, not a fixed chapter list.')
    route=[]
    claims={c['id']:c for c in analysis['claims']}
    evidence={e['id']:e for e in analysis['evidence']}
    for s in plan['slides']:
        layout=resolve_layout(s)
        require(layout in GENERIC_LAYOUTS,'CASE_LAYOUT','New papers use domain-neutral layouts; historical case recipes are compatibility-only.')
        require(s.get('layoutRationale'),'LAYOUT_RATIONALE','Explain how the layout serves the scientific content.')
        record={'slideId':s['id'],'task':s.get('visual',{}).get('task'),'layout':layout,'rationale':s['layoutRationale']}
        if layout_for(s):
            validate_decision(job,{**s,'layout':layout},claims,evidence)
            record['decision']=s['visual']['designDecision']
        else:
            require(layout not in RECIPES.values(),'DESIGN_RELATION','Experimental layouts require a reviewed decision.')
        route.append(record)
    write(job/'C/layout-routing.json',{'contract':CONTRACT,'analysisSha256':sha(job/'B/analysis.json'),
        'primaryType':analysis['researchDesign']['primaryType'],'narrative':narrative,'routes':route,
        'limits':'Routing is deterministic after reviewed semantic choices. Profiles do not imply real-paper acceptance.'})
    return route
