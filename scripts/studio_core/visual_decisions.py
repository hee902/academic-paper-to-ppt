"""Opt-in decision recipes for the existing editorial compiler."""
import re
from decimal import Decimal

from .common import read, require

VERSION = 'scientific-relations-v1'
RECIPES = {
    'publication-identity': 'journal-cover',
    'paired-branches': 'paired-branches',
    'metric-by-group': 'metric-table',
    'whole-figure-reading': 'figure-spread',
    'panel-with-context': 'figure-focus',
    'parallel-panels': 'figure-pair',
    'joint-thresholds': 'threshold-plane',
}
FIELDS = {
    'journal-cover': ('originalTitle', 'byline', 'journal', 'researchQuestion'),
    'paired-branches': ('shared', 'domainA', 'domainB', 'branchA', 'branchB',
                        'detailA', 'detailB', 'resultA', 'resultB', 'boundary'),
    'metric-table': ('headerA', 'headerB', 'headerC', 'rowA', 'rowB', 'rowC', 'rowD',
                     'mA1', 'mA2', 'mB1', 'mB2', 'mC1', 'mC2', 'mD1', 'mD2', 'boundary'),
    'figure-spread': ('readingLabel', 'readingSteps', 'boundary'),
    'figure-focus': ('overview', 'panelA', 'panelB', 'guideA', 'guideB', 'boundary'),
    'figure-pair': ('panelA', 'panelB', 'boundary'),
    'threshold-plane': ('xTitle', 'yTitle', 'xHigh', 'yHigh', 'yLow', 'highZone',
                        'lowZone', 'middle', 'boundary'),
}


def layout_for(slide):
    decision = slide.get('visual', {}).get('designDecision')
    if decision is None:
        return None
    require(isinstance(decision, dict) and decision.get('version') == VERSION
            and isinstance(decision.get('relation'),str) and decision['relation'] in RECIPES,
            'DESIGN_RELATION', 'Unknown experimental relation.')
    return RECIPES[decision['relation']]


def validate(job, slide, claims, evidence):
    layout = layout_for(slide)
    require(layout == slide['layout'], 'DESIGN_RELATION', 'Explicit layout conflicts with the design decision.')
    visual = slide['visual']
    decision = visual['designDecision']
    text = visual.get('text', {})
    require(all(text.get(key) for key in FIELDS[layout]), 'DESIGN_CONTENT', 'Missing visible scientific label.')
    require(all(isinstance(decision.get(key), str) and decision[key].strip()
                for key in ('readingTask', 'fallback')), 'DESIGN_REVIEW', 'Record a reading task and fallback.')
    if layout == 'journal-cover':
        doi = decision.get('publicationDoi', '')
        page = read(job/'A/paper.json')['pages'][0]['text']
        require(isinstance(doi,str) and re.fullmatch(r'10\.\d{4,9}/[-.a-zA-Z0-9]+', doi) and doi in page,
                'DESIGN_BIBLIOGRAPHY', 'Publication DOI must appear in the original title page.')
    if layout == 'metric-table':
        cells = decision.get('metricCells', {})
        keys = {f'm{row}{column}' for row in 'ABCD' for column in (1,2)}
        require(isinstance(cells,dict) and set(cells) == keys and all(isinstance(ref,dict) for ref in cells.values()),
                'DESIGN_METRIC_SOURCE', 'Bind both numbers in every metric cell.')
        for key, ref in cells.items():
            cid = ref.get('claimId')
            positions = ref.get('quantityIndices', [])
            require(cid in slide['claimIds'] and isinstance(positions,list) and len(positions) == 2,
                    'DESIGN_METRIC_SOURCE', 'A metric and its reported dispersion need a reviewed source pair.')
            quantities = claims[cid].get('quantities', [])
            require(all(type(pos) is int and 0 <= pos < len(quantities) for pos in positions),
                    'DESIGN_METRIC_SOURCE', 'Invalid source positions for metric and dispersion.')
            visible = re.fullmatch(r'\s*([0-9.]+)\s*±\s*([0-9.]+)\s*', text[key])
            require(visible and tuple(map(Decimal,visible.groups()))
                    == tuple(Decimal(str(quantities[pos]['value'])) for pos in positions),
                    'DESIGN_METRIC_VALUE', 'Metric text differs from its declared mean and dispersion pair.')
    if layout in ('figure-spread', 'figure-focus', 'figure-pair'):
        assets = read(job/'A/assets.json')
        parent_id = slide.get('assetId')
        require(parent_id in assets, 'DESIGN_SOURCE_PARENT', 'Use a reviewed original figure.')
        parent = assets[parent_id]
        parts = decision.get('parts', [])
        require(isinstance(parts,list) and all(isinstance(part,str) for part in parts),
                'DESIGN_PANELS', 'Specify source region IDs as strings.')
        count_ok = (not parts if layout == 'figure-spread' else len(parts) == 2 if layout == 'figure-focus'
                    else len(parts) in (2, 3))
        require(count_ok and len(parts) == len(set(parts)), 'DESIGN_PANELS', 'Specify distinct reviewed source regions.')
        for part in parts:
            asset = assets.get(part, {})
            l, t, r, b = parent['bbox']
            x0, y0, x1, y1 = asset.get('bbox', [0, 0, 0, 0])
            require(asset.get('page') == parent['page'] and asset.get('sourcePageImageSha256') == parent['sourcePageImageSha256']
                    and l <= x0 < x1 <= r and t <= y0 < y1 <= b, 'DESIGN_PANEL_PROVENANCE',
                    'Panel footprint or source page does not match the reviewed parent.')
        need = decision.get('minimumReadingWidth')
        require(type(need) in (int, float) and 0 < need < 13, 'DESIGN_READING_WIDTH',
                'Declare the minimum width for the required printed evidence.')
    if layout == 'threshold-plane':
        axes = decision.get('cutoffs', {})
        require(isinstance(axes,dict) and all(isinstance(axes.get(key,{}),dict) for key in ('xHigh','yLow','yHigh')),
                'DESIGN_THRESHOLD', 'Require a source record for each cutoff.')
        values = []
        bound = {e for cid in slide['claimIds'] for e in claims[cid]['evidenceIds']}
        for key in ('xHigh', 'yLow', 'yHigh'):
            entry = axes.get(key, {})
            value = entry.get('percent')
            locator = entry.get('evidenceId')
            require(type(value) in (int, float) and 0 < value < 100 and isinstance(locator,str) and locator in bound
                    and locator in evidence, 'DESIGN_THRESHOLD', 'Require source-bound percent cutoffs.')
            require(any(q['evidenceId'] == locator and Decimal(str(q['value'])) == Decimal(str(value))
                        for cid in slide['claimIds'] for q in claims[cid].get('quantities', []))
                    and re.search(rf'(?<![\d.]){re.escape(str(value))}\s*%', text[key]),
                    'DESIGN_THRESHOLD', 'Compare the geometric threshold with the reviewed visible value and evidence.')
            values.append(value)
        require(values[1] < values[2], 'DESIGN_THRESHOLD', 'Low score must precede high score.')


def check_width(slide, objects):
    decision = slide['visual']['designDecision']
    width = decision.get('minimumReadingWidth')
    if width is None:
        return
    detail = [obj for obj in objects if obj['type'] == 'image' and obj['id'].startswith('detail-')]
    figures = detail or [obj for obj in objects if obj['type'] == 'image']
    require(figures and all(obj['w'] >= width for obj in figures), 'RETURN_STORYBOARD',
            f'{slide["id"]}: the required source details do not fit. {decision["fallback"]}')


def compose(slide, palette, muted, T, L, R, image, fact, objects):
    kind = slide['layout']
    dec = slide['visual']['designDecision']
    green, rule, wash = palette['green'], palette['rule'], 'E5EEE8'
    if kind == 'journal-cover':
        L('publication-rule', .83, 1.04, 12.47, 1.04, green, 1.0)
        fact('journal', 8.0, .46, 4.45, .32, 14, role='secondary', align='right', fontFace='Arial')
        T('cover-title', slide['title'], .83, 1.55, 11.65, 2.00, 48, 'cover', bold=True)
        fact('originalTitle', .88, 3.76, 11.25, .98, 21, role='secondary', fontFace='Georgia')
        fact('byline', .88, 4.96, 11.25, .37, 18, role='secondary', color=muted)
        L('question-rule', .88, 5.86, 12.47, 5.86, rule, .8)
        fact('researchQuestion', .89, 5.99, 11.4, .58, 22, color=green)
        T('publication-doi', 'DOI  ' + dec['publicationDoi'], .89, 7.08, 10.5, .24, 12,
          'caption', fontFace='Arial', color=muted)
    elif kind == 'paired-branches':
        R('common-strip', .78, 1.76, 11.77, .64, wash)
        fact('shared', 1.04, 1.86, 11.22, .41, 21, bold=True, align='center')
        L('branch-post', 6.67, 2.40, 6.67, 2.69, green)
        L('branch-rail', 3.65, 2.69, 9.68, 2.69, green)
        for x in (3.65, 9.68):
            L('branch-stem-'+str(x), x, 2.69, x, 2.99, green, 1, arrow=True)
        for i, suffix in enumerate(('A', 'B')):
            x = .86 + i * 6.02
            fact('domain'+suffix, x, 3.05, 5.56, .38, 21, bold=True, align='center')
            L('domain-rule-'+suffix, x, 3.57, x+5.56, 3.57, rule)
            fact('branch'+suffix, x, 3.78, 5.56, .60, 19, role='secondary', align='center')
            fact('detail'+suffix, x, 4.54, 5.56, .63, 18, role='secondary', align='center')
            fact('result'+suffix, x, 5.36, 5.56, .54, 26, bold=True, align='center', color=green)
        fact('boundary', .85, 6.56, 11.65, .38, 15, role='secondary', color=muted)
    elif kind == 'metric-table':
        R('header-band', .85, 1.94, 11.60, .63, wash)
        for i, suffix in enumerate(('A','B','C')):
            fact('header'+suffix, (1.1, 5.15, 9.13)[i], 2.05, (3.6, 3.4, 2.9)[i], .37, 20, bold=True)
        for i, row in enumerate(('A','B','C','D')):
            y = 2.76 + i*.78
            fact('row'+row, 1.12, y, 3.8, .40, 21, bold=i in (0,2))
            for j in (1,2):
                fact(f'm{row}{j}', (5.15,9.13)[j-1], y, 3.0, .42, 24, fontFace='Arial')
            L('row-rule-'+row, 1.0, y+.58, 12.3, y+.58, rule, 1 if i==1 else .5)
        fact('boundary', .95, 6.29, 11.36, .53, 18, role='secondary', color=muted)
    elif kind == 'figure-spread':
        image(slide['assetId'], (.71, 1.67, 8.76, 5.28))
        L('reading-rule', 9.55, 2.05, 9.55, 6.21, rule, 1)
        fact('readingLabel', 9.80, 2.10, 2.68, .52, 20, bold=True)
        fact('readingSteps', 9.80, 2.79, 2.68, 2.13, 18, role='secondary')
        fact('boundary', 9.80, 5.20, 2.68, 1.07, 15, role='secondary', color=muted)
    elif kind == 'figure-focus':
        fact('overview', .82, 2.04, 2.64, .60, 16, role='secondary', bold=True)
        image(slide['assetId'], (.78, 2.82, 2.45, 2.18), 'overview-original')
        L('figure-reading-rule', 3.42, 1.83, 3.42, 5.98, rule)
        for i, suffix in enumerate(('A','B')):
            x = 3.66+i*4.51
            fact('panel'+suffix, x, 1.78, 4.20, .43, 20, bold=True)
            image(dec['parts'][i], (x, 2.31, 4.12, 3.13), 'detail-'+suffix)
            fact('guide'+suffix, x, 5.47, 4.12, .64, 17, role='secondary')
        fact('boundary', .84, 6.39, 11.61, .55, 16, role='secondary', color=muted)
    elif kind == 'figure-pair':
        for i, suffix in enumerate(('A','B')):
            x = .80+i*6.00
            fact('panel'+suffix, x, 1.88, 5.63, .40, 20, bold=True)
            image(dec['parts'][i], (x, 2.39, 5.62, 3.07), 'detail-'+suffix)
        if len(dec['parts']) == 3:
            image(dec['parts'][2], (3.96, 5.51, 5.45, .80), 'original-shared-key')
        fact('boundary', .87, 6.47, 11.60, .40, 17, role='secondary', color=muted)
    elif kind == 'threshold-plane':
        x, y, w, h = 2.55, 2.31, 6.41, 3.30
        cut = {key: item['percent']/100 for key,item in dec['cutoffs'].items()}
        zone_x = x+w*(1-cut['xHigh'])
        high_h, low_h = h*(1-cut['yHigh']), h*cut['yLow']
        R('threshold-background', x, y, w, h, 'EEF0EB')
        R('priority-column', zone_x, y, w*cut['xHigh'], h, 'D8E3DE')
        R('high-zone', zone_x, y, w*cut['xHigh'], high_h, '2D5F85')
        R('low-zone', zone_x, y+h-low_h, w*cut['xHigh'], low_h, '9B3E38')
        L('x-axis', x, y+h, x+w, y+h, palette['ink'], 1.1, arrow=True)
        L('y-axis', x, y, x, y+h, palette['ink'], 1.1)
        L('y-high-line', x, y+high_h, x+w, y+high_h, '859891', .75)
        L('y-low-line', x, y+h-low_h, x+w, y+h-low_h, '859891', .75)
        L('x-high-line', zone_x, y, zone_x, y+h, '859891', .75)
        fact('yTitle', .85, 1.78, 8.18, .39, 19, bold=True)
        fact('yHigh', .80, y+.12, 1.49, .37, 17, role='secondary', align='right')
        fact('yLow', .80, y+h-.36, 1.49, .37, 17, role='secondary', align='right')
        fact('xTitle', x, 5.95, 5.39, .38, 19, bold=True)
        fact('xHigh', 7.89, 5.95, 1.38, .38, 17, role='secondary', align='right')
        fact('highZone', 9.32, y+.01, 3.18, .64, 18, role='secondary', bold=True, color='2D5F85')
        fact('middle', 9.32, y+1.27, 3.18, .65, 17, role='secondary', color=muted)
        fact('lowZone', 9.32, y+h-.63, 3.18, .61, 18, role='secondary', bold=True, color='9B3E38')
        fact('boundary', .85, 6.62, 11.63, .30, 15, role='secondary', color=muted)
    check_width(slide, objects)
