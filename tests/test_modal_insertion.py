import os
import pytest

# ensure headless mode for UI
os.environ['PDFEDIT_HEADLESS'] = '1'

from pdfedit import App


def test_insert_into_option_updates_node_and_widgets():
    app = App()
    # prepare elements: one form node with no options
    app.elements = [{'type': 'form', 'field_type': 'Btn', 'form_label': '', 'options': []}]
    item_index = 0
    # simulate widget_map present with two option entries by creating simple mock objects
    class MockEntry:
        def __init__(self, initial=''):
            self._v = initial
        def delete(self, a, b=None):
            self._v = ''
        def insert(self, pos, text):
            self._v = text
        def get(self):
            return self._v
    e1 = MockEntry('A')
    e2 = MockEntry('B')
    app.widget_map[f"{item_index}_options"] = [e1, e2]

    # call insert helper to replace option 1
    app._insert_into_option(item_index, 0, 'Red')
    assert app.widget_map[f"{item_index}_options"][0].get() == 'Red'
    # call insert helper to set option 3 (beyond current length) -> should update node
    app._insert_into_option(item_index, 2, 'Green')
    assert app.elements[item_index]['options'][2] == 'Green'

    # confirm that inserting into existing widget does not clobber other entries
    assert app.widget_map[f"{item_index}_options"][1].get() == 'B'


def test_append_new_option_creates_node_entry_when_no_widgets():
    app = App()
    app.elements = [{'type': 'form', 'field_type': 'Btn', 'form_label': '', 'options': []}]
    idx = 0
    # no widget_map for options -> should append to node
    app._insert_into_option(idx, 0, 'Alpha')
    assert app.elements[idx]['options'][0] == 'Alpha'

