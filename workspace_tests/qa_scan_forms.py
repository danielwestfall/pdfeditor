import os
import sys
import csv

# Ensure repo root on path
ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from pdfedit import extract_all_data

# Scan PDFs in repo root
root = ROOT
pdfs = []
for f in os.listdir(root):
    if f.lower().endswith('.pdf'):
        pdfs.append(os.path.join(root, f))

report = []
for p in sorted(pdfs):
    try:
        elements, doc, metadata = extract_all_data(p)
        form_count = sum(1 for e in elements if e.get('type') == 'form')
        figure_count = sum(1 for e in elements if e.get('type') == 'figure')
        report.append({'path': p, 'forms': form_count, 'figures': figure_count})
        print(f"{os.path.basename(p)}: forms={form_count}, figures={figure_count}")
    except Exception as e:
        print(f"{os.path.basename(p)}: ERROR scanning ({e})")

# Optionally write CSV
out = os.path.join(root, 'form_scan_report.csv')
try:
    with open(out, 'w', newline='', encoding='utf-8') as fh:
        writer = csv.DictWriter(fh, fieldnames=['path', 'forms', 'figures'])
        writer.writeheader()
        for r in report:
            writer.writerow(r)
    print('Wrote report to', out)
except Exception:
    pass
