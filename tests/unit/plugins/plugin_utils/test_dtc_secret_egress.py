# Copyright (c) 2026 Cisco Systems, Inc. and its affiliates
#
# SPDX-License-Identifier: MIT

"""Unit tests for what DTC plugins return and log (no secrets on egress)."""

from __future__ import absolute_import, division, print_function

__metaclass__ = type

import unittest
from unittest import mock

from ansible_collections.cisco.nac_dc_vxlan.plugins.action.dtc.fabric_deploy_manager import (
    _response_status,
)
from ansible_collections.cisco.nac_dc_vxlan.plugins.action.dtc.remove_resources import (
    ResourceRemover,
)
from ansible_collections.cisco.nac_dc_vxlan.plugins.plugin_utils.dtc_action_base import (
    DtcPipelineActionBase,
)
from ansible_collections.cisco.nac_dc_vxlan.plugins.plugin_utils.pipeline_base import (
    PipelineRunnerBase,
)
from ansible_collections.cisco.nac_dc_vxlan.plugins.plugin_utils.secret_manager import (
    MASK,
    SecretManager,
)


class TestStepSummary(unittest.TestCase):

    def test_success_step_drops_module_output(self):
        step = {
            'resource_name': 'fabric', 'module': 'dcnm_fabric', 'status': 'success',
            'changed': True, 'items': 1, 'reason': None,
            'result': {'msg': 'ok', 'invocation': {'module_args': {'BGP_AUTH_KEY': 'k'}},
                       'diff': [{'x': 1}], 'response': [{'DATA': 'cfg'}]},
        }
        self.assertEqual(DtcPipelineActionBase._summarize_step(step), {
            'resource_name': 'fabric', 'module': 'dcnm_fabric', 'status': 'success',
            'changed': True, 'items': 1, 'msg': 'ok',
        })

    def test_failed_step_keeps_error_message(self):
        step = {'resource_name': 'policy', 'status': 'failed',
                'result': {'failed': True, 'msg': {'RETURN_CODE': 400, 'DATA': 'echo'}}}
        summary = DtcPipelineActionBase._summarize_step(step)
        self.assertTrue(summary['failed'])
        self.assertEqual(summary['msg'], {'RETURN_CODE': 400, 'DATA': 'echo'})

    def test_non_dict_step(self):
        self.assertEqual(DtcPipelineActionBase._summarize_step('x'), {})

    def test_msite_summary_keeps_only_deploy_fields(self):
        msite = {'child_fabrics_data': {
            'child1': {'attributes': {'BGP_AUTH_KEY': 'secret'},
                       'switches': [{'hostname': 'bgw1', 'serial_number': 'S1',
                                     'role': 'border_gateway', 'mgmt_ip_address': 'x'}]},
            'child2': {},
        }}
        self.assertEqual(DtcPipelineActionBase._summarize_msite_data(msite), {'child_fabrics_data': {
            'child1': {'switches': [{'hostname': 'bgw1', 'serial_number': 'S1', 'role': 'border_gateway'}]},
            'child2': {'switches': []},
        }})
        self.assertIsNone(DtcPipelineActionBase._summarize_msite_data(None))

    def test_response_status_leaves_out_data(self):
        status = _response_status({'RETURN_CODE': 500, 'METHOD': 'POST', 'MESSAGE': 'err', 'DATA': 'secret'})
        self.assertEqual(status, 'RETURN_CODE=500, METHOD=POST, MESSAGE=err')
        self.assertNotIn('secret', _response_status(['secret']))


class TestSwitchCredentials(unittest.TestCase):

    def _runner(self, plugin_result):
        executor = mock.Mock()
        executor.execute_plugin.return_value = plugin_result
        return mock.Mock(executor=executor, secret_manager=SecretManager(), data_model={'vxlan': {}})

    def test_credentials_added_and_registered_for_masking(self):
        inv = [{'seed_ip': '10.0.0.1'}]
        updated = [{'seed_ip': '10.0.0.1', 'user_name': 'admin', 'password': 'Switch-Pass-1',
                    'poap': [{'discovery_password': 'Disc-Pass-2'}]}]
        runner = self._runner({'retrieve_failed': False, 'updated_inv_list': updated})
        out = PipelineRunnerBase._with_switch_credentials(runner, inv)
        self.assertIs(out, updated)
        self.assertEqual(inv, [{'seed_ip': '10.0.0.1'}])
        args = runner.executor.execute_plugin.call_args[0]
        self.assertEqual(args[0], 'cisco.nac_dc_vxlan.common.get_credentials')
        self.assertEqual(args[1]['inv_list'], inv)
        self.assertEqual(runner.secret_manager.redact('Switch-Pass-1 Disc-Pass-2'), MASK + ' ' + MASK)

    def test_retrieve_failure_raises(self):
        runner = self._runner({'retrieve_failed': True, 'msg': 'ndfc_switch_password must be set'})
        with self.assertRaises(RuntimeError) as ctx:
            PipelineRunnerBase._with_switch_credentials(runner, [{}])
        self.assertIn('must be set', str(ctx.exception))


class TestRemoveEntryData(unittest.TestCase):

    def test_module_data_falls_back_to_data(self):
        # Inventory no longer stores module_data: overridden must get the real
        # switch list, never [] (which would remove every switch).
        entry = {'data': [{'seed_ip': '10.0.0.1'}]}
        self.assertEqual(ResourceRemover._entry_data(entry, 'module_data'), entry['data'])

    def test_module_data_used_when_present(self):
        entry = {'data': [1], 'module_data': [2]}
        self.assertEqual(ResourceRemover._entry_data(entry, 'module_data'), [2])

    def test_other_key_missing_is_empty(self):
        self.assertEqual(ResourceRemover._entry_data({'data': [1]}, 'data_full'), [])


if __name__ == '__main__':
    unittest.main()
