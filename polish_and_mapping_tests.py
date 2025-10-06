from pdfedit import App
import tkinter

app = App()
try:
    app.withdraw(); app.update()
except Exception:
    pass

# wrap populate_all_tabs to count calls
call_count = {'populate': 0}
orig_pop = app.populate_all_tabs

def wrapped_pop():
    call_count['populate'] += 1
    return orig_pop()

app.populate_all_tabs = wrapped_pop

# set elements with multiple types
app.elements = [
    {"type":"figure","page":0,"alt":"fig1"},
    {"type":"actual_text","page":0,"actual_text":"act1"},
    {"type":"form","page":0,"field_type":"Tx","field_name":"f1","form_label":"lbl1","options":[]},
    {"type":"form","page":0,"field_type":"Btn","field_name":"rb1","form_label":"rb label","options":["A","B"]}
]
app.metadata = {"Title":"t"}

app.populate_all_tabs()
print('populate called:', call_count['populate'])

# Check mapping for each widget and their children
for key, widget in app.widget_map.items():
    mapped = False
    try:
        if id(widget) in app._widget_to_key:
            mapped = True
        else:
            for c in getattr(widget, 'winfo_children', lambda: [])():
                if id(c) in app._widget_to_key:
                    mapped = True; break
    except Exception:
        mapped = False
    print('mapped?', key, mapped)

# Test per-widget undo doesn't trigger populate
tb = app.widget_map.get('0_alt')
if tb:
    app._on_widget_focused('0_alt', tb)
    tb.delete('1.0', 'end'); tb.insert('1.0', 'one')
    app._push_widget_undo('0_alt', 'one')
    tb.insert('end', ' two')
    app._push_widget_undo('0_alt', 'one two')
    before = call_count['populate']
    app._on_ctrl_z()
    after = call_count['populate']
    print('populate before/after per-widget undo:', before, after)
    print('tb content after per-widget undo:', tb.get('1.0', 'end-1c'))
else:
    print('no 0_alt widget')

# Test suppression when focused widget has suppress flag but no mapping
temp = tkinter.Entry(app)
try:
    temp._suppress_global_undo = True
    temp.focus_set(); app.update()
    before = call_count['populate']
    app._on_ctrl_z()
    after = call_count['populate']
    print('populate before/after suppressed no-mapping focus:', before, after)
except Exception as e:
    print('suppression test error', e)

app.destroy()
print('done')
