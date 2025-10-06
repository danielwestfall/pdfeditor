from pdfedit import App

app = App()
try:
    app.withdraw(); app.update()
except Exception:
    pass

# Create fake elements to populate a variety of widgets
app._open_pdf_path = '<test>'
app.elements = [
    {"type":"figure","page":0,"alt":"a"},
    {"type":"actual_text","page":0,"actual_text":"t"},
    {"type":"form","field_type":"Tx","field_name":"f1","form_label":"L1","options":[]},
    {"type":"form","field_type":"Btn","field_name":"f2","form_label":"L2","options":["A","B"]}
]
app.populate_all_tabs()

# Print which widget ids have mapping
print('widget_map keys:', list(app.widget_map.keys()))
for k,w in app.widget_map.items():
    widgets_to_check = []
    if isinstance(w, list):
        widgets_to_check.extend(w)
    else:
        widgets_to_check.append(w)
        try:
            widgets_to_check.extend(w.winfo_children())
        except Exception:
            pass
    mapped = any(app._widget_to_key.get(id(x)) == k for x in widgets_to_check)
    print('mapped?', k, mapped)

app.destroy()
print('mapping test done')
