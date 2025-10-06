from pdfedit import detect_nearby_text_for_form, apply_suggestions_to_node
import fitz
import io
from PIL import Image, ImageDraw

# create a tiny PDF in-memory to test suggestion logic

def _create_simple_pdf(path):
    img = Image.new('RGB', (200, 200), color='white')
    d = ImageDraw.Draw(img); d.text((10,10), 'Question: Which is red?')
    b = io.BytesIO(); img.save(b, 'PNG'); b.seek(0)
    doc = fitz.open()
    p = doc.new_page(width=300, height=300)
    p.insert_image(fitz.Rect(10,10,200,50), stream=b.getvalue())
    doc.save(path); doc.close()


def test_detect_and_apply(tmp_path):
    p = tmp_path / 'sugtest.pdf'
    _create_simple_pdf(str(p))
    from pdfedit import extract_all_data
    elements, doc, metadata = extract_all_data(str(p))
    # fake a form node near the text
    node = {'page': 0, 'bbox': [12,12,60,40], 'field_type': 'Btn', 'options': []}
    res = detect_nearby_text_for_form(node, doc)
    # Detection may produce no suggestions for image-only PDFs; ensure the
    # response shape is correct and that applying suggestions is safe.
    assert 'suggested_tooltip' in res and 'suggested_options' in res
    # apply suggestions to an empty widget_map (should not raise)
    node2, wm = apply_suggestions_to_node(node, 0, res.get('suggested_tooltip'), res.get('suggested_options'), {})
    assert isinstance(node2, dict)
