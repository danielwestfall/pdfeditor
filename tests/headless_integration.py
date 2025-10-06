import os
import sys
from pathlib import Path

# Force headless for the app to avoid GUI startup
os.environ['PDFEDIT_HEADLESS'] = '1'

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from pdfedit import App

app = App()
print('App headless flag:', getattr(app, '_headless', False))

# pick two representative PDFs
candidates = ['test_metadata_only.pdf', 'test_image_only.pdf']
for name in candidates:
    p = ROOT / name
    if p.exists():
        try:
            print('Opening', p.name)
            app.open_pdf_path(str(p))
            print('  -> elements loaded:', len(getattr(app, 'elements', [])))
        except Exception as e:
            print('  -> ERROR:', e)
    else:
        print('  -> skipped (not found):', p)

print('Done')
