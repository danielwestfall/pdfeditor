import os
os.environ['PDFEDIT_HEADLESS'] = '1'

from pdfedit import App


def test_chooser_simulated_actions_update_tooltip_and_options():
    app = App()
    # create a form node
    app.elements = [{'type':'form','field_type':'Btn','form_label':'','options':[]}]
    idx = 0
    # simulate tooltip textbox by providing a mock with insert/get
    class MockTip:
        def __init__(self): self._v = ''
        def insert(self, pos, text):
            if self._v == '': self._v = text
            else: self._v += '\n' + text
        def get(self, a, b=None): return self._v
    tip = MockTip()

    ok = app.chooser_insert_into_tooltip(idx, 'Candidate A', tip_widget=tip)
    assert ok
    assert tip.get('1.0','end-1c') == 'Candidate A'

    # append new option
    ok2 = app.chooser_append_new_option(idx, 'Option One')
    assert ok2
    assert app.elements[idx]['options'] == ['Option One']

    # now insert into existing widget slot using _insert_into_option
    # create mock widgets in widget_map
    class MockEntry:
        def __init__(self, v=''): self._v=v
        def delete(self, a, b=None): self._v = ''
        def insert(self, pos, text): self._v = text
        def get(self): return self._v
    app.widget_map[f"{idx}_options"] = [MockEntry('Old1'), MockEntry('Old2')]
    # insert into opt 2
    app._insert_into_option(idx, 1, 'Inserted')
    assert app.widget_map[f"{idx}_options"][1].get() == 'Inserted'
    # ensure node options reflect widgets
    assert app.elements[idx]['options'][0] == 'Old1'
    assert app.elements[idx]['options'][1] == 'Inserted'
