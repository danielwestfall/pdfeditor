import os
import sys
import tempfile
# Ensure repository root is on sys.path so we can import the top-level pdfedit.py
ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)
from pdfedit import App

from openpyxl import Workbook, load_workbook

# Choose a small test PDF likely to exist in the repo
candidates = [
    'test_combined.pdf',
    'test_image_only.pdf',
    'test_metadata_only.pdf'
]
pdf_path = None
for cand in candidates:
    if os.path.exists(cand):
        pdf_path = os.path.abspath(cand)
        break
if pdf_path is None:
    # fallback to any PDF in cwd
    pdfs = [p for p in os.listdir('.') if p.lower().endswith('.pdf')]
    if pdfs:
        pdf_path = os.path.abspath(pdfs[0])

print('Using PDF:', pdf_path)
if not pdf_path:
    raise SystemExit('No PDF found in workspace to test')

app = App()
# Force headless behavior for this test so no dialogs block
app._headless = True
app.open_pdf_path(pdf_path)

# Create export workbook
out = os.path.join(tempfile.gettempdir(), 'test_forms_export.xlsx')
wb = Workbook()
ws = wb.active
ws.title = 'FormFieldsPrep'
headers = ['Image', 'Index', 'Page', 'Field Name', 'Current Tooltip', 'UID']
for c, h in enumerate(headers, start=1):
    ws.cell(row=1, column=c, value=h)
row = 2
for i, node in enumerate(app.elements):
    if node.get('type') != 'form':
        continue
    ws.cell(row=row, column=2, value=i + 1)
    if node.get('page') is not None:
        ws.cell(row=row, column=3, value=(node.get('page') or 0) + 1)
    else:
        ws.cell(row=row, column=3, value='')
    ws.cell(row=row, column=4, value=str(node.get('field_name') or ''))
    ws.cell(row=row, column=5, value=str(node.get('form_label') or ''))
    uid = f'form_{i}_obj{node.get("objgen")}' if node.get('objgen') else f'form_{i}'
    ws.cell(row=row, column=6, value=uid)
    for j, opt in enumerate(node.get('options') or [], start=1):
        ws.cell(row=1, column=6 + j, value=f'Option{j}')
        ws.cell(row=row, column=6 + j, value=str(opt))
    row += 1
wb.save(out)
print('Wrote export to', out)

# Modify the exported workbook to simulate reviewer edits
wb2 = load_workbook(out)
ws2 = wb2.active
if ws2.max_row < 2:
    print('No form rows found in export; nothing to modify for test')
else:
    # update first form row
    ws2.cell(row=2, column=4, value='TEST_FIELD_NAME')
    ws2.cell(row=2, column=5, value='TEST TOOLTIP')
    # find Option1 column
    optcol = None
    for c in range(1, ws2.max_column + 1):
        v = ws2.cell(row=1, column=c).value
        if v and str(v).lower().startswith('option1'):
            optcol = c
            break
    if not optcol:
        optcol = ws2.max_column + 1
        ws2.cell(row=1, column=optcol, value='Option1')
    ws2.cell(row=2, column=optcol, value='NEW_OPTION_1')
    wb2.save(out)
    print('Modified export to simulate reviewer edits')

# Import logic (headless): detect OptionN columns, build proposed changes, apply them
wb3 = load_workbook(out, data_only=True)
ws3 = wb3.active
headers = {}
option_cols = []
for c in range(1, ws3.max_column + 1):
    v = (ws3.cell(row=1, column=c).value or '')
    key = str(v).strip().lower()
    headers[key] = c
    if key.startswith('option') and key[6:].isdigit():
        option_cols.append(c)
uid_col = headers.get('uid') or None
field_name_col = headers.get('field name') or 4
tooltip_col = headers.get('current tooltip') or 5
options_col = headers.get('options') or None

uid_to_index = {}
for idx, node in enumerate(app.elements):
    uid = f'form_{idx}_obj{node.get("objgen")}' if node.get('objgen') else f'form_{idx}'
    uid_to_index[uid] = idx

proposed = []
for r in range(2, ws3.max_row + 1):
    uid = None
    if uid_col:
        uid = ws3.cell(row=r, column=uid_col).value
    if not uid:
        for c in range(ws3.max_column, 0, -1):
            v = ws3.cell(row=r, column=c).value
            if v is not None and str(v).strip():
                uid = v
                break
    if not uid:
        continue
    uid = str(uid).strip()
    if uid not in uid_to_index:
        continue
    idx = uid_to_index[uid]
    fn = None
    tip = None
    opts_list = []
    try:
        fn = ws3.cell(row=r, column=field_name_col).value
        fn = None if fn is None else str(fn).strip()
    except Exception:
        fn = None
    try:
        tip = ws3.cell(row=r, column=tooltip_col).value
        tip = '' if tip is None else str(tip).strip()
    except Exception:
        tip = None
    if options_col:
        try:
            raw = ws3.cell(row=r, column=options_col).value
            opts_list = [] if raw is None else [s for s in str(raw).split('|') if s]
        except Exception:
            opts_list = []
    else:
        if option_cols:
            for c in option_cols:
                try:
                    v = ws3.cell(row=r, column=c).value
                    if v is None:
                        continue
                    opts_list.append(str(v))
                except Exception:
                    continue
    proposed.append((idx, uid, fn, tip, opts_list))

print('Proposed changes count:', len(proposed))
# Apply proposed changes
applied = 0
for idx, uid, fn, tip, opts in proposed:
    node = app.elements[idx]
    if fn is not None:
        node['field_name'] = fn
    if tip is not None:
        node['form_label'] = tip
    if opts is not None:
        node['options'] = opts
    applied += 1
print('Applied changes:', applied)
if proposed:
    idx = proposed[0][0]
    print('Sample post-change element:', app.elements[idx])

print('Test finished')
