import os
import sys
import time
import json
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from pdfedit import extract_all_data, save_pdf_to_path, load_alt_text_from_path, process_alt_texts
import pikepdf
import fitz

results = {
    'created_files': [],
    'alt_text_test': {},
    'form_test': {},
    'metadata_test': {},
    'profile_slow': {},
    'full_run': []
}

# 1) create dummy txt presets
txt_path = ROOT / 'tests' / 'dummy_presets.txt'
lines = ['A sample alt text 1', 'Another ALT 2', 'Final alt 3']
with open(txt_path, 'w', encoding='utf-8') as f:
    for l in lines:
        f.write(l + '\n')
results['created_files'].append(str(txt_path))

# Verify load and process
loaded = load_alt_text_from_path(str(txt_path))
proc = process_alt_texts(loaded, dedupe=False, normalize=True, lowercase=False)
results['alt_text_test']['loaded_count'] = len(loaded)
results['alt_text_test']['processed_count'] = len(proc)

# 2) Build an XLSX for a sample PDF (if openpyxl available)
sample_pdf = ROOT / 'test_image_only.pdf'
if not sample_pdf.exists():
    # fallback: pick first PDF
    pdfs = sorted(ROOT.glob('*.pdf'))
    sample_pdf = pdfs[0] if pdfs else None

xlsx_path = ROOT / 'tests' / 'dummy_alt_prep.xlsx'
can_write_xlsx = False
try:
    from openpyxl import Workbook
    can_write_xlsx = True
except Exception:
    can_write_xlsx = False

if sample_pdf and can_write_xlsx:
    elements, doc, metadata = extract_all_data(str(sample_pdf))
    # Build image UID rows following export logic
    rows = []
    for idx, node in enumerate(elements):
        if node.get('type') == 'figure' and node.get('page') is not None:
            page = node.get('page')
            if node.get('xref') is not None:
                uid = f'page{page}_xref{node.get("xref")}'
            elif node.get('bbox') is not None:
                bbox = node.get('bbox')
                uid = f'page{page}_bbox_{int(bbox[0])}_{int(bbox[1])}_{int(bbox[2])}_{int(bbox[3])}'
            else:
                continue
            rows.append((uid, f'TEST ALT for {idx}'))
    # write workbook
    wb = Workbook()
    ws = wb.active
    ws.append(['UID', 'Alt Text'])
    for uid, alt in rows:
        ws.append([uid, alt])
    wb.save(str(xlsx_path))
    results['created_files'].append(str(xlsx_path))
    results['alt_text_test']['xlsx_rows'] = len(rows)
else:
    results['alt_text_test']['xlsx_rows'] = 0

# 3) Apply the XLSX as an import simulation: map UID->alt and set into elements, save, re-open
if sample_pdf and can_write_xlsx and rows:
    # build uid->alt from workbook we just created
    try:
        from openpyxl import load_workbook
        wb2 = load_workbook(str(xlsx_path), data_only=True)
        ws2 = wb2.active
        uid_col = 1
        alt_col = 2
        uid_to_alt = {}
        for r in range(2, ws2.max_row + 1):
            uid = ws2.cell(row=r, column=uid_col).value
            alt = ws2.cell(row=r, column=alt_col).value
            if uid:
                uid_to_alt[str(uid).strip()] = str(alt or '')
        # Map existing elements to uids
        uid_map = {}
        for idx, node in enumerate(elements):
            if node.get('type') == 'figure' and node.get('page') is not None:
                if node.get('xref') is not None:
                    uid = f'page{node.get("page")}_xref{node.get("xref")}'
                elif node.get('bbox') is not None:
                    bbox = node.get('bbox')
                    uid = f'page{node.get("page")}_bbox_{int(bbox[0])}_{int(bbox[1])}_{int(bbox[2])}_{int(bbox[3])}'
                else:
                    continue
                uid_map[uid] = idx
        updated = 0
        for uid, alt in uid_to_alt.items():
            if uid in uid_map:
                elements[uid_map[uid]]['alt'] = alt
                updated += 1
        # save to temp file
        tmp_out = str(Path(tempfile.gettempdir()) / f'test_alt_saved_{sample_pdf.name}')
        save_pdf_to_path(str(sample_pdf), tmp_out, elements, metadata)
        # re-extract
        elements_r, doc_r, metadata_r = extract_all_data(tmp_out)
        # count applied alts
        applied = sum(1 for e in elements_r if e.get('type') == 'figure' and e.get('alt'))
        results['alt_text_test']['applied'] = applied
        results['alt_text_test']['updated_in_elements'] = updated
        results['alt_text_test']['saved_path'] = tmp_out
    except Exception as e:
        results['alt_text_test']['error'] = repr(e)

# 4) Form field edits test: find a PDF with a form element
form_result = {'found': False}
for p in sorted(ROOT.glob('*.pdf')):
    try:
        elements, doc, metadata = extract_all_data(str(p))
        for idx, e in enumerate(elements):
            if e.get('type') == 'form':
                form_result['found'] = True
                form_result['path'] = str(p)
                form_result['orig_form_label'] = e.get('form_label')
                # modify label
                new_elements = [dict(x) for x in elements]
                new_elements[idx]['form_label'] = (str(e.get('form_label') or '') + ' [TEST-FORM]')
                tmp_out = str(Path(tempfile.gettempdir()) / f'form_test_{Path(p).stem}.pdf')
                save_pdf_to_path(str(p), tmp_out, new_elements, metadata)
                elements_r, doc_r, metadata_r = extract_all_data(tmp_out)
                # find if changed
                changed = False
                for er in elements_r:
                    if er.get('type') == 'form' and er.get('form_label') and er.get('form_label').endswith('[TEST-FORM]'):
                        changed = True; break
                form_result['changed'] = changed
                form_result['saved_path'] = tmp_out
                break
        if form_result['found']:
            break
    except Exception:
        continue
results['form_test'] = form_result

# 5) Metadata edits test: pick a candidate (edited_document.pdf or first pdf)
meta_result = {}
candidate = ROOT / 'edited_document.pdf'
if not candidate.exists():
    all_pdfs = sorted(ROOT.glob('*.pdf'))
    candidate = all_pdfs[0] if all_pdfs else None
if candidate:
    try:
        elements, doc, metadata = extract_all_data(str(candidate))
        metadata2 = dict(metadata)
        metadata2['Title'] = (metadata2.get('Title') or '') + ' [TEST_META]'
        tmp_out = str(Path(tempfile.gettempdir()) / f'meta_test_{Path(candidate).stem}.pdf')
        save_pdf_to_path(str(candidate), tmp_out, elements, metadata2)
        # re-open with pikepdf to check metadata
        pdf = pikepdf.Pdf.open(tmp_out)
        t = str(pdf.docinfo.get('/Title', ''))
        meta_result['title_saved'] = t
        meta_result['expected_suffix'] = '[TEST_META]'
        meta_result['ok'] = t.endswith('[TEST_META]')
        meta_result['saved_path'] = tmp_out
    except Exception as e:
        meta_result['error'] = repr(e)
results['metadata_test'] = meta_result

# 6) Profile slow file: time pikepdf open, fitz open, extract_all_data
slow = None
for p in sorted(ROOT.glob('*.pdf'), key=lambda p: p.stat().st_size, reverse=True):
    slow = p; break
if slow:
    prof = {}
    t0 = time.perf_counter()
    try:
        pdf_obj = pikepdf.Pdf.open(str(slow))
    except Exception as e:
        prof['pikepdf_open_error'] = repr(e)
        pdf_obj = None
    t1 = time.perf_counter()
    prof['pikepdf_open_seconds'] = t1 - t0
    try:
        doc_obj = fitz.open(str(slow))
    except Exception as e:
        prof['fitz_open_error'] = repr(e)
        doc_obj = None
    t2 = time.perf_counter()
    prof['fitz_open_seconds'] = t2 - t1
    # full extract timed
    t3 = time.perf_counter()
    try:
        elements_s, doc_s, metadata_s = extract_all_data(str(slow))
        prof['extract_ok'] = True
        prof['pages'] = len(doc_s)
        prof['elements'] = len(elements_s)
    except Exception as e:
        prof['extract_ok'] = False
        prof['extract_error'] = repr(e)
    t4 = time.perf_counter()
    prof['extract_seconds'] = t4 - t3
    prof['path'] = str(slow)
    results['profile_slow'] = prof

# 7) Run all PDFs and collect timing & element type stats (re-using previous runs where present)
full = []
for p in sorted(ROOT.glob('*.pdf')):
    rec = {'path': str(p), 'size': p.stat().st_size}
    t0 = time.perf_counter()
    try:
        elements_p, doc_p, metadata_p = extract_all_data(str(p))
        t1 = time.perf_counter()
        rec['extract_seconds'] = t1 - t0
        rec['pages'] = len(doc_p)
        rec['total_elements'] = len(elements_p)
        types = {}
        for e in elements_p:
            types[e.get('type')] = types.get(e.get('type'), 0) + 1
        rec['types'] = types
    except Exception as e:
        rec['error'] = repr(e)
        rec['extract_seconds'] = time.perf_counter() - t0
    full.append(rec)

results['full_run'] = full

# write results
out_path = ROOT / 'tests' / 'integration_suite_results.json'
with open(out_path, 'w', encoding='utf-8') as f:
    json.dump(results, f, indent=2)

print('Wrote results to', out_path)
