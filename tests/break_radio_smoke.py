import os
os.environ['PDFEDIT_HEADLESS'] = '1'
from pdfedit import App
app = App()
try:
    app._apply_break_radio_groups()
    print('Applied break radio groups (no error)')
except Exception as e:
    print('Error applying break radio groups:', e)
