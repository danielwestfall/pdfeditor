from pathlib import Path
import sys
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import os
os.environ['PDFEDIT_HEADLESS'] = '1'
from pdfedit import App
app = App()
app.alt_text_list = ['line1']
app._alt_text_modified = True
print('Calling _on_close (should exit or return)')
try:
    app._on_close()
    print('Close handler returned normally (headless)')
except SystemExit as e:
    print('SystemExit raised as expected:', e)
except Exception as e:
    print('Error calling _on_close:', e)

print('Now calling _apply_break_radio_groups')
try:
    app._apply_break_radio_groups()
    print('Break radio groups call completed')
except Exception as e:
    print('Error calling _apply_break_radio_groups:', e)
