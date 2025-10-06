from pdfedit import App

# Create the app but do not enter mainloop; inspect top-level widgets
app = App()
print('App created')
children = app.winfo_children()
print('Top-level children:', [type(c).__name__ + ':' + getattr(c, 'winfo_class', lambda: '')() for c in children])
print('Control frame child count:', len(app.control_frame.winfo_children()))
app.destroy()
