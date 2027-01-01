# -*- coding: utf-8 -*-
# The validate role always checks the data model against the schema shipped in nac/schema.yaml.
from __future__ import absolute_import, division, print_function

__metaclass__ = type

import os
from unittest.mock import MagicMock

import pytest

from ansible_collections.cisco.nac_dc_vxlan.plugins.action.common import nac_dc_validate as validate
from ansible_collections.cisco.nac_dc_vxlan.plugins.plugin_utils.registry_loader import RegistryLoader

ROLE_PATH = os.path.join(RegistryLoader.get_collection_path(), 'roles', 'validate')
VALID = 'vxlan:\n  fabric:\n    name: fabric1\n    type: ISN\n'
UNKNOWN_KEY = VALID + '    unknown_key: true\n'
RULE_VIOLATION = VALID.replace('ISN', 'VXLAN_EVPN')
UNSUPPORTED_TYPE = VALID.replace('ISN', 'UNSUPPORTED')


def _run(tmp_path, model, **extra_args):
    (tmp_path / 'fabric.yaml').write_text(model)
    task = MagicMock(async_val=0)
    task.args = dict(rules=os.path.join(ROLE_PATH, 'files', 'rules', ''), enhanced_rules='', mdata=str(tmp_path), **extra_args)
    action = validate.ActionModule(task, MagicMock(), MagicMock(), MagicMock(), MagicMock(), MagicMock())
    return action.run(task_vars={'role_path': ROLE_PATH})


def test_valid_model_passes(tmp_path):
    result = _run(tmp_path, VALID)
    assert not result['failed'], result['msg']
    assert result['data']['vxlan']['fabric']['name'] == 'fabric1'


def test_unknown_key_is_rejected(tmp_path):
    result = _run(tmp_path, UNKNOWN_KEY)
    assert result['failed']
    assert 'vxlan.fabric.unknown_key: Unexpected element' in result['msg']


def test_schema_cannot_be_overridden(tmp_path):
    other_schema = tmp_path / 'other_schema.yaml'
    other_schema.write_text('vxlan: any()\n')
    model_dir = tmp_path / 'model'
    model_dir.mkdir()
    assert _run(model_dir, UNKNOWN_KEY, schema=str(other_schema))['failed']


def test_missing_schema_fails(tmp_path, monkeypatch):
    monkeypatch.setattr(validate.RegistryLoader, 'get_collection_path', staticmethod(lambda: str(tmp_path)))
    result = _run(tmp_path, VALID)
    assert result['failed']
    assert 'does not appear to exist' in result['msg']


@pytest.mark.parametrize('model', [UNKNOWN_KEY, RULE_VIOLATION, UNSUPPORTED_TYPE])
def test_failure_does_not_return_the_model(tmp_path, model):
    result = _run(tmp_path, model)
    assert result['failed']
    assert result['msg']
    assert 'data' not in result
