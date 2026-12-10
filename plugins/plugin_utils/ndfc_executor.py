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
NDFC Module Executor — Shared module execution service for DTC pipeline plugins.

Encapsulates all NDFC module execution logic including direct module calls,
action plugin routing for modules with companion action plugins (dcnm_vrf,
dcnm_network), REST API calls, and arbitrary plugin execution.

Used by both manage_resources (create pipeline) and remove_resources (remove
pipeline) via constructor injection.
"""

from __future__ import absolute_import, division, print_function

__metaclass__ = type

from ansible.utils.display import Display

display = Display()


FABRIC_LINKS_PATH = "/appcenter/cisco/ndfc/api/v1/lan-fabric/rest/control/links/fabrics/{}"


class NdfcModuleExecutor:
    """
    Encapsulates all NDFC module execution logic.

    Handles direct module execution and action plugin routing
    for modules with companion action plugins (dcnm_vrf, dcnm_network).
    """

    # Modules with companion action plugins that must be invoked to replicate
    # native Ansible task execution (e.g. fabric discovery, metadata injection).
    MODULES_WITH_ACTION_PLUGINS = frozenset({
        'cisco.dcnm.dcnm_vrf',
        'cisco.dcnm.dcnm_network',
    })

    def __init__(self, action_module, task_vars, tmp=None):
        """
        Initialize the executor.

        Args:
            action_module: Reference to the ActionModule instance for _execute_module.
            task_vars: Ansible task variables.
            tmp: Temporary directory (Ansible internal).
        """
        self.action_module = action_module
        self.task_vars = task_vars
        self.tmp = tmp

    def execute(self, module_name, state, config, fabric_name, save=None, deploy=None, fabric_param='fabric', skip_validation=None, patch_version=None):
        """
        Execute an NDFC Ansible module.

        Supports configurable fabric parameter name to handle both
        standard modules (fabric:) and dcnm_vpc_pair/dcnm_links (src_fabric:).
        When fabric_param is None, no fabric parameter is added (e.g. dcnm_fabric
        embeds the fabric name inside config).

        For modules with companion action plugins (dcnm_vrf, dcnm_network),
        delegates to the action plugin via action_loader so execution matches
        native Ansible task behavior.

        Args:
            module_name: Fully qualified module name (e.g. 'cisco.dcnm.dcnm_vrf').
            state: Module state parameter.
            config: Configuration data to send.
            fabric_name: Fabric name for fabric parameter.
            deploy: Whether to deploy (None = omit parameter).
            fabric_param: Fabric parameter name ('fabric', 'src_fabric', or None).
            patch_version: Optional network version control for create/update states.

        Returns:
            Module result dict.
        """
        # Strip omit placeholders from config before passing to modules.
        # Ansible's TaskExecutor calls remove_omit() on module_args for native
        # YAML tasks, but our programmatic invocation bypasses that path.
        config = self._remove_omit_placeholders(config)

        module_args = {
            'state': state,
            'config': config,
        }
        if fabric_param is not None:
            module_args[fabric_param] = fabric_name
        if save is not None:
            module_args['save'] = save
        if deploy is not None:
            module_args['deploy'] = deploy
        if skip_validation is not None:
            module_args['skip_validation'] = skip_validation

        if module_name in ('cisco.dcnm.dcnm_network', 'cisco.dcnm.dcnm_interface') and state in ('merged', 'replaced', 'overridden', 'deleted'):
            if isinstance(patch_version, str):
                patch_version = patch_version.strip()
            if patch_version not in (None, ''):
                module_args.update(self._remove_omit_placeholders({'patch_version': patch_version}))
            elif module_name == 'cisco.dcnm.dcnm_network':
                # Capability off: NaC must omit patch_version AND strip ipv4_acl_in
                # from every outgoing record — including previous records forwarded
                # for selective deletion (diff.removed), which may still carry it.
                # config here is already a fresh copy (_remove_omit_placeholders),
                # so sanitizing it does not mutate the saved model or diff records.
                module_args['config'] = self._strip_network_ipv4_acl_in(module_args['config'])

        if module_name == 'cisco.dcnm.dcnm_policy':
            module_args['use_desc_as_key'] = True

        if module_name in self.MODULES_WITH_ACTION_PLUGINS:
            return self._execute_via_action_plugin(module_name, module_args)

        return self.action_module._execute_module(
            module_name=module_name,
            module_args=module_args,
            task_vars=self.task_vars,
            tmp=self.tmp,
        )

    def execute_rest(self, method, path, json_data=None):
        """
        Execute a dcnm_rest API call.

        Args:
            method: HTTP method (GET, POST, etc.).
            path: NDFC API path.
            json_data: Optional JSON string for request body (POST/PUT).

        Returns:
            Module result dict.
        """
        module_args = {"method": method, "path": path}
        if json_data is not None:
            module_args["json_data"] = json_data
        return self.action_module._execute_module(
            module_name="cisco.dcnm.dcnm_rest",
            module_args=module_args,
            task_vars=self.task_vars,
            tmp=self.tmp,
        )

    def confirm_empty_fabric_links(self, fabric_name):
        """
        Confirm that an empty dcnm_links query is a valid empty inventory and not a failed read.

        dcnm_links returns an empty response for an HTTP failure as well as for a fabric
        without links, so the same read is repeated with dcnm_rest, which reports the HTTP status.

        Returns:
            Tuple (confirmed, detail): confirmed is True for HTTP 200 with a list (or no data); detail describes the failure.
        """
        result = self.execute_rest("GET", FABRIC_LINKS_PATH.format(fabric_name))
        if not isinstance(result, dict):
            return False, "unexpected result {0!r}".format(result)
        response = result.get('response')
        if isinstance(response, dict) and response.get('RETURN_CODE') == 200 and (isinstance(response.get('DATA'), list) or response.get('DATA') in (None, {})):
            return True, ''
        failure = response if isinstance(response, dict) else result.get('msg') or result
        if isinstance(failure, dict):
            failure = "HTTP {0}: {1}".format(failure.get('RETURN_CODE', '?'), failure.get('MESSAGE') or failure.get('DATA') or '')
        return False, str(failure)[:300]

    def execute_plugin(self, module_name, module_args):
        """
        Execute an arbitrary action plugin by FQCN.

        Delegates to _execute_via_action_plugin which handles action_loader
        dispatch, task state save/restore, and plugin invocation.

        Args:
            module_name: Fully qualified action plugin name
                         (e.g. 'cisco.nac_dc_vxlan.dtc.prepare_msite_data').
            module_args: Dict of plugin arguments.

        Returns:
            Plugin result dict.
        """
        return self._execute_via_action_plugin(module_name, module_args)

    @staticmethod
    def _strip_network_ipv4_acl_in(config):
        """Return a copy of a dcnm_network config with ``ipv4_acl_in`` removed.

        Used when the IPv4-ACL SMU capability is not enabled: every outgoing
        network record must omit ``ipv4_acl_in`` (and the call omits
        ``patch_version``), including previous records forwarded for selective
        deletion that may still carry the key. Builds new structures so the
        saved model and shared diff records are never mutated.
        """
        if isinstance(config, list):
            return [NdfcModuleExecutor._strip_network_ipv4_acl_in(item) for item in config]
        if isinstance(config, dict):
            return {
                key: value
                for key, value in config.items()
                if key != 'ipv4_acl_in'
            }
        return config

    @staticmethod
    def _remove_omit_placeholders(data):
        """Recursively remove dict entries whose values contain '__omit_place_holder__'.

        Replicates the behaviour of Ansible's TaskExecutor.remove_omit() which
        strips omit sentinel values from module_args before module invocation.
        When modules are called programmatically via _execute_via_action_plugin,
        that native stripping is bypassed — this method fills the gap.
        """
        if isinstance(data, list):
            return [NdfcModuleExecutor._remove_omit_placeholders(item) for item in data]
        if isinstance(data, dict):
            cleaned = {}
            for key, value in data.items():
                if isinstance(value, str) and '__omit_place_holder__' in value:
                    continue
                cleaned[key] = NdfcModuleExecutor._remove_omit_placeholders(value)
            return cleaned
        return data

    def _execute_via_action_plugin(self, module_name, module_args):
        """
        Execute an NDFC module through its companion action plugin.

        Some NDFC modules (dcnm_vrf, dcnm_network) have action plugins that
        perform fabric discovery and inject metadata before running the module.
        Ansible's task executor invokes these automatically for native tasks.
        This method replicates that routing for programmatic calls.

        Args:
            module_name: Fully qualified module name (e.g. 'cisco.dcnm.dcnm_vrf').
            module_args: Dict of module arguments (fabric, state, config, etc.).

        Returns:
            Module result dict.
        """
        original_args = self.action_module._task.args
        original_action = self.action_module._task.action

        try:
            self.action_module._task.args = module_args
            self.action_module._task.action = module_name

            action_plugin = self.action_module._shared_loader_obj.action_loader.get(
                module_name,
                task=self.action_module._task,
                connection=self.action_module._connection,
                play_context=self.action_module._play_context,
                loader=self.action_module._loader,
                templar=self.action_module._templar,
                shared_loader_obj=self.action_module._shared_loader_obj,
            )

            if action_plugin is None:
                return {
                    'failed': True,
                    'msg': f"Action plugin '{module_name}' not found via action_loader",
                }

            return action_plugin.run(task_vars=self.task_vars, tmp=self.tmp)
        finally:
            self.action_module._task.args = original_args
            self.action_module._task.action = original_action
