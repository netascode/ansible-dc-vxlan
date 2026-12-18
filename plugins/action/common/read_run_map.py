# Copyright (c) 2024 Cisco Systems, Inc. and its affiliates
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

from __future__ import absolute_import, division, print_function


__metaclass__ = type

from ansible.utils.display import Display
from ansible.plugins.action import ActionBase
from ansible_collections.cisco.nac_dc_vxlan.plugins.plugin_utils.helper_functions import task_var_to_bool
import os
import yaml
from ansible_collections.cisco.nac_dc_vxlan.plugins.plugin_utils.helper_functions import resolve_files_root
try:
    from yaml import CSafeLoader as _SafeLoader
except ImportError:
    from yaml import SafeLoader as _SafeLoader

display = Display()


class ActionModule(ActionBase):

    def run(self, tmp=None, task_vars=None):
        # self._supports_async = True
        results = super(ActionModule, self).run(tmp, task_vars)
        results['diff_run'] = True
        results['validate_only_run'] = False

        # Strictly convert before any early return; '-e force_run_all=true' arrives as the string 'true'
        force_run_all = task_var_to_bool(self._templar, task_vars, 'force_run_all', False)

        fabric_name = self._task.args.get('fabric_name')
        data_model = self._task.args.get('data_model')
        play_tags = self._task.args.get('play_tags')
        if fabric_name is None:
            fabric_name = data_model['vxlan']['fabric']['name']

        common_role_path = resolve_files_root(task_vars, 'validate', self._templar)

        run_map_file_path = common_role_path + f'/{fabric_name}_run_map.yml'

        if not os.path.exists(run_map_file_path):
            # Return failure if run_map file does not exist
            results['diff_run'] = False
            return results

        with open(run_map_file_path, 'r') as file:
            previous_run_map = yaml.load(file, Loader=_SafeLoader)

        # Check run map flags and if any of then is false set diff_run to false
        # to force all sections to run.
        # Set diff_run to false for any of the following conditions:
        #   - Any of the runmap flags is false
        #   - play_tags (ansible_run_tags) is something other then 'all'
        #
        for role in ['role_validate_completed', 'role_create_completed', 'role_deploy_completed', 'role_remove_completed']:
            if not previous_run_map.get(role):
                results['diff_run'] = False
                break
        # All stages of the automation must run for the diff_run framework to be enabled
        if play_tags and 'all' not in play_tags:
            results['diff_run'] = False
        # If force_run_all is True then set the diff_run flag to false
        if force_run_all:
            results['diff_run'] = False

        # If only the role_validate tag is present then set validate_only_run to true
        # This is used to prevent the diff_run map from being reset when the validate role
        # gets run in isolation.
        if len(play_tags) == 1 and 'role_validate' in play_tags:
            results['validate_only_run'] = True

        # If diff_run is false display an ansible warning message
        if not results['diff_run']:
            display.warning(
                f"Diff Run Feature is Disabled on this run for Fabric {fabric_name} "
                f"as one or more run map flags are `false` or `ansible_run_tags` is not 'all'."
            )

        return results
