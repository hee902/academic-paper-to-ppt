"""Bounded B-only maintenance guard, independent of v0.2 story/visual contracts.

Only explicit within-group test and grading-procedure identities are covered.
Literal source checking is not semantic entailment or automatic role inference.
"""
import re
from .common import require

_WITHIN=re.compile(r'组内|within[- ]group',re.I)
_GRADING=re.compile(r'评分者一致|评分抽查|inter[- ]rater agreement|grading (?:audit|check)',re.I)
_BETWEEN=re.compile(r'组间|between[- ]group|(?:干预|处理|实验).{0,4}(?:相对|对比|versus|vs\.?)[ \t]*(?:等待|对照|控制)',re.I)
_EFFECT=re.compile(r'关联|相关|效应|因果|回归|association|causal|regression|treatment effect',re.I)

def role_of(quantity):
    sem=quantity.get('semantics',{})
    require(isinstance(sem,dict),'QUANTITY_COMPARISON_FORMAT','Optional quantity semantics must be an object.')
    metric=sem.get('metric','')
    require(isinstance(metric,str),'QUANTITY_COMPARISON_FORMAT','An explicit metric identity must be text.')
    return 'within-group-test' if _WITHIN.search(metric) else 'measurement-procedure' if _GRADING.search(metric) else None

def pending_comparisons(claim,evidence):
    return [dict(quantityId=q.get('id'),role=role_of(q),status='pending',reason='',doesNotImply='',
                 quantity={k:q.get(k) for k in ('value','unit','semantics')},
                 source=dict(evidenceId=q.get('evidenceId'),page=evidence.get(q.get('evidenceId'),{}).get('page'),quote=''))
            for q in claim.get('quantities',[]) if role_of(q)]

def check_comparisons(analysis,review):
    from .contracts import normalized
    evidence={e['id']:e for e in analysis['evidence']}
    reviewed={c['id']:c for c in review.get('claims',[])};records=[]
    for claim in analysis['claims']:
        checks=reviewed.get(claim['id'],{}).get('quantityComparisons',[])
        require(isinstance(checks,list) and all(isinstance(x,dict) for x in checks),'QUANTITY_COMPARISON_REVIEW','Per-quantity source reviews must be a list of objects.')
        byid={c.get('quantityId'):c for c in checks}
        require(len(byid)==len(checks) and set(byid)<={q.get('id') for q in claim.get('quantities',[])},
                'QUANTITY_COMPARISON_REVIEW','Review distinct actual quantities of the cited claim.')
        for q in claim.get('quantities',[]):
            role=role_of(q);r=byid.get(q.get('id'))
            if r:
                require(r.get('role') in ('within-group-test','measurement-procedure'),'QUANTITY_COMPARISON_ROLE','This maintenance check covers only two explicit roles.')
                require(role is None or role==r['role'],'QUANTITY_COMPARISON_CONTRADICTION','Review role contradicts the quantity identity.')
                role=r['role']
            if not role:continue
            require(isinstance(q.get('id'),str) and q['id'],'QUANTITY_COMPARISON_SOURCE','Relevant quantities require a stable ID.')
            sem=q.get('semantics',{});comparison=sem.get('comparison','')
            require(isinstance(comparison,str),'QUANTITY_COMPARISON_FORMAT','The comparison must be text.')
            unknown=not comparison.strip() or bool(re.match(r'not-reported\b|未报告|未确定',comparison,re.I))
            na=bool(re.match(r'not-applicable\b|不适用',comparison,re.I))
            conflict=(_BETWEEN.search(comparison) if role=='within-group-test' else _EFFECT.search(comparison)) if not (unknown or na) else False
            require(not conflict and not (role=='within-group-test' and na),'QUANTITY_COMPARISON_CONTRADICTION',claim['id']+'/'+q['id']+': incompatible test/procedure comparison.')
            require(r and r.get('status')=='source-supported' and r.get('reason') and r.get('doesNotImply'),
                    'QUANTITY_COMPARISON_REVIEW','Read the source for this quantity; claim-wide approval is insufficient.')
            require(r.get('quantity')=={k:q.get(k) for k in ('value','unit','semantics')},'QUANTITY_COMPARISON_REVIEW_STALE','Quantity identity changed after review.')
            ev=evidence[q['evidenceId']];src=r.get('source',{});quote=src.get('quote','')
            require(ev.get('kind')=='text' and src.get('evidenceId')==q['evidenceId'] and src.get('page')==ev.get('page')
                    and len(normalized(quote))>=8 and normalized(quote) in normalized(ev.get('quote','')),
                    'QUANTITY_COMPARISON_SOURCE','Use the exact quantity source text and PDF page; image-only evidence cannot borrow a generic quote.')
            cue=_WITHIN if role=='within-group-test' else re.compile(r'inter[- ]rater|grad(?:ed|ing)|评分|一致',re.I)
            require(cue.search(quote),'QUANTITY_COMPARISON_SOURCE','The source quote must identify the reviewed comparison/procedure.')
            require(not unknown,'QUANTITY_COMPARISON_UNRESOLVED','Do not approve an unresolved critical comparison.')
            records.append(dict(claimId=claim['id'],quantityId=q['id'],role=role,page=ev['page']))
    return records
