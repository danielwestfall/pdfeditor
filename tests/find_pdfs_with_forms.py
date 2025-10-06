import os
import sys
ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)
from pdfedit import extract_all_data

results = []
for dirpath, _, filenames in os.walk(ROOT):
    for f in filenames:
        if not f.lower().endswith('.pdf'):
            continue
        path = os.path.join(dirpath, f)
        try:
            elems = extract_all_data(path)
        except Exception as e:
            continue
        form_count = 0
        radio_count = 0
        for e in elems:
            if not isinstance(e, dict):
                continue
            if e.get('type') == 'form':
                form_count += 1
                ft = str(e.get('field_type') or '').lower()
                if 'btn' in ft or 'radio' in ft:
                    radio_count += 1
        if form_count or radio_count:
            results.append((path, form_count, radio_count))

for p, fcount, rcount in sorted(results, key=lambda x: (-x[2], -x[1])):
    print(f"{p}: forms={fcount}, radios={rcount}")

print('Done. Scanned', len(results), 'files with forms or radios')
