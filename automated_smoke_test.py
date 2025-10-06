from pdfedit import App
import time

# Create the app (no mainloop) and inject a small set of elements
app = App()
# Hide the window so tests can run headless
try:
    app.withdraw()
    app.update()
except Exception:
    pass
app._open_pdf_path = '<test>'
app.doc = None
app.elements = [
    {"type": "figure", "page": 0, "alt": "figure alt1", "bbox": None},
    {"type": "actual_text", "page": 0, "actual_text": "act1", "bbox": None},
    {"type": "form", "field_type": "Tx", "field_name": "f1", "form_label": "label1", "options": []}
]
app.metadata = {"Title": "Test Doc"}

# populate widgets
app.populate_all_tabs()
print('populate_all_tabs done; widgets:', list(app.widget_map.keys()))

# Test per-widget undo for figure alt textbox
fig_widget = app.widget_map.get('0_alt')
if fig_widget is None:
    print('Figure widget not found')
else:
    original = fig_widget.get('1.0', 'end-1c')
    print('Original figure alt:', repr(original))
    # simulate focus and starting edit
    app._on_widget_focused('0_alt', fig_widget)
    # simulate user typing
    fig_widget.delete('1.0', 'end')
    fig_widget.insert('1.0', 'modified alt')
    # push last state so undo has something
    app._push_widget_undo('0_alt', 'modified alt')
    # call widget undo handler
    res = app._widget_undo_handler('0_alt')
    after = fig_widget.get('1.0', 'end-1c')
    print('After widget undo returned:', res, 'content:', repr(after))

# Test metadata entry mapping and ctrl-z fallback
meta_widget = app.widget_map.get('meta_dc:title')
if meta_widget:
    print('Meta widget initial:', meta_widget.get())
    app._on_widget_focused('meta_dc:title', meta_widget)
    meta_widget.delete(0, 'end')
    meta_widget.insert(0, 'New Title')
    app._push_widget_undo('meta_dc:title', 'New Title')
    # simulate global Ctrl+Z which uses last focused key
    app._on_ctrl_z()
    print('Meta widget after _on_ctrl_z:', meta_widget.get())
else:
    print('Meta widget not found')

# Basic undo history: push snapshot then mutate, then call undo()
app.push_snapshot()
app.elements[0]['alt'] = 'changed_alt'
print('elements[0] alt changed to', app.elements[0]['alt'])
app.undo()
print('After document undo, elements[0] alt is', app.elements[0].get('alt'))

# Clean up
app.destroy()
print('Test completed')
