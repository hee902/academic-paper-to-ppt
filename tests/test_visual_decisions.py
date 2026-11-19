"""Synthetic controls for opt-in routing, stored source parts and geometry."""
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
from studio_core.common import Blocked, write
from studio_core.research import resolve_layout
from studio_core.visual_decisions import FIELDS, VERSION, check_width, validate


def slide(layout, relation):
    return {
        'id':'probe','layout':layout,'claimIds':['c'],
        'visual':{'task':'original-figure','text':dict.fromkeys(FIELDS[layout],'source-based label'),
                  'designDecision':{'version':VERSION,'relation':relation,
                                    'readingTask':'Find the specified evidence',
                                    'fallback':'Return to planning'}},
    }


class DecisionTest(unittest.TestCase):
    def blocked(self, code, call, *args):
        with self.assertRaises(Blocked) as caught:
            call(*args)
        self.assertEqual(caught.exception.code,code)

    def test_opt_in_keeps_frozen_default(self):
        self.assertEqual(resolve_layout({'layout':'auto','visual':{'task':'original-figure'}}),'figure')
        item = slide('figure-spread','whole-figure-reading')
        item['layout'] = 'auto'
        self.assertEqual(resolve_layout(item),'figure-spread')

    def test_panel_regions_are_on_the_reviewed_parent_page(self):
        with tempfile.TemporaryDirectory() as temp:
            job = Path(temp)
            assets = {
                'original':{'page':2,'bbox':[.1,.1,.9,.9],'sourcePageImageSha256':'reviewed-page'},
                'a':{'page':2,'bbox':[.1,.1,.4,.45],'sourcePageImageSha256':'reviewed-page'},
                'b':{'page':2,'bbox':[.5,.5,.85,.85],'sourcePageImageSha256':'reviewed-page'},
            }
            item = slide('figure-focus','panel-with-context')
            item['assetId'] = 'original'
            item['visual']['designDecision'].update(parts=['a','b'],minimumReadingWidth=3)
            write(job/'A/assets.json',assets)
            validate(job,item,{}, {})
            assets['b']['bbox'][2] = .95
            write(job/'A/assets.json',assets)
            self.blocked('DESIGN_PANEL_PROVENANCE',validate,job,item,{}, {})

    def test_detail_width_conflict_returns_to_planning(self):
        item = slide('figure-focus','panel-with-context')
        item['visual']['designDecision']['minimumReadingWidth'] = 3.4
        self.blocked('RETURN_STORYBOARD',check_width,item,[
            {'type':'image','id':'overview','w':2},
            {'type':'image','id':'detail-a','w':3.3},
        ])
        check_width(item,[{'type':'image','id':'detail-a','w':3.5}])

    def test_threshold_checks_evidence_and_data_labels(self):
        item = slide('threshold-plane','joint-thresholds')
        decision = item['visual']['designDecision']
        decision['cutoffs'] = {key:{'percent':value,'evidenceId':'source'} for key,value in
                               [('xHigh',15),('yLow',20),('yHigh',70)]}
        item['visual']['text'].update(xHigh='Top 15%',yLow='< 20%',yHigh='> 70%')
        claims = {'c':{'evidenceIds':['source'],'quantities':[
            {'value':v,'evidenceId':'source'} for v in (15,20,70)]}}
        validate(None,item,claims,{'source':{}})
        item['visual']['text']['yHigh'] = '> 15%'
        self.blocked('DESIGN_THRESHOLD',validate,None,item,claims,{'source':{}})

    def test_metric_text_checks_pair_not_whole_slide_value_set(self):
        item = slide('metric-table','metric-by-group')
        cells = {f'm{row}{i}':{'claimId':'c','quantityIndices':[0,1]}
                 for row in 'ABCD' for i in (1,2)}
        item['visual']['designDecision']['metricCells'] = cells
        item['visual']['text'].update(dict.fromkeys(cells,'0.42 ± 0.07'))
        claims = {'c':{'quantities':[{'value':v} for v in (.42,.07)]}}
        validate(None,item,claims,{})
        item['visual']['text']['mD2'] = '0.07 ± 0.42'
        self.blocked('DESIGN_METRIC_VALUE',validate,None,item,claims,{})


if __name__ == '__main__':
    unittest.main()
