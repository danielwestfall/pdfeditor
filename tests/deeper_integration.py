import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from pdfedit import extract_all_data

all_pdfs = sorted(list(ROOT.glob('*.pdf')), key=lambda p: p.stat().st_size, reverse=True)
candidates = all_pdfs[:10]
print(f'Running deeper integration on {len(candidates)} PDFs')

results = []
for p in candidates:
    rec = {"path": str(p), "size": p.stat().st_size, "ok": False, "error": None, "pages": None, "elements": None, "seconds": None}
    print('Processing', p.name)
    t0 = time.perf_counter()
    try:
        elements, doc, metadata = extract_all_data(str(p))
        t1 = time.perf_counter()
        rec['seconds'] = t1 - t0
        rec['ok'] = isinstance(elements, list) and isinstance(metadata, dict)
        rec['elements'] = len(elements) if isinstance(elements, list) else None
        try:
            rec['pages'] = len(doc)
        except Exception:
            rec['pages'] = None
    except Exception as e:
        rec['error'] = repr(e)
        rec['seconds'] = time.perf_counter() - t0
    results.append(rec)

out_path = ROOT / 'tests' / 'deeper_integration_results.json'
with open(out_path, 'w', encoding='utf-8') as f:
    json.dump(results, f, indent=2)

print('Wrote results to', out_path)
