# Copyright (c) 2026 Cisco Systems, Inc. and its affiliates
#
# Permission is hereby granted, free of charge, to any person obtaining a copy of
# this software and associated documentation files (the "Software"), to deal in
# the Software without restriction, including without limitation the rights to
# use, copy, modify, merge, publish, distribute, sublicense, and/or sell copies of
# the Software, and to permit persons to whom the Software is furnished to do so,
# subject to the following conditions:
#
# The above copyright notice and this permission notice shall be included in all
# copies or substantial portions of the Software.
#
# THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
# IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY, FITNESS
# FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE AUTHORS OR
# COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER LIABILITY, WHETHER
# IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM, OUT OF OR IN
# CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE SOFTWARE.
#
# SPDX-License-Identifier: MIT

"""
DTC Pipeline Action Base — Shared ActionBase for pipeline-driven DTC plugins.

Provides the common Ansible ActionBase wrapper used by both manage_resources
and remove_resources. Handles parameter validation, verbose registry
validation, error handling, and changed aggregation.

Concrete subclasses implement _create_runner() to return the appropriate
pipeline runner (Factory Method pattern).
"""

from __future__ import absolute_import, division, print_function

__metaclass__ = type

from abc import abstractmethod

from ansible.module_utils.parsing.convert_bool import boolean
from ansible.plugins.action import ActionBase
from ansible.utils.display import Display

from ansible_collections.cisco.nac_dc_vxlan.plugins.plugin_utils.registry_loader import (
    RegistryLoader,
)
from ansible_collections.cisco.nac_dc_vxlan.plugins.plugin_utils.ndfc_executor import (
    NdfcModuleExecutor,
)
from ansible_collections.cisco.nac_dc_vxlan.plugins.plugin_utils.secret_manager import (
    SecretManager,
)

display = Display()


class DtcPipelineActionBase(ActionBase):
    """
    Shared ActionBase for pipeline-driven DTC plugins.

    Handles parameter validation, verbose registry validation,
    error handling, and changed aggregation. Concrete subclasses
    implement _create_runner() to produce the appropriate pipeline runner.
    """

    REQUIRED_PARAMS = [
        'fabric_type', 'fabric_name', 'data_model', 'resource_data', 'change_flags',
    ]

    # Subclasses set this for error messages (e.g., 'Manage resources', 'Remove resources')
    OPERATION_LABEL = None

    # Fields copied from each pipeline step into the summary returned to Ansible.
    # Raw module output (invocation / diff / response) is left out unless
    # debug_module_output is enabled, because it echoes resolved secrets.
    SUMMARY_STEP_KEYS = ('resource_name', 'module', 'status', 'changed', 'reason', 'items')

    # Per-switch fields the deploy stage reads from create_result.msite_data
    # (fabric_deploy_manager._get_bgw_preview_serials).
    MSITE_SWITCH_KEYS = ('hostname', 'serial_number', 'role')

    @abstractmethod
    def _create_runner(self, params, executor, task_vars):
        """
        Factory method: return the concrete PipelineRunnerBase subclass.

        Args:
            params: Dict of task args from the role task YAML.
            executor: NdfcModuleExecutor instance.
            task_vars: Ansible task variables.

        Returns:
            A PipelineRunnerBase subclass instance.
        """

    def run(self, tmp=None, task_vars=None):
        results = super(DtcPipelineActionBase, self).run(tmp, task_vars)
        task_vars = task_vars or {}

        # Validate required parameters
        params = self._task.args

        missing = [p for p in self.REQUIRED_PARAMS if p not in params]
        if missing:
            results['failed'] = True
            results['msg'] = f"Missing required parameters: {missing}"
            return results

        # Run registry validation at verbose level
        if display.verbosity >= 3:
            collection_path = RegistryLoader.get_collection_path()
            validation = RegistryLoader.validate_all(collection_path)
            if not validation['valid']:
                display.warning(
                    f"Registry validation errors: {validation['errors']}"
                )
            if validation['warnings']:
                display.warning(
                    f"Registry validation warnings: {validation['warnings']}"
                )

        # By default Ansible gets a short summary per step. The full module
        # output (and the full multisite child-fabric data) is returned only
        # when the user asks for it, because it echoes resolved secrets.
        debug_output = boolean(params.get('debug_module_output', False), strict=False)

        secret_manager = SecretManager(
            task_vars=task_vars,
            data_model=params.get('data_model'),
            templar=self._templar,
            scan_environment=debug_output,
        )
        msite_summary = None

        try:
            executor = NdfcModuleExecutor(
                self, task_vars, tmp, secret_manager=secret_manager
            )
            runner = self._create_runner(params, executor, task_vars)
            result = runner.run_pipeline()

            step_results = result.get('results', [])
            results['msg'] = result.get('msg')
            if result.get('failed'):
                results['failed'] = True
            else:
                # Set changed if any step reported changes
                results['changed'] = any(
                    r.get('changed', False) for r in step_results
                )

            msite_summary = self._summarize_msite_data(result.get('msite_data'))
            if debug_output:
                results['results'] = step_results
                if result.get('msite_data') is not None:
                    results['msite_data_debug'] = result['msite_data']
            else:
                results['results'] = [self._summarize_step(r) for r in step_results]

        except Exception as e:
            results['failed'] = True
            results['msg'] = f"{self.OPERATION_LABEL} failed: {str(e)}"

        # Mask known secret values in what is returned: the short summary by
        # default (error messages included), the full output in debug mode.
        results = secret_manager.redact(results)

        # Added after masking: the summary holds only switch names, serials and
        # roles, which deploy reads and which value-based masking must not alter.
        if msite_summary is not None:
            results['msite_data'] = msite_summary
        return results

    @classmethod
    def _summarize_step(cls, step):
        # Short, secret-free view of one pipeline step for the Ansible result.
        if not isinstance(step, dict):
            return {}
        summary = {
            key: step[key] for key in cls.SUMMARY_STEP_KEYS
            if step.get(key) is not None
        }
        module_result = step.get('result')
        if isinstance(module_result, dict):
            msg = module_result.get('msg')
            if step.get('status') == 'failed' or module_result.get('failed'):
                # Keep the error for troubleshooting; known secrets are masked.
                summary['failed'] = True
                if msg is not None:
                    summary['msg'] = msg
            elif isinstance(msg, str) and msg:
                summary['msg'] = msg
        return summary

    @classmethod
    def _summarize_msite_data(cls, msite_data):
        # Keep only what deploy needs: child fabric names and, per switch,
        # hostname / serial number / role. Child-fabric attributes (which hold
        # BGP_AUTH_KEY, AAA_SERVER_CONF, ...) are dropped.
        if not isinstance(msite_data, dict):
            return None
        children = msite_data.get('child_fabrics_data') or {}
        summary = {}
        for fabric_name, child in children.items():
            switches = child.get('switches') if isinstance(child, dict) else None
            summary[fabric_name] = {
                'switches': [
                    {key: switch[key] for key in cls.MSITE_SWITCH_KEYS if key in switch}
                    for switch in (switches or [])
                    if isinstance(switch, dict)
                ],
            }
        return {'child_fabrics_data': summary}
