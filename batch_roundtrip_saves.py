import os, tempfile
from pdfedit import extract_all_data, save_pdf_to_path

# find PDFs with objgen (elements referencing real pdf objects)
candidates = []
for root, dirs, files in os.walk(os.getcwd()):
    for f in files:
        if f.lower().endswith('.pdf'):
            path = os.path.join(root, f)
            try:
                elements, doc, metadata = extract_all_data(path)
                if any(e.get('objgen') for e in elements):
                    candidates.append(path)
            except Exception:
                pass

candidates = candidates[:20]
print('Roundtrip candidates:', len(candidates))
fails = []
for p in candidates:
    try:
        elements, doc, metadata = extract_all_data(p)
        metadata2 = dict(metadata)
        metadata2['Title'] = (metadata2.get('Title') or '') + ' [RTTEST]'
        elements2 = [dict(e) for e in elements]
        for e in elements2:
            if e.get('type') == 'form' and e.get('form_label') is not None:
                e['form_label'] = (e.get('form_label') or '') + ' [RT]'
                break
        out = os.path.join(tempfile.gettempdir(), os.path.basename(p).replace('.pdf','_rt.pdf'))
        save_pdf_to_path(p, out, elements2, metadata2)
        # re-open to check
        elements_r, doc_r, metadata_r = extract_all_data(out)
        if not metadata_r.get('Title','').endswith('[RTTEST]'):
            print('Metadata not updated for', p)
            fails.append(p)
    except Exception as e:
        print('FAILED for', p, e)
        fails.append(p)

print('Roundtrip completed, failures:', len(fails))
if fails:
    for f in fails[:10]: print(' ', f)
