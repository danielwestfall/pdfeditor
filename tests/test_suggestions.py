import os
import pytest
from pdfedit import apply_suggestions_to_node, detect_nearby_text_for_form

def test_apply_suggestions_to_node_basic():
    node = {'type':'form','field_type':'Btn','form_label':'Old','options':['A','B']}
    # call the actual function signature: (node, item_index, suggested_tooltip, suggested_options, widget_map)
    out_node, out_wm = apply_suggestions_to_node(node, 0, 'New Tip', ['X','Y','Z'], {})
    assert out_node['form_label'] == 'New Tip'
    # the implementation appends suggested options if existing options are present
    assert out_node['options'] == ['A', 'B', 'X', 'Y', 'Z']

def test_apply_suggestions_with_widget_map_fallback():
    # when widget_map is empty, function should still mutate node in-place
    node = {'type':'form','field_type':'Btn','form_label':'Old','options':[]}
    out_node, out_wm = apply_suggestions_to_node(node, 1, 'Tip', ['One','Two'], {})
    assert out_node.get('form_label') == 'Tip'
    assert out_node.get('options') == ['One','Two']

@pytest.mark.parametrize('fake_node', [
    {'page':0,'bbox':[10,10,100,50],'field_type':'Btn'},
    {'page':0,'bbox':[50,50,200,120],'field_type':'Tx'}
])
def test_detect_nearby_text_smoke(fake_node):
    # Without a real doc, call should return the expected dict shape
    res = detect_nearby_text_for_form(fake_node, doc=None)
    assert isinstance(res, dict)
    assert 'suggested_tooltip' in res and 'suggested_options' in res
