import os
import sys
import json

# Ensure project root on sys.path
ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from pdfedit import extract_all_data

candidates = []

for dirpath, _, filenames in os.walk(ROOT):
    for f in filenames:
        if not f.lower().endswith('.pdf'):
            continue
        path = os.path.join(dirpath, f)
        try:
            elems = extract_all_data(path)
        except Exception as exc:
            print(f"Skipping {path!r}: extract failed: {exc}")
            continue
        # Build name->set(page_index)
        names = {}
        for e in elems:
            # heuristics for fields
            if not isinstance(e, dict):
                continue
            if e.get('type') != 'form':
                continue
            field_type = e.get('field_type') or e.get('ft') or e.get('fieldType')
            if not field_type:
                continue
            # radio buttons often have 'Btn' or 'Radio'
            if 'btn' not in str(field_type).lower() and 'radio' not in str(field_type).lower():
                continue
            name = e.get('field_name') or e.get('name') or e.get('field') or e.get('fieldName')
            page = e.get('page') or e.get('page_index') or e.get('pageNum') or e.get('pagenum')
            try:
                page = int(page)
            except Exception:
                page = None
            if not name:
                name = '<unnamed>'
            names.setdefault(name, set()).add(page)
        # find names that occur on more than one (non-None) page
        multi = {n: sorted([p for p in pages if p is not None]) for n, pages in names.items() if len([p for p in pages if p is not None]) > 1}
        if multi:
            candidates.append({'path': path, 'multi': multi})

print(json.dumps(candidates, indent=2))
