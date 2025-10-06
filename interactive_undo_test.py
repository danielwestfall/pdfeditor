from pdfedit import App
import time

app = App()
try:
    app.withdraw(); app.update()
except Exception:
    pass

# Create a simple document
app._open_pdf_path = '<test>'
app.elements = [
    {"type":"figure","page":0,"alt":"a"},
]
app.metadata = {"Title":"t"}
app.populate_all_tabs()
print('Widgets:', list(app.widget_map.keys()))

# Focus the alt textbox and simulate typing then Ctrl+Z
tb = app.widget_map.get('0_alt')
if not tb:
    print('no textbox')
else:
    tb.focus_set(); app.update()
    # Simulate typing by inserting then generating KeyRelease events
    tb.delete('1.0', 'end'); tb.insert('1.0', 'first')
    app._push_widget_undo('0_alt', 'first')
    tb.insert('end', ' second')
    app._push_widget_undo('0_alt', 'first second')
    print('Before undo content:', tb.get('1.0','end-1c'))
    # simulate widget-local Ctrl+Z handler
    res = app._widget_undo_handler('0_alt')
    print('widget undo result:', res, 'content now:', tb.get('1.0','end-1c'))
    # simulate global Ctrl+Z (should do per-widget undo because focused)
    app._on_ctrl_z()
    print('after global Ctrl+Z content:', tb.get('1.0','end-1c'))

app.destroy()
print('done')
