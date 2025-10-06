from pdfedit import extract_all_data
import fitz
from PIL import Image, ImageDraw
import io

# Create an image-only PDF
img = Image.new('RGB', (200, 200), color='blue')
d = ImageDraw.Draw(img)
d.text((10, 90), "Image PDF", fill=(255,255,255))
buf = io.BytesIO()
img.save(buf, format='PNG')
buf.seek(0)

doc1 = fitz.open()
rect = fitz.Rect(0, 0, 200, 200)
page = doc1.new_page(width=200, height=200)
# insert_image is a Page method in many pymupdf versions
page.insert_image(rect, stream=buf.getvalue())
path1 = 'test_image_only.pdf'
doc1.save(path1)
doc1.close()

# Create a metadata-only PDF
doc2 = fitz.open()
doc2.new_page()
# set metadata
doc2.set_metadata({'title': 'Meta PDF', 'author': 'Test Author', 'subject': 'Testing'})
path2 = 'test_metadata_only.pdf'
doc2.save(path2)
doc2.close()

# Create a combined PDF with one image and metadata
doc3 = fitz.open()
page = doc3.new_page(width=300, height=300)
# draw an image by inserting bytes
img2 = Image.new('RGB', (100, 100), color='green')
d2 = ImageDraw.Draw(img2)
d2.text((10, 40), 'Combined', fill=(0,0,0))
b2 = io.BytesIO(); img2.save(b2, format='PNG'); b2.seek(0)
page.insert_image(fitz.Rect(50, 50, 150, 150), stream=b2.getvalue())
doc3.set_metadata({'title': 'Combined PDF', 'author': 'Combo', 'subject': 'Combo test'})
path3 = 'test_combined.pdf'
doc3.save(path3)
doc3.close()

files = [path1, path2, path3]
for f in files:
    print('\n--- Analyzing', f)
    elements, doc, metadata = extract_all_data(f)
    print('metadata:', metadata)
    print('elements:')
    for e in elements:
        print(' ', e)
