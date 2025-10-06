import os
import tempfile
import pytest
from pdfedit import extract_all_data, save_pdf_to_path, detect_nearby_text_for_form

# Helper to create the fixtures used by the old fixture_pdf_tests.py
import fitz
from PIL import Image, ImageDraw
import io

@pytest.fixture(scope='module')
def make_fixtures(tmp_path_factory):
    base = tmp_path_factory.mktemp('pdf_fixtures')
    # image-only PDF
    img = Image.new('RGB', (200, 200), color='blue')
    d = ImageDraw.Draw(img)
    d.text((10, 90), "Image PDF", fill=(255,255,255))
    buf = io.BytesIO(); img.save(buf, format='PNG'); buf.seek(0)
    doc1 = fitz.open()
    page = doc1.new_page(width=200, height=200)
    page.insert_image(fitz.Rect(0,0,200,200), stream=buf.getvalue())
    p1 = base / 'test_image_only.pdf'
    doc1.save(str(p1)); doc1.close()

    # metadata-only
    doc2 = fitz.open(); doc2.new_page(); doc2.set_metadata({'title': 'Meta PDF', 'author': 'Test Author'});
    p2 = base / 'test_metadata_only.pdf'; doc2.save(str(p2)); doc2.close()

    # combined
    doc3 = fitz.open(); pg = doc3.new_page(width=300, height=300)
    img2 = Image.new('RGB', (100,100), color='green')
    d2 = ImageDraw.Draw(img2); d2.text((10,40), 'Combined', fill=(0,0,0))
    b2 = io.BytesIO(); img2.save(b2, format='PNG'); b2.seek(0)
    pg.insert_image(fitz.Rect(50,50,150,150), stream=b2.getvalue())
    doc3.set_metadata({'title':'Combined PDF', 'author':'Combo'}); p3 = base / 'test_combined.pdf'; doc3.save(str(p3)); doc3.close()

    return [str(p1), str(p2), str(p3)]


def test_extract_fixtures(make_fixtures):
    files = make_fixtures
    for f in files:
        elements, doc, metadata = extract_all_data(f)
        assert isinstance(elements, list)
        assert doc is not None
        assert isinstance(metadata, dict)


def test_roundtrip_on_candidates(tmp_path):
    # scan workspace for up to 5 candidates with objgen and run a small roundtrip
    cwd = os.getcwd()
    candidates = []
    for root, dirs, files in os.walk(cwd):
        for fn in files:
            if fn.lower().endswith('.pdf'):
                path = os.path.join(root, fn)
                try:
                    elements, doc, metadata = extract_all_data(path)
                    if any(e.get('objgen') for e in elements):
                        candidates.append(path)
                except Exception:
                    pass
    candidates = candidates[:5]
    # if no candidates, at least ensure test fixtures exist
    if not candidates:
        pytest.skip('No candidate PDFs with objgen found in workspace')
    for p in candidates:
        elements, doc, metadata = extract_all_data(p)
        metadata2 = dict(metadata)
        metadata2['Title'] = (metadata2.get('Title') or '') + ' [PT]'
        elements2 = [dict(e) for e in elements]
        for e in elements2:
            if e.get('type') == 'form' and e.get('form_label') is not None:
                e['form_label'] = (e.get('form_label') or '') + ' [RT]'
                break
        out = os.path.join(tempfile.gettempdir(), os.path.basename(p).replace('.pdf','_pt.pdf'))
        save_pdf_to_path(p, out, elements2, metadata2)
        # re-open to check
        elements_r, doc_r, metadata_r = extract_all_data(out)
        assert metadata_r.get('Title','').endswith('[PT]')


def test_detect_nearby_text_for_form_basic(make_fixtures):
    # Use the combined fixture to run the nearby-text heuristic (best-effort smoke test)
    f = make_fixtures[2]
    elements, doc, metadata = extract_all_data(f)
    # pick a form-like node if present; otherwise just call helper on a fake node
    form_nodes = [e for e in elements if e.get('type') == 'form']
    if form_nodes:
        res = detect_nearby_text_for_form(form_nodes[0], doc)
        assert 'suggested_tooltip' in res and 'suggested_options' in res
    else:
        # fake node
        res = detect_nearby_text_for_form({'page':0,'bbox':[10,10,100,50],'field_type':'Btn'}, doc)
        assert isinstance(res, dict)
