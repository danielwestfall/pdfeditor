import os
import csv
import tempfile
from pdfedit import extract_all_data, save_pdf_to_path

pdfs = []
for root, dirs, files in os.walk(os.getcwd()):
    for f in files:
        if f.lower().endswith('.pdf'):
            pdfs.append(os.path.join(root, f))

summary = []
errors = []
for p in pdfs:
    try:
        elements, doc, metadata = extract_all_data(p)
        types = {}
        objgen_count = sum(1 for e in elements if e.get('objgen'))
        for e in elements:
            types[e.get('type')] = types.get(e.get('type'), 0) + 1
        summary.append({'path': p, 'total': len(elements), 'types': types, 'objgen_count': objgen_count})
    except Exception as e:
        errors.append({'path': p, 'error': str(e)})

# Write a CSV summary to workspace
out_csv = os.path.join(os.getcwd(), 'pdf_scan_summary.csv')
with open(out_csv, 'w', newline='', encoding='utf-8') as f:
    writer = csv.writer(f)
    writer.writerow(['path','total','objgen_count','types'])
    for s in summary:
        writer.writerow([s['path'], s['total'], s['objgen_count'], str(s['types'])])

print('Scanned', len(pdfs), 'PDFs. Summary rows:', len(summary), 'Errors:', len(errors))
if errors:
    print('Some files raised errors; printing first 5:')
    for e in errors[:5]:
        print(e)

# Roundtrip save test on edited_document.pdf if present
candidate = os.path.join(os.getcwd(), 'edited_document.pdf')
if os.path.exists(candidate):
    print('\nAttempting round-trip save test on edited_document.pdf')
    try:
        elements, doc, metadata = extract_all_data(candidate)
        # make a small edit: update Title metadata and first form label if present
        metadata2 = metadata.copy()
        metadata2['Title'] = (metadata2.get('Title') or '') + ' [TEST_SAVE]'
        elements2 = [dict(e) for e in elements]
        for e in elements2:
            if e.get('type') == 'form':
                if e.get('form_label') is not None:
                    e['form_label'] = (e.get('form_label') or '') + ' [SAVED]'
                    break
        # save to temp file
        tmp = os.path.join(tempfile.gettempdir(), 'edited_document_saved_test.pdf')
        save_pdf_to_path(candidate, tmp, elements2, metadata2)
        print('Saved to', tmp)
        # re-extract to confirm changes
        elements_r, doc_r, metadata_r = extract_all_data(tmp)
        print('Re-extracted title:', metadata_r.get('Title'))
        # check first form label change
        found_change = False
        for e in elements_r:
            if e.get('type') == 'form' and e.get('form_label') and e.get('form_label').endswith('[SAVED]'):
                found_change = True; break
        print('Form label updated on saved PDF:', found_change)
    except Exception as e:
        print('Roundtrip save test failed:', e)
else:
    print('\nNo edited_document.pdf found for roundtrip test')
