"""Read the model's inputs from an Excel workbook, and write a blank template.

Lets anyone drive the twin from a spreadsheet instead of editing config.py.
Every sheet is optional: whatever is missing falls back to the source dataset.
"""
import os, warnings
warnings.filterwarnings('ignore')
import openpyxl
from openpyxl.styles import Font, PatternFill, Alignment, Border, Side
import config as C, engine

HDR = Font(name='Arial', size=10, bold=True, color='FFFFFF')
HDRF = PatternFill('solid', fgColor='2F4F4F')
BLUE = Font(name='Arial', size=10, color='0000FF')
YEL = PatternFill('solid', fgColor='FFFF00')
BLACK = Font(name='Arial', size=10)
SUB = Font(name='Arial', size=10, italic=True, color='555555')
TITLE = Font(name='Arial', size=13, bold=True)
th = Side(style='thin', color='BFBFBF'); BOX = Border(left=th, right=th, top=th, bottom=th)

SHEETS = ('Component arrivals', 'Finished pipeline', 'Demand', 'Capacity',
          'Commercial', 'Recovery')


def _head(ws, labels, row=1, widths=None):
    for j, l in enumerate(labels, start=1):
        c = ws.cell(row=row, column=j, value=l)
        c.font, c.fill, c.border = HDR, HDRF, BOX
        c.alignment = Alignment(horizontal='center', wrap_text=True)
    if widths:
        for j, w in enumerate(widths, start=1):
            ws.column_dimensions[openpyxl.utils.get_column_letter(j)].width = w


def _editable(ws, r, values):
    for j, v in enumerate(values, start=1):
        c = ws.cell(row=r, column=j, value=v)
        c.border = BOX
        if j == 1:
            c.font = BLACK
        else:
            c.font, c.fill = BLUE, YEL


def write_template(path):
    """Blank-but-prefilled workbook. Yellow cells are the ones to edit."""
    wb = openpyxl.Workbook()

    ws = wb.active; ws.title = 'Read me'
    ws.column_dimensions['A'].width = 106
    msg = [
        ('ABC digital twin - inputs workbook', TITLE),
        ('Edit the yellow cells, save, and upload this file in the app. '
         'Anything you leave alone keeps the source value.', SUB), ('', None),
        ('Component arrivals  units of each component reaching the ABC plant, by day', BLACK),
        ('Finished pipeline   finished packs already in transit, by the day they reach the customer', BLACK),
        ('Demand              packs due per segment, per day', BLACK),
        ('Capacity            packs ABC can build per day', BLACK),
        ('Commercial          prices, margins, penalties, the ring-fenced commitment', BLACK),
        ('Recovery            what each recovery option can do, how fast, and at what cost', BLACK), ('', None),
        ('Days outside the planning horizon are allowed. An arrival after the last day simply', BLACK),
        ('cannot help the plan, which is itself a finding worth seeing.', BLACK),
    ]
    for i, (t, f) in enumerate(msg, start=1):
        c = ws.cell(row=i, column=1, value=t)
        if f: c.font = f

    ws = wb.create_sheet('Component arrivals')
    _head(ws, ['Day'] + C.COMPONENTS, widths=[10, 14, 14, 14])
    for i, (d, v) in enumerate(sorted(C.COMPONENT_ARRIVALS.items()), start=2):
        _editable(ws, i, [d] + [v.get(c, 0) for c in C.COMPONENTS])

    ws = wb.create_sheet('Finished pipeline')
    _head(ws, ['Day', 'Packs reaching the customer'], widths=[10, 28])
    for i, (d, v) in enumerate(sorted(C.FINISHED_PIPELINE.items()), start=2):
        _editable(ws, i, [d, v])

    ws = wb.create_sheet('Demand')
    segs = list(C.SEGMENTS)
    _head(ws, ['Day'] + [C.SEGMENTS[s]['label'] for s in segs], widths=[10, 16, 18, 16])
    dem = C.demand_table()
    for i, d in enumerate(C.HORIZON, start=2):
        _editable(ws, i, [d] + [dem[s][d] for s in segs])

    ws = wb.create_sheet('Capacity')
    _head(ws, ['Day', 'Packs per day'], widths=[10, 18])
    for i, d in enumerate(C.HORIZON, start=2):
        _editable(ws, i, [d, C.BUILD_CAPACITY])

    ws = wb.create_sheet('Commercial')
    _head(ws, ['Parameter', 'Value', 'Note'], widths=[34, 14, 72])
    rows = [('Pack size (kWh)', C.PACK_KWH, 'Mid-size BEV pack.')]
    for s in segs:
        g = C.SEGMENTS[s]
        rows += [
            (f'{s} price per kWh', g['price_per_kwh'], 'BNEF 2026 Battery Price Survey.'),
            (f'{s} contribution margin', g['margin'], 'Fraction of price, e.g. 0.12 for 12%.'),
            (f'{s} delay penalty per day', g['penalty_pct_per_day'],
             'Fraction of price per unit per day late.'),
            (f'{s} tier-1 minimum packs', g['tier1_minimum'],
             'Ring-fenced commitment. A shortfall is escalated, never relaxed.'),
            (f'{s} lost share at end', g['lost_share'],
             'Share of packs still owed on the last day that the customer will not wait for.'),
            (f'{s} strategic weight per pack', g['strategic_weight'],
             'Tier 3 priority set by Supply Planning with Sales. Not money: excluded from all financials.'),
        ]
    for i, (a, b, n) in enumerate(rows, start=2):
        _editable(ws, i, [a, b])
        c = ws.cell(row=i, column=3, value=n); c.font = SUB; c.border = BOX

    ws = wb.create_sheet('Recovery')
    _head(ws, ['Option', 'Maximum', 'Lead days', 'Cost per unit', 'Enabled (1/0)'],
          widths=[26, 13, 13, 15, 15])
    _editable(ws, 2, ['Air freight', C.RECOVERY['air']['max_kits'],
                      C.RECOVERY['air']['lead_days'],
                      C.RECOVERY['air']['premium_per_kit'], 1])
    _editable(ws, 3, ['Alternate supplier', C.RECOVERY['alternate']['max_kits'],
                      C.RECOVERY['alternate']['lead_days'],
                      C.RECOVERY['alternate']['premium_per_kit'], 1])
    _editable(ws, 4, ['Overtime', C.RECOVERY['overtime']['extra_per_day'], 0,
                      C.RECOVERY['overtime']['cost_per_pack'], 1])
    _editable(ws, 5, ['Reposition stock', C.RECOVERY['reposition']['max_packs'],
                      C.RECOVERY['reposition']['lead_days'],
                      C.RECOVERY['reposition']['cost_per_pack'], 1])
    wb.save(path)
    return path


def _num(v, default=None):
    try:
        return float(v)
    except (TypeError, ValueError):
        return default


def read_inputs(src):
    """Read an uploaded workbook. Returns (inputs, commercial, messages)."""
    wb = openpyxl.load_workbook(src, data_only=True)
    inp = engine.base_inputs()
    msgs = []
    segs = list(C.SEGMENTS)

    if 'Component arrivals' in wb.sheetnames:
        arr = {}
        for row in wb['Component arrivals'].iter_rows(min_row=2, values_only=True):
            d = _num(row[0])
            if d is None:
                continue
            arr[int(d)] = {c: int(_num(row[i + 1], 0)) for i, c in enumerate(C.COMPONENTS)}
        if arr:
            inp['arrivals'] = arr
            msgs.append(f'component arrivals: {len(arr)} rows')

    if 'Finished pipeline' in wb.sheetnames:
        pipe = {}
        for row in wb['Finished pipeline'].iter_rows(min_row=2, values_only=True):
            d, q = _num(row[0]), _num(row[1], 0)
            if d is not None:
                pipe[int(d)] = int(q)
        if pipe:
            inp['pipeline'] = pipe
            msgs.append(f'finished pipeline: {len(pipe)} rows')

    if 'Demand' in wb.sheetnames:
        dem = {s: {d: 0 for d in C.HORIZON} for s in segs}
        n = 0
        for row in wb['Demand'].iter_rows(min_row=2, values_only=True):
            d = _num(row[0])
            if d is None or int(d) not in C.HORIZON:
                continue
            for i, s in enumerate(segs):
                dem[s][int(d)] = int(_num(row[i + 1], 0))
            n += 1
        if n:
            inp['demand'] = dem
            msgs.append(f'demand: {n} days')

    if 'Capacity' in wb.sheetnames:
        cap = {}
        for row in wb['Capacity'].iter_rows(min_row=2, values_only=True):
            d, q = _num(row[0]), _num(row[1])
            if d is not None and q is not None and int(d) in C.HORIZON:
                cap[int(d)] = int(q)
        if cap:
            for d in C.HORIZON:
                cap.setdefault(d, C.BUILD_CAPACITY)
            inp['capacity'] = cap
            msgs.append(f'capacity: {len(cap)} days')

    commercial = {}
    if 'Commercial' in wb.sheetnames:
        for row in wb['Commercial'].iter_rows(min_row=2, values_only=True):
            name, v = row[0], _num(row[1])
            if not name or v is None:
                continue
            commercial[str(name).strip()] = v
        if commercial:
            msgs.append(f'commercial: {len(commercial)} parameters')

    if 'Recovery' in wb.sheetnames:
        keymap = {'air freight': 'air', 'alternate supplier': 'alternate',
                  'overtime': 'overtime', 'reposition stock': 'reposition'}
        for row in wb['Recovery'].iter_rows(min_row=2, values_only=True):
            key = keymap.get(str(row[0]).strip().lower()) if row[0] else None
            if not key:
                continue
            mx, lead, cost, on = (_num(row[1]), _num(row[2]), _num(row[3]), _num(row[4], 1))
            r = inp['recovery'][key]
            r['enabled'] = bool(on)
            if key == 'overtime':
                if mx is not None: r['extra_per_day'] = int(mx)
                if cost is not None: r['cost_per_pack'] = cost
            elif key == 'reposition':
                if mx is not None: r['max_packs'] = int(mx)
                if lead is not None: r['lead_days'] = int(lead)
                if cost is not None: r['cost_per_pack'] = cost
            else:
                if mx is not None: r['max_kits'] = int(mx)
                if lead is not None: r['lead_days'] = int(lead)
                if cost is not None: r['premium_per_kit'] = cost
        msgs.append('recovery options')

    inp['note'] = 'uploaded inputs'
    return inp, commercial, msgs


def apply_commercial(commercial, inp):
    """Write uploaded commercial parameters into THESE inputs (never the shared config)."""
    if not commercial:
        return inp
    if 'Pack size (kWh)' in commercial:
        inp['pack_kwh'] = commercial['Pack size (kWh)']
    for s in inp['segments']:
        for suffix, field in (('price per kWh', 'price_per_kwh'),
                              ('contribution margin', 'margin'),
                              ('delay penalty per day', 'penalty_pct_per_day'),
                              ('tier-1 minimum packs', 'tier1_minimum'),
                              ('lost share at end', 'lost_share'),
                              ('strategic weight per pack', 'strategic_weight')):
            k = f'{s} {suffix}'
            if k in commercial:
                val = commercial[k]
                inp['segments'][s][field] = int(val) if field == 'tier1_minimum' else val
    return inp


if __name__ == '__main__':
    here = os.path.dirname(os.path.abspath(__file__))
    print(write_template(os.path.join(here, 'inputs_template.xlsx')))
