from pathlib import Path
root = Path(r'C:/Users/clean/Desktop/upgrade')
mapping = {
    'open_white.png':'open_dark.png', 'open_black.png':'open_light.png',
    'save_white.png':'save_dark.png','save_black.png':'save_light.png',
    'settings_white.png':'prefs_dark.png','settings_black.png':'prefs_light.png'
}
for src, dstname in mapping.items():
    s = root / src
    if s.exists():
        dst = root / 'assets' / 'icons' / dstname
        dst.parent.mkdir(parents=True, exist_ok=True)
        with s.open('rb') as fsrc, dst.open('wb') as fdst:
            fdst.write(fsrc.read())
        print('Copied', s, '->', dst)
    else:
        print('Not found', s)
