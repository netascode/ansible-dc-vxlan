# -*- coding: utf-8 -*-
# Regression test: a duplicate key next to a YAML merge must stop validation, whatever the spelling of the merge key.
from __future__ import absolute_import, division, print_function

__metaclass__ = type

import importlib.util
import os

import pytest
import yaml

from ansible_collections.cisco.nac_dc_vxlan.plugins.action.common import nac_dc_validate as validate

MERGE_SPELLINGS = {
    'plain': 'vxlan:\n  overlay:\n    networks:\n      - <<: {name: BLUE, net_id: 50100}\n        vlan_id: 100\n        vlan_id: 101\n',
    'escaped': 'vxlan:\n  overlay:\n    networks:\n      - "\\u003c\\u003c": {name: BLUE, net_id: 50100}\n        vlan_id: 100\n        vlan_id: 101\n',
    'tagged': 'vxlan:\n  overlay:\n    networks:\n      - !!merge "\\u003c\\u003c": {name: BLUE, net_id: 50100}\n        vlan_id: 100\n        vlan_id: 101\n',
}
DUPLICATE_WITHOUT_MERGE = 'vxlan:\n  overlay:\n    networks:\n      - name: BLUE\n        vlan_id: 100\n        vlan_id: 101\n'
MERGE_WITHOUT_DUPLICATE = 'vxlan:\n  overlay:\n    networks:\n      - !!merge "\\u003c\\u003c": {name: BLUE, net_id: 50100}\n        vlan_id: 101\n'


def _write(tmp_path, name, text):
    path = tmp_path / name
    path.write_text(text)
    return str(path)


@pytest.mark.parametrize('spelling', sorted(MERGE_SPELLINGS))
def test_merge_key_is_detected(tmp_path, spelling):
    path = _write(tmp_path, spelling + '.yml', MERGE_SPELLINGS[spelling])
    assert validate._has_merge_key(path) is True


def test_no_merge_key_without_merge(tmp_path):
    path = _write(tmp_path, 'plain.yml', DUPLICATE_WITHOUT_MERGE)
    assert validate._has_merge_key(path) is False


@pytest.mark.parametrize('spelling', sorted(MERGE_SPELLINGS))
def test_duplicate_next_to_merge_is_rejected(tmp_path, spelling):
    path = _write(tmp_path, spelling + '.yml', MERGE_SPELLINGS[spelling])
    with pytest.raises(validate.ModelFileError) as error:
        validate._check_model_files([path])
    assert os.path.basename(path) in str(error.value)


def test_merge_without_duplicate_is_accepted(tmp_path):
    path = _write(tmp_path, 'ok.yml', MERGE_WITHOUT_DUPLICATE)
    validate._check_model_files([path])
    data = yaml.safe_load(open(path).read().replace('!!merge "\\u003c\\u003c"', '<<'))
    assert data['vxlan']['overlay']['networks'][0]['vlan_id'] == 101
