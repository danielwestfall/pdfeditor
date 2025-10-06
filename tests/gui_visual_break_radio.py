import os
import sys
import threading
import time

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from pdfedit import App, extract_all_data


def find_pdf_with_radios(root):
    for dirpath, _, filenames in os.walk(root):
        for f in filenames:
            if not f.lower().endswith('.pdf'):
                continue
            path = os.path.join(dirpath, f)
            try:
                elems = extract_all_data(path)
            except Exception:
                continue
            radios = [e for e in elems if isinstance(e, dict) and e.get('type') == 'form' and ('btn' in str(e.get('field_type', '')).lower() or 'radio' in str(e.get('field_type', '')).lower())]
            if radios:
                return path
    return None


def print_radio_summary(elems, label):
    names = {}
    for e in elems:
        if not isinstance(e, dict) or e.get('type') != 'form':
            continue
        if not ('btn' in str(e.get('field_type', '')).lower() or 'radio' in str(e.get('field_type', '')).lower()):
            continue
        name = e.get('field_name') or e.get('name') or e.get('field') or '<unnamed>'
        page = e.get('page') or e.get('page_index') or None
        names.setdefault(name, set()).add(page)
    print(label)
    for n, pages in names.items():
        if len([p for p in pages if p is not None]) > 1:
            print('CROSS-PAGE:', n, '->', sorted([p for p in pages if p is not None]))


if __name__ == '__main__':
    import argparse
    p = argparse.ArgumentParser()
    p.add_argument('pdf', nargs='?')
    args = p.parse_args()
    target = args.pdf or find_pdf_with_radios(ROOT)
    if not target:
        print('No PDF with radio buttons found. Please pass a path as the first argument.')
        sys.exit(1)
    print('Using:', target)

    # Start App in the main thread (tkinter requires main thread for mainloop)
    app = App()

    def open_and_test():
        try:
            print('Extracting for before-summary...')
            before = extract_all_data(target)
            print_radio_summary(before, 'BEFORE')
            print('Opening in GUI...')
            app.open_pdf_path(target)
            # give GUI a moment to render
            time.sleep(1)
            print('Invoking Break Radio Groups via app._apply_break_radio_groups()')
            try:
                app._apply_break_radio_groups()
            except Exception as e:
                print('Break call failed:', e)
            after = app.elements or extract_all_data(target)
            print_radio_summary(after, 'AFTER')
            print('\nGUI will remain open for inspection. Close the window to finish the script.')
        except Exception as e:
            print('Test failed:', e)

    # Run test opener in a separate thread so main thread can run mainloop
    t = threading.Thread(target=open_and_test, daemon=True)
    t.start()
    app.mainloop()
