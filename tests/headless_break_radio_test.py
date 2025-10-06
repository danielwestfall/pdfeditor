import os
import sys
import json

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from pdfedit import extract_all_data
from pdfedit import break_radio_groups_across_pages


def run_on(path):
    print('Testing:', path)
    elems = extract_all_data(path)
    # gather radio names
    radios = [e for e in elems if isinstance(e, dict) and e.get('type') == 'form' and ('btn' in str(e.get('field_type', '')).lower() or 'radio' in str(e.get('field_type', '')).lower())]
    names_before = {}
    for r in radios:
        name = r.get('field_name') or r.get('name') or r.get('field')
        page = r.get('page') or r.get('page_index')
        names_before.setdefault(name, set()).add(page)
    print('Before (names->pages):')
    for n, pages in names_before.items():
        if len([p for p in pages if p is not None]) > 1:
            print(' CROSS-PAGE:', n, 'pages=', sorted([p for p in pages if p is not None]))
    # apply breaker
    new = break_radio_groups_across_pages(elems)
    names_after = {}
    for r in new:
        if not isinstance(r, dict) or r.get('type') != 'form':
            continue
        if not ('btn' in str(r.get('field_type', '')).lower() or 'radio' in str(r.get('field_type', '')).lower()):
            continue
        name = r.get('field_name') or r.get('name') or r.get('field')
        page = r.get('page') or r.get('page_index')
        names_after.setdefault(name, set()).add(page)
    print('After (names->pages):')
    for n, pages in names_after.items():
        if len([p for p in pages if p is not None]) > 1:
            print(' STILL CROSS-PAGE:', n, 'pages=', sorted([p for p in pages if p is not None]))
    print('---')


if __name__ == '__main__':
    import argparse
    p = argparse.ArgumentParser()
    p.add_argument('pdf', nargs='?')
    args = p.parse_args()
    if args.pdf:
        run_on(args.pdf)
    else:
        # run on first candidate found by finder
        cand = None
        try:
            from tests.find_crosspage_radio_groups import ROOT as _ROOT
        except Exception:
            _ROOT = ROOT
        # search quickly
        for dirpath, _, filenames in os.walk(_ROOT):
            for f in filenames:
                if not f.lower().endswith('.pdf'):
                    continue
                path = os.path.join(dirpath, f)
                try:
                    elems = extract_all_data(path)
                except Exception:
                    continue
                radios = [e for e in elems if isinstance(e, dict) and e.get('type') == 'form' and ('btn' in str(e.get('field_type', '')).lower() or 'radio' in str(e.get('field_type', '')).lower())]
                names = {}
                for r in radios:
                    name = r.get('field_name') or r.get('name')
                    page = r.get('page') or r.get('page_index')
                    names.setdefault(name, set()).add(page)
                multi = {n: sorted([p for p in pages if p is not None]) for n, pages in names.items() if len([p for p in pages if p is not None]) > 1}
                if multi:
                    cand = path
                    break
            if cand:
                break
        if not cand:
            print('No candidate found')
            sys.exit(0)
        run_on(cand)
