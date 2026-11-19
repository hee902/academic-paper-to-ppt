"""Source-bound synthetic evidence tasks, independent of the Noetel replay."""
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest

from PIL import Image
from pptx import Presentation
from pptx.util import Inches

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
from studio_core import evidence_preservation as guard
from studio_core.common import Blocked, read, sha, write


class PreservationTests(unittest.TestCase):
    def setUp(self):
        self.temp = TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.job = Path(self.temp.name)
        for name in ('A', 'B', 'C', 'D', 'E', 'F'):
            (self.job / name).mkdir()
        self.picture = self.job / 'A/full.png'
        Image.new('RGB', (500, 250), '#a0a0af').save(self.picture)
        self.asset_hash = sha(self.picture)
        self.rows = [
            ('network', 'Against usual care: g −0.40 [−0.65, −0.15], 95% CrI'),
            ('regression', 'Adjusted rate ratio 0.82, 95% CI [0.65, 1.03]'),
            ('experiment', 'Group X versus Y, change at 8 weeks, 120 participants'),
        ]
        self.figure_ids = ('band', 'panels')
        evidence = [{'id': key} for key, _ in self.rows]
        evidence += [{'id': key, 'assetId': key} for key in self.figure_ids]
        write(self.job/'run.json', {'experimentalEvidencePreservation':guard.VERSION})
        write(self.job/'B/analysis.json', {'evidence':evidence, 'claims':[
            {'id':item['id'], 'evidenceIds':[item['id']]} for item in evidence]})
        write(self.job/'B/review.json', {})
        write(self.job/'C/review.json', {})
        write(self.job/'A/assets.json', {key:{'sha256':self.asset_hash} for key in self.figure_ids})
        slides = [{'id': key, 'title': 'Study', 'body': [text], 'claimIds': [key]} for key, text in self.rows]
        slides += [{'id':key, 'title':'Study', 'body':[], 'claimIds':[key], 'assetId':key} for key in self.figure_ids]
        write(self.job/'C/plan.json', {'slides':slides})
        self.items = [self.item(key, dict(kind='text', exactText=text)) for key, text in self.rows]
        for key, features in (('band', ['line','confidence band','tick labels']),
                              ('panels', ['both panels','legend','shared scale'])):
            self.items.append(self.item(key, dict(kind='whole-source-asset', assetId=key,
                                                  minimumWidth=7, requiredFeatures=features,
                                                  assetSha256=self.asset_hash)))
        self.bind_contract()
        self.spec = {'theme':{'slideWidthInches':13.333, 'slideHeightInches':7.5}, 'slides':[]}
        for key, text in self.rows:
            self.spec['slides'].append(dict(id=key, objects=[
                dict(id='evidence', type='text', text=text, x=1, y=2, w=9, h=1)]))
        for key in self.figure_ids:
            self.spec['slides'].append(dict(id=key, objects=[
                dict(id='figure', type='image', assetId=key, sha256=self.asset_hash,
                     path=str(self.picture), x=1, y=2, w=8, h=4)]))
        self.write_spec()

    def item(self, key, carrier):
        return dict(id=key, claimId=key, slideId=key, evidenceIds=[key],
                    priority='required-visible', carrier=carrier,
                    rationale='Synthetic source-grounded scientific task', fallback='Return to C and split if needed.')

    def bind_contract(self):
        binding = {key:sha(self.job/file) for key,file in zip(guard.SOURCE_FIELDS, guard.SOURCE_FILES)}
        write(self.job/'C/evidence-preservation.json', dict(version=guard.VERSION, reviewer='synthetic fixture',
              items=self.items, **binding))

    def write_spec(self):
        write(self.job/'D/deck-spec.json', self.spec)

    def assert_blocked(self, code, function):
        with self.assertRaises(Blocked) as error:
            function(self.job)
        self.assertEqual(error.exception.code, code)

    def test_five_independent_scientific_tasks(self):
        self.assertEqual([r['id'] for r in guard.design_carriers(self.job)],
                         ['network','regression','experiment','band','panels'])

    def test_notes_do_not_satisfy_visible_comparison(self):
        plan = read(self.job/'C/plan.json')
        plan['slides'][0]['notes'] = plan['slides'][0]['body'].pop()
        write(self.job/'C/plan.json', plan)
        self.bind_contract()
        self.assert_blocked('PRESERVATION_PLAN', guard.contract)

    def test_unbound_source_and_stale_review(self):
        self.items[0]['evidenceIds'] = ['regression']
        self.bind_contract()
        self.assert_blocked('PRESERVATION_SOURCE', guard.contract)
        write(self.job/'B/review.json', {'edited':True})
        self.assert_blocked('PRESERVATION_STALE', guard.contract)

    def test_d_drops_interval_or_replaces_compared_group(self):
        for idx, bad in ((0, 'Against usual care: g −0.40'), (2, 'Group Y versus X, change at 8 weeks, 120 participants')):
            with self.subTest(page=idx):
                obj = self.spec['slides'][idx]['objects'][0]
                original = obj['text']
                obj['text'] = bad
                self.write_spec()
                self.assert_blocked('PRESERVATION_MISSING', guard.design_carriers)
                self.assertEqual(read(self.job/'D/evidence-preservation.json')['status'], 'replan-required')
                obj['text'] = original

    def test_d_uncertainty_words_cannot_replace_original_curve(self):
        self.spec['slides'][3]['objects'][0].update(type='text', text='Uncertainty exists')
        self.write_spec()
        self.assert_blocked('PRESERVATION_MISSING', guard.design_carriers)

    def test_d_panel_substitution_and_capacity_conflict(self):
        obj = self.spec['slides'][4]['objects'][0]
        obj['assetId'] = 'one-panel-only'
        self.write_spec()
        self.assert_blocked('PRESERVATION_MISSING', guard.design_carriers)
        obj.update(assetId='panels', w=6, h=3)
        self.write_spec()
        self.assert_blocked('PRESERVATION_CAPACITY', guard.design_carriers)
        obj.update(w=8, h=3)
        self.write_spec()
        self.assert_blocked('PRESERVATION_CAPACITY', guard.design_carriers)

    def make_pptx(self, crop=False):
        deck = Presentation()
        for row in self.spec['slides']:
            page = deck.slides.add_slide(deck.slide_layouts[6])
            for obj in row['objects']:
                box = [Inches(obj[axis]) for axis in ('x','y','w','h')]
                if obj['type'] == 'image':
                    shape = page.shapes.add_picture(str(self.picture), *box)
                    if crop and row['id'] == 'panels':
                        shape.crop_right = .2
                else:
                    shape = page.shapes.add_textbox(*box)
                    shape.text = obj['text']
                shape.name = obj['id']
        deck.save(self.job/'E/presentation.pptx')

    def test_e_native_asset_identity_geometry_and_crop(self):
        self.make_pptx()
        self.assertEqual(len(guard.native_carriers(self.job)), 5)
        self.make_pptx(crop=True)
        self.assert_blocked('PRESERVATION_NATIVE', guard.native_carriers)

    def test_f_stale_pixels_and_pending_are_blocking(self):
        self.make_pptx()
        png = self.job / 'F/render.png'
        png.write_bytes(self.picture.read_bytes())
        pdf = self.job / 'F/dummy.pdf'
        pdf.write_bytes(b'synthetic export hash')
        write(self.job/'F/qa-report.json', dict(
            specSha256=sha(self.job/'D/deck-spec.json'), pptxSha256=sha(self.job/'E/presentation.pptx'),
            pdf='F/dummy.pdf', pdfSha256=sha(pdf), slides=[
                dict(slideId=i['id'], image='F/render.png', imageSha256=self.asset_hash) for i in self.items]))
        packet = guard.render_packet(self.job)
        self.assert_blocked('PRESERVATION_REVIEW', guard.review_render)
        packet['reviewer'] = 'fixture reviewer'
        write(self.job/'F/evidence-preservation-review.json', packet)
        self.assert_blocked('PRESERVATION_REVIEW', guard.review_render)
        for item in packet['items']:
            item.update(status='pass', reason='fixture confirms exact carriers')
        write(self.job/'F/evidence-preservation-review.json', packet)
        guard.review_render(self.job)
        png.write_bytes(b'changed')
        self.assert_blocked('PRESERVATION_RENDER', guard.review_render)

    def test_default_off(self):
        write(self.job/'run.json', {})
        self.assertFalse(guard.active(self.job))


if __name__ == '__main__':
    unittest.main()
