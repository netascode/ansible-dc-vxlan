# Copyright (c) 2025 Cisco Systems, Inc. and its affiliates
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

import os

from ansible.plugins.action import ActionBase
from ansible.errors import AnsibleActionFail

from ansible_collections.cisco.nac_dc_vxlan.plugins.plugin_utils.ndfc_executor import (
    NdfcModuleExecutor,
)
from ansible_collections.cisco.nac_dc_vxlan.plugins.plugin_utils.nd_smu import (
    parse_smu_versions,
)
from ansible_collections.cisco.nac_dc_vxlan.plugins.filter.version_compare import (
    version_compare,
)


class ActionModule(ActionBase):
    TRANSFERS_FILES = False
    _supports_check_mode = True

    SMU_ND_VERSION = "4.3.1"
    # The legacy route is still served by NDFC 12.2.x
    NDFC_VERSION_PATHS = (
        "/appcenter/cisco/ndfc/api/about/version",
        "/fm/fmrest/about/version",
    )

    def run(self, tmp=None, task_vars=None):
        results = super(ActionModule, self).run(tmp, task_vars)
        task_vars = task_vars or {}
        results["changed"] = False

        nd_version = self._task.args.get("nd_version") or task_vars.get("nd_version")
        if not nd_version:
            raise AnsibleActionFail("connectivity_check requires nd_version")

        executor = NdfcModuleExecutor(self, task_vars, tmp)
        ndfc_version = self._get_ndfc_version(executor)
        nd_smu_versions = self._get_smu_versions(executor, nd_version)
        selected_smu = os.environ.get("nd_smu_version", "")
        nd_patch_enabled = self._is_patch_enabled(selected_smu, nd_smu_versions)

        results.update({
            "ndfc_version": ndfc_version,
            "nd_smu_versions": nd_smu_versions,
            "nd_patch_enabled": nd_patch_enabled,
        })
        return results

    def _get_ndfc_version(self, executor):
        attempts = []
        for path in self.NDFC_VERSION_PATHS:
            result = executor.execute_rest("GET", path)
            try:
                version = result["response"]["DATA"]["version"]
            except (KeyError, TypeError):
                version = None
            if version:
                return version
            attempts.append("{0}: {1}".format(path, result.get("msg") or result.get("response") if isinstance(result, dict) else result))
        raise AnsibleActionFail(
            "Could not determine NDFC version. " + " | ".join(attempts)
        )

    @staticmethod
    def _is_patch_enabled(selected_smu, active_smu_versions):
        return selected_smu.startswith(ActionModule.SMU_ND_VERSION + ".") and selected_smu in active_smu_versions

    def _get_smu_versions(self, executor, nd_version):
        if not version_compare(nd_version, self.SMU_ND_VERSION, "=="):
            return []
        response = executor.execute_rest(
            "GET", "/api/v1/infra/systemSoftware/firmwares"
        )
        try:
            return parse_smu_versions(response)
        except ValueError as error:
            raise AnsibleActionFail(str(error))
