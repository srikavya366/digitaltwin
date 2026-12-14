"""Writes the network workbook template, prefilled with the ABC case.

Prefilled on purpose: upload it unchanged and the generic engine must
reproduce the published figures, which proves the engine before anyone
trusts it with their own network.
"""
import os, warnings
warnings.filterwarnings('ignore')
import openpyxl
from openpyxl.styles import Font, PatternFill, Alignment, Border, Side

HDR = Font(name='Arial', size=10, bold=True, color='FFFFFF')
HDRF = PatternFill('solid', fgColor='2F4F4F')
BLUE = Font(name='Arial', size=10, color='0000FF')
YEL = PatternFill('solid', fgColor='FFFF00')
BLACK = Font(name='Arial', size=10)
SUB = Font(name='Arial', size=10, italic=True, color='555555')
TITLE = Font(name='Arial', size=13, bold=True)
BOLD = Font(name='Arial', size=10, bold=True)
th = Side(style='thin', color='BFBFBF'); BOX = Border(left=th, right=th, top=th, bottom=th)

EV_DEMAND = {61: 52, 62: 293, 63: 159, 64: 709, 65: 76, 66: 64, 67: 384,
             68: 59, 69: 275, 70: 182, 71: 68, 72: 274, 73: 357, 74: 51}
DAYS = list(range(61, 75))


def sheet(wb, name, headers, rows, widths, note=None):
    ws = wb.create_sheet(name)
    r0 = 1
    if note:
        ws.cell(row=1, column=1, value=note).font = SUB
        r0 = 2
    for j, h in enumerate(headers, start=1):
        c = ws.cell(row=r0, column=j, value=h)
        c.font, c.fill, c.border = HDR, HDRF, BOX
        c.alignment = Alignment(horizontal='center', wrap_text=True)
    for j, w in enumerate(widths, start=1):
        ws.column_dimensions[openpyxl.utils.get_column_letter(j)].width = w
    for i, row in enumerate(rows, start=r0 + 1):
        for j, v in enumerate(row, start=1):
            c = ws.cell(row=i, column=j, value=v)
            c.border = BOX
            c.font, c.fill = (BLUE, YEL) if j > 1 else (BLACK, PatternFill())
    return ws


def write(path):
    wb = openpyxl.Workbook()
    ws = wb.active; ws.title = 'Read me'
    ws.column_dimensions['A'].width = 110
    msg = [
        ('Supply network twin - network workbook', TITLE),
        ('Describe any network here. Nothing is hardcoded: the model is built from these sheets.', SUB),
        ('', None),
        ('This file comes prefilled with the ABC Components case so you can see a worked example,', BLACK),
        ('and so the engine can be checked: uploaded unchanged it must reproduce 1,451 packs delivered.', BLACK),
        ('Replace the rows with your own network when you are ready. Add as many rows as you need.', BLACK),
        ('', None),
        ('SHEET BY SHEET', BOLD),
        ('Settings            the planning horizon, and what a broken hard commitment costs', BLACK),
        ('Nodes               every place: suppliers, plants, warehouses, customers', BLACK),
        ('Materials           every component and finished product', BLACK),
        ('BOM                 what goes into what, and how many. Leave Node as * to apply everywhere', BLACK),
        ('Lanes               every link between two nodes, with its transit time, capacity and cost', BLACK),
        ('Production          which node can make which material, how fast and at what cost', BLACK),
        ('Opening inventory   what is on hand on the first day', BLACK),
        ('Scheduled receipts  confirmed arrivals: purchase orders and goods already in transit', BLACK),
        ('Demand              who wants what, when, and on what commercial terms', BLACK),
        ('Recovery options    the levers available when something goes wrong', BLACK),
        ('', None),
        ('TIERS, on the Demand sheet', BOLD),
        ('1  hard commitment. Regulatory, safety-critical or ring-fenced. If it cannot be met the', BLACK),
        ('   model reports the shortfall and escalates. It never relaxes it quietly.', BLACK),
        ('2  soft contractual. Breakable, but the penalty column prices it.', BLACK),
('3  strategic. Optional Strategic weight per unit: a priority set by Supply Planning', BLACK),
        ('   with Sales. It steers the plan but is excluded from every money figure.', BLACK),
        ('4  commercial. Settled on contribution, penalties and recovery cost.', BLACK),
('Mark individual rows tier 1 to ring-fence just part of a customer\'s volume.', BLACK),
        ('', None),
        ('END OF THE HORIZON, on the Demand and Settings sheets', BOLD),
        ('Units still owed on the last day are not free. Lost share if unmet at end is the part the', BLACK),
        ('customer will not wait for (its contribution is lost). The rest waits Carry-over days more', BLACK),
        ('and pays the daily penalty for them. Set both to 0 to switch this off.', BLACK),
        ('', None),
        ('RECOVERY OPTION TYPES', BOLD),
        ('extra_supply   brings extra material to a node after its lead time, at a cost per unit.', BLACK),
('               Covers air freight, alternate suppliers, spot buys and repositioning stock', BLACK),
        ('               from another warehouse.', BLACK),
        ('Group          options sharing a group are switched on and compared together, e.g. the', BLACK),
        ('               three components of one air-freight kit. Blank means its own group.', BLACK),
        ('overtime       raises production capacity at a node, at a cost per unit.', BLACK),
        ('Set Qualified to 0 for a source that exists but is not approved. The model will not use it.', BLACK),
        ('', None),
        ('RULES THE MODEL WILL NOT BREAK', BOLD),
        ('Nothing goes negative. Nothing is used before it arrives. The BOM binds. Capacities and', BLACK),
        ('lead times bind. Anything arriving after the last day cannot help the plan.', BLACK),
    ]
    for i, (t, f) in enumerate(msg, start=1):
        c = ws.cell(row=i, column=1, value=t)
        if f: c.font = f

    sheet(wb, 'Settings', ['Setting', 'Value'], [
        ['Horizon first day', 61], ['Horizon last day', 74],
        ['Escalation penalty per unit', 50000], ['Currency', 'USD'],
        ['Carry-over days after horizon', 8]],
        [34, 16])

    sheet(wb, 'Nodes', ['Node id', 'Name', 'Type'], [
        ['SUP1', 'Overseas component supplier', 'supplier'],
        ['PLANT', 'ABC battery plant', 'plant'],
        ['STORE', 'ABC finished goods store', 'warehouse'],
        ['EV', 'EV car maker', 'customer'],
        ['IND', 'Industrial buyer', 'customer'],
        ['GRID', 'Grid storage buyer', 'customer'],
        ['DC2', 'Second regional DC (repositioning source)', 'warehouse']],
        [14, 34, 14], note='Type is a label for readability. Any text is accepted.')

    sheet(wb, 'Materials', ['Material id', 'Name'], [
        ['C1', 'Cell modules'], ['C2', 'Cooling plates'],
        ['C3', 'Structural members'], ['PACK', 'Finished battery pack']],
        [16, 34])

    sheet(wb, 'BOM', ['Node', 'Output material', 'Input material', 'Quantity per unit'], [
        ['PLANT', 'PACK', 'C1', 10], ['PLANT', 'PACK', 'C2', 6], ['PLANT', 'PACK', 'C3', 4]],
        [14, 18, 18, 20], note='Node * applies the recipe at every node that can make the output.')

    lanes = [['L_C1', 'SUP1', 'PLANT', 'C1', 20, '', 0, 1],
             ['L_C2', 'SUP1', 'PLANT', 'C2', 20, '', 0, 1],
             ['L_C3', 'SUP1', 'PLANT', 'C3', 20, '', 0, 1],
             ['L_MAKE', 'PLANT', 'STORE', 'PACK', 1, '', 0, 1],
             ['L_EV', 'STORE', 'EV', 'PACK', 1, '', 0, 1],
             ['L_IND', 'STORE', 'IND', 'PACK', 1, '', 0, 1],
             ['L_GRID', 'STORE', 'GRID', 'PACK', 1, '', 0, 1]]
    sheet(wb, 'Lanes', ['Lane id', 'From node', 'To node', 'Material', 'Lead days',
                        'Capacity per day', 'Cost per unit', 'Enabled'], lanes,
          [12, 13, 12, 12, 12, 16, 14, 11],
          note='Material * means the lane carries anything. Blank capacity means no limit.')

    sheet(wb, 'Production', ['Node', 'Material', 'Capacity per day', 'Cost per unit'],
          [['PLANT', 'PACK', 294, 0]], [14, 14, 18, 15])

    sheet(wb, 'Opening inventory', ['Node', 'Material', 'Quantity'],
          [['PLANT', 'C1', 930], ['PLANT', 'C2', 558], ['PLANT', 'C3', 372],
           ['EV', 'PACK', 52]], [14, 14, 14])

    rec = []
    for day, mult in ((66, (9470, 5682, 3788)), (73, (4220, 2532, 1688)),
                      (80, (4240, 2544, 1696))):
        for comp, q in zip(('C1', 'C2', 'C3'), mult):
            rec.append(['PLANT', comp, day, q])
    rec += [['EV', 'PACK', 61, 200], ['EV', 'PACK', 62, 159]]
    sheet(wb, 'Scheduled receipts', ['Node', 'Material', 'Day', 'Quantity'], rec,
          [14, 14, 10, 14],
          note='Confirmed arrivals. The day-80 rows land after the horizon and cannot help: that is the point.')

    # ring-fenced EV platform commitment: the first 1,000 packs of the horizon
    # (52 + 293 + 159 + 496) are tier 1, matching tier1_minimum in config.py
    EV = (6240, 5491.2, 31.20, 0.25, 0)
    IND = (7020, 6037.2, 10.53, 0.50, 0)
    GRID = (5340, 4806, 2.67, 0.10, 0)
    dem = []
    for d in DAYS:
        q = EV_DEMAND[d]
        if d < 64:
            dem.append(['EV', 'PACK', d, q, 1, *EV])
        elif d == 64:
            dem.append(['EV', 'PACK', d, 496, 1, *EV])
            dem.append(['EV', 'PACK', d, q - 496, 2, *EV])
        else:
            dem.append(['EV', 'PACK', d, q, 2, *EV])
    per, rem = 601 // 14, 601 % 14
    for i, d in enumerate(DAYS):
        dem.append(['IND', 'PACK', d, per + (1 if i < rem else 0), 3, *IND])
    dem.append(['GRID', 'PACK', 68, 180, 4, *GRID])
    dem.append(['GRID', 'PACK', 74, 180, 4, *GRID])
    sheet(wb, 'Demand', ['Customer node', 'Material', 'Day', 'Quantity', 'Tier',
                         'Price per unit', 'Variable cost per unit',
                         'Penalty per unit per day', 'Lost share if unmet at end',
                         'Strategic weight per unit'], dem,
          [16, 12, 9, 12, 8, 15, 19, 19, 20, 20],
          note='Tier 1 rows are hard commitments. See the Read me sheet.')

    sheet(wb, 'Recovery options',
          ['Option id', 'Label', 'Type', 'Target node', 'Target material',
           'Maximum quantity', 'Lead days', 'Cost per unit', 'Enabled', 'Qualified', 'Group'],
          [['AIR_C1', 'Air-freight cell modules (DG Class 9, cargo aircraft)', 'extra_supply', 'PLANT', 'C1', 6000, 5, 14, 1, 1, 'Air freight'],
           ['AIR_C2', 'Air-freight cooling plates', 'extra_supply', 'PLANT', 'C2', 3600, 5, 14, 1, 1, 'Air freight'],
           ['AIR_C3', 'Air-freight structural members', 'extra_supply', 'PLANT', 'C3', 2400, 5, 14, 1, 1, 'Air freight'],
           ['ALT_C1', 'Alternate supplier, cell modules', 'extra_supply', 'PLANT', 'C1', 4000, 4, 22.5, 1, 1, 'Alternate supplier'],
           ['ALT_C2', 'Alternate supplier, cooling plates', 'extra_supply', 'PLANT', 'C2', 2400, 4, 22.5, 1, 1, 'Alternate supplier'],
           ['ALT_C3', 'Alternate supplier, structural', 'extra_supply', 'PLANT', 'C3', 1600, 4, 22.5, 1, 1, 'Alternate supplier'],
           ['REPO_DC2', 'Reposition packs from second DC', 'extra_supply', 'STORE', 'PACK', 120, 2, 160, 1, 1, 'Reposition stock'],
           ['OT_PLANT', 'Overtime at the plant', 'overtime', 'PLANT', 'PACK', 86, 0, 120, 1, 1, 'Overtime']],
          [13, 40, 15, 13, 15, 17, 12, 14, 10, 11, 20],
          note='extra_supply quantities and costs are per unit of the target material, not per pack: a pack needs 10 + 6 + 4 = 20 components, so $14 a component is $280 a kit.')

    wb.save(path)
    return path


if __name__ == '__main__':
    here = os.path.dirname(os.path.abspath(__file__))
    print(write(os.path.join(here, 'network_template.xlsx')))
