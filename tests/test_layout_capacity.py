"""Domain-neutral capacity recovery regression tests."""
from copy import deepcopy
from pathlib import Path
import sys
import unittest
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
from studio_core.layout_capacity import recover

THEME={'slideWidthInches':40/3,'slideHeightInches':7.5}

def text(key, x,y,w,h, value='Balanced likelihood and uncertainty'):
    return dict(type='text', id=key,x=x,y=y,w=w,h=h,text=value,fontSize=22)

def slide(objects):
    return {'theme':THEME,'slides':[{'id':'example','objects':objects,'notes':'Retain this method.'}]}

def fault(key, metrics, width=400,height=60):
    return dict(slideId='example',objectId=key,code='text-overflow',
                scrollHeight=metrics,scrollWidth=width,width=width,height=height)

def do(spec, issues, policy=None):
    return recover(spec,issues,{'slides':{'example':{'splitPolicy':'review-in-C', **(policy or {})}}},
                   stage='D', scale=144, attempt=1)

class RecoveryTest(unittest.TestCase):
    def test_readable_untouched(self):
        value=slide([text('unchanged',1,1,8,.9)])
        before=deepcopy(value)
        self.assertFalse(do(value,[])['changes'])
        self.assertEqual(value,before)

    def test_vertical_grows_preserving_estimates_and_font(self):
        value=text('ci',1,2,4,.35,'置信区间 [−0.27, 0.60]；后验区间 [0.19, 0.82]')
        spec=slide([value,text('next',1,4,4,.5)])
        before=deepcopy(value)
        packet=do(spec,[fault('ci',103)])
        self.assertEqual(packet['changes'][0]['kind'],'frame-growth')
        self.assertGreater(value['h'],before['h'])
        self.assertEqual((value['text'],value['fontSize']),(before['text'],before['fontSize']))

    def test_local_reflow_moves_up_away_from_caption(self):
        value=text('cell',2,2.2,3,.5)
        spec=slide([value,text('caption',2,2.83,3,.4)])
        packet=do(spec,[fault('cell',81)])
        self.assertEqual(packet['changes'][0]['kind'],'local-reflow')
        self.assertLess(value['y'],2.2)

    def test_single_line_absolute_width_no_token_rewrite(self):
        value=text('cohort',5,2,2.1,.5,'中期模型（n = 73）')
        issue={**fault('cohort',91),'capacityMetrics':{'naturalWidth':364}}
        packet=do(slide([value]),[issue],{'singleLine':['cohort']})
        self.assertGreater(value['w'],2.1)
        self.assertEqual(value['text'],'中期模型（n = 73）')
        self.assertFalse(packet['requiresCReview'])

    def test_approved_wide_region_keeps_figure_and_caption(self):
        value=text('annotation',8.9,2.4,2,.5)
        image=dict(type='image',id='source',x=1,y=2.3,w=7.5,h=3.2,sha256='fixture')
        spec=slide([value,image])
        original=deepcopy(image)
        policy={'singleLine':['annotation'],'allowLocalMove':False,
                'approvedFrames':{'annotation':{'kind':'wide-column','frame':{'x':1,'y':1.2,'w':5,'h':.6}}}}
        issue={**fault('annotation',100),'capacityMetrics':{'naturalWidth':490}}
        packet=do(spec,[issue],policy)
        self.assertEqual(packet['changes'][0]['kind'],'wide-column')
        self.assertEqual(image,original)

    def test_capacity_fail_closed_without_space(self):
        value=text('uncertainty',1,3,4,.51)
        spec=slide([text('north',1,2.35,4,.6),value,text('south',1,3.58,4,.5)])
        before=deepcopy(spec)
        packet=do(spec,[fault('uncertainty',108)],{'splitPolicy':'keep-together','sameScreenGroups':[['north','uncertainty','south']]})
        self.assertTrue(packet['requiresCReview'])
        self.assertEqual(packet['unresolved'][0]['sameScreenGroups'],[['north','uncertainty','south']])
        self.assertEqual(spec,before)
        self.assertEqual(packet['addedPages'],0)

    def test_unrelated_qc_is_not_relaxed(self):
        spec=slide([text('science',1,3,4,.51)])
        packet=do(spec,[{**fault('science',103),'code':'text-style-mismatch'}])
        self.assertTrue(packet['requiresCReview'])
        self.assertEqual(packet['changes'],[])

if __name__=='__main__':
    unittest.main()
