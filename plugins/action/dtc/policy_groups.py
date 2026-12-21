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

from __future__ import absolute_import, division, print_function

__metaclass__ = type

import json
import re
from urllib.parse import quote

from ansible.plugins.action import ActionBase
from ansible.utils.display import Display

display = Display()

NAC_PREFIX = "nac_"
MIN_ND_VERSION = (4, 2)
PAGE_SIZE = 500
# ND messages when a group update is blocked by undeployed earlier changes of the group.
PENDING_CHANGE_ERRORS = (
    "Mark deleted configuration detected",
    "Membership change detected for this policy group",
)


class ActionModule(ActionBase):
    """
    Manage ND policy groups (policies with ``managed_as: group``) via the ND Manage API.

    One ND policy group per grouped NAC policy, identified by description ``nac_<policy>``.
    This plugin only stages changes in ND; switches are deployed by the ``dtc.deploy`` role.

    Args:
        fabric (str): fabric name.
        config (list): desired groups rendered by ``ndfc_policy_group.j2``.
        nd_version (str): ND version, e.g. "4.3.1"; groups need ND >= 4.2.
        state (str):
            - ``merged`` (create role, after per-switch push): create/update groups, never
              delete or deploy. Settings and switch membership are updated with separate PUTs;
              when both change, the group is deleted and recreated with the full desired state
              (ND rejects both in one PUT and a membership PUT after an undeployed settings PUT).
            - ``deleted`` (remove role): delete ``nac_*`` groups not in ``config``.

    Switching a policy between ``managed_as: group`` and ``individual`` needs no extra state: the
    remove role (``policy_delete_mode: true``) deletes the copy of the previous method, the
    per-switch copy via ``_unmanaged_policy`` and the group via ``state: deleted``.

    ND rules (lab, ND 4.3.1):
      - PUT cannot change ``switchIds`` together with ``templateInputs``/``priority``.
      - Any PUT is rejected while earlier changes of the group are pending deployment.
      - ``switchIds`` cannot be empty; a group without switches is deleted instead.
    """

    def run(self, tmp=None, task_vars=None):
        results = super(ActionModule, self).run(tmp, task_vars)
        results.update(changed=False, created=[], updated=[], deleted=[])
        self._tmp = tmp
        self._task_vars = task_vars

        fabric = self._task.args["fabric"]
        desired = self._task.args.get("config") or []
        state = self._task.args.get("state", "merged")
        nd_version = str(self._task.args.get("nd_version") or "")

        if not self._version_supported(nd_version):
            if state == "deleted" and not desired:
                # Nothing can exist on a controller without policy groups.
                results["msg"] = f"ND '{nd_version or 'unknown'}' has no policy groups; nothing to manage."
                return results
            results["failed"] = True
            results["msg"] = (
                f"vxlan.policy.policies with managed_as: group requires Nexus Dashboard 4.2 or later; "
                f"detected '{nd_version or 'unknown'}'."
            )
            return results

        self._base = f"/api/v1/manage/fabrics/{quote(fabric, safe='')}"
        try:
            existing = self._query_nac_groups()
            if state == "deleted":
                self._delete_stale(desired, existing, results)
            else:
                self._merge(desired, existing, results)
        except PolicyGroupError as error:
            results["failed"] = True
            results["msg"] = str(error)

        return results

    # ------------------------------------------------------------------ #
    # Desired-state logic
    # ------------------------------------------------------------------ #

    def _merge(self, desired, existing, results):
        """Stage create/update operations in ND without deploying any switches."""
        to_create = []
        to_recreate = []
        updates = []

        for want in desired:
            have = existing.get(want["description"])
            if have is None:
                to_create.append(want)
                continue
            intent_changed = not self._intent_matches(want, have)
            membership_changed = sorted(want["switchIds"]) != sorted(have.get("switchIds") or [])
            if intent_changed and membership_changed:
                to_recreate.append((have, want))
            elif intent_changed:
                updates.append((have, dict(self._intent(want), switchIds=sorted(have.get("switchIds") or [])), want))
            elif membership_changed:
                current = self._get_group(have["policyId"])
                updates.append((have, dict(self._intent(current), switchIds=sorted(want["switchIds"])), want))

        if to_create:
            self._create(to_create)
            results["created"].extend(item["description"] for item in to_create)

        for have, body, want in updates:
            self._put_or_recreate(have, body, want)
            results["updated"].append(want["description"])

        for have, want in to_recreate:
            self._recreate(have, want)
            results["updated"].append(want["description"])

        results["changed"] = bool(results["created"] or results["updated"])

    def _put_or_recreate(self, have, body, want):
        """PUT a group update; recreate the group if ND blocks it because of undeployed changes
        (e.g. pre-provisioned switches that cannot be deployed)."""
        try:
            self._put(have["policyId"], body)
            return
        except PolicyGroupError as error:
            if not any(marker in str(error) for marker in PENDING_CHANGE_ERRORS):
                raise
        display.warning(
            f"ND policy group {have['description']} has undeployed changes that block an update; "
            "recreating it with the desired configuration."
        )
        self._recreate(have, want)

    def _recreate(self, have, want):
        """Delete the group and create it again with the full desired state (settings + switches)."""
        self._request("DELETE", f"{self._base}/policyGroups/{quote(have['policyId'], safe='')}")
        self._create([want])

    def _delete_stale(self, desired, existing, results):
        wanted = {item["description"] for item in desired}
        for description, have in sorted(existing.items()):
            if description in wanted:
                continue
            self._request("DELETE", f"{self._base}/policyGroups/{quote(have['policyId'], safe='')}")
            results["deleted"].append(description)
        results["changed"] = bool(results["deleted"])

    # ------------------------------------------------------------------ #
    # Comparison helpers
    # ------------------------------------------------------------------ #

    @staticmethod
    def _intent(group):
        return {
            "description": group["description"],
            "templateName": group["templateName"],
            "entityType": group.get("entityType", "switch"),
            "entityName": group.get("entityName", "SWITCH"),
            "priority": int(group["priority"]),
            "templateInputs": group.get("templateInputs") or {},
        }

    @staticmethod
    def _intent_matches(want, have):
        if want["templateName"] != have.get("templateName"):
            return False
        if int(want["priority"]) != int(have.get("priority", -1)):
            return False
        have_inputs = have.get("templateInputs") or {}
        # ND adds its own keys (POLICY_ID, FABRIC_ID, ...); compare only what NAC sets.
        for key, value in (want.get("templateInputs") or {}).items():
            # Exact compare: a trailing newline is significant (e.g. BANNER).
            if str(have_inputs.get(key, "")) != str(value):
                return False
        return True

    @staticmethod
    def _version_supported(nd_version):
        numbers = [int(part) for part in re.findall(r"\d+", nd_version)[:2]]
        return len(numbers) == 2 and tuple(numbers) >= MIN_ND_VERSION

    # ------------------------------------------------------------------ #
    # ND Manage API calls
    # ------------------------------------------------------------------ #

    def _query_nac_groups(self):
        """Return active user-created nac_* groups keyed by description."""
        groups = {}
        offset = 0
        while True:
            data = self._request("GET", f"{self._base}/policyGroups?max={PAGE_SIZE}&offset={offset}") or {}
            page = data.get("policyGroups") or []
            for group in page:
                description = group.get("description") or ""
                if not description.startswith(NAC_PREFIX) or group.get("source") or group.get("markDeleted"):
                    continue
                if description in groups:
                    display.warning(f"Duplicate ND policy group description {description}; managing {groups[description]['policyId']} only.")
                    continue
                groups[description] = group
            offset += len(page)
            remaining = ((data.get("meta") or {}).get("counts") or {}).get("remaining", 0)
            if not page or not remaining:
                return groups

    def _get_group(self, policy_id):
        return self._request("GET", f"{self._base}/policyGroups/{quote(policy_id, safe='')}") or {}

    def _create(self, items):
        data = self._request("POST", f"{self._base}/policyGroups", {"policyGroups": items}) or {}
        failures = [
            f"{item.get('policyId') or index}: {item.get('message')}"
            for index, item in enumerate(data.get("policyGroups") or [])
            if (item.get("status") or "success").lower() != "success"
        ]
        if failures:
            raise PolicyGroupError("ND policy group create failed: " + "; ".join(failures))

    def _put(self, policy_id, body):
        self._request("PUT", f"{self._base}/policyGroups/{quote(policy_id, safe='')}", body)

    def _request(self, method, path, body=None):
        """Single transport point: ND REST over the task's httpapi connection."""
        module_args = {"method": method, "path": path}
        if body is not None:
            module_args["json_data"] = json.dumps(body)
        response = self._execute_module(
            module_name="cisco.dcnm.dcnm_rest",
            module_args=module_args,
            task_vars=self._task_vars,
            tmp=self._tmp,
        )
        if response.get("failed"):
            raise PolicyGroupError(f"{method} {path} failed: {response.get('msg')}")
        return (response.get("response") or {}).get("DATA")


class PolicyGroupError(Exception):
    pass
