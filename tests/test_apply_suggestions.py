import os
import pytest
os.environ['PDFEDIT_HEADLESS'] = '1'

from pdfedit import apply_suggestions_to_node


def test_apply_suggestions_to_node_replaces_tooltip_and_options():
    node = {'type': 'form', 'field_type': 'Btn', 'form_label': 'old', 'options': ['x','y']}
    widget_map = {}
    new_tooltip = 'New tooltip'
    new_options = ['One', 'Two', 'Three']
    node2, wm2 = apply_suggestions_to_node(node, 0, new_tooltip, new_options, widget_map)
    assert node2['form_label'] == new_tooltip
    # existing options should be preserved and suggestions appended
    assert node2['options'][:5] == ['x', 'y', 'One', 'Two', 'Three']

def test_apply_suggestions_to_node_handles_no_widgets():
    node = {'type': 'form', 'field_type': 'Btn', 'form_label': '', 'options': []}
    wm = {}
    node2, wm2 = apply_suggestions_to_node(node, 0, 't', ['A'], wm)
    assert node2['form_label'] == 't'
    assert node2['options'][0] == 'A'
