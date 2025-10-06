import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from pdfedit import extract_all_data

out = []
all_pdfs = sorted(ROOT.glob('*.pdf'))
print(f'Found {len(all_pdfs)} PDFs')
for p in all_pdfs:
    rec = {"path": str(p), "ok": False, "error": None, "pages": None}
    try:
        print('Processing', p.name)
        elements, doc, metadata = extract_all_data(str(p))
        rec['ok'] = isinstance(elements, list) and isinstance(metadata, dict)
        try:
            rec['pages'] = len(doc)
        except Exception:
            rec['pages'] = None
    except Exception as e:
        rec['error'] = repr(e)
    out.append(rec)

out_path = ROOT / 'tests' / 'pdf_smoke_results.json'
with open(out_path, 'w', encoding='utf-8') as f:
    json.dump(out, f, indent=2)

print('Wrote results to', out_path)
