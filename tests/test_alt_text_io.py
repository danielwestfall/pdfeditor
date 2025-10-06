import tempfile
import os
from pdfedit import load_alt_text_from_path, process_alt_texts


def test_load_alt_text_from_path(tmp_path):
    p = tmp_path / 'alts.txt'
    lines = ['First alt', '', '  Second   alt  ', '\n', 'Third']
    with open(p, 'w', encoding='utf-8') as f:
        for l in lines:
            f.write(l + '\n')
    loaded = load_alt_text_from_path(str(p))
    assert loaded == ['First alt', 'Second   alt', 'Third']


def test_process_alt_texts():
    raw = ['  Hello  World ', 'HELLO world', '', 'Unique']
    # normalize only
    out = process_alt_texts(raw, dedupe=False, normalize=True, lowercase=False)
    assert out[0] == 'Hello World'
    # lowercase + dedupe should collapse duplicates
    out2 = process_alt_texts(raw, dedupe=True, normalize=True, lowercase=True)
    assert out2 == ['hello world', 'unique']
