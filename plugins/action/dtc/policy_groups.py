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
PER_SWITCH_POLICY_PATH = "/appcenter/cisco/ndfc/api/v1/lan-fabric/rest/control/policies/switches"
# ND messages when a group update is blocked by undeployed earlier changes of the group.
PENDING_CHANGE_ERRORS = (
    "Mark deleted configuration detected",
    "Membership change detected for this policy group",
)


class ActionModule(ActionBase):
    """
    Manage ND policy groups (policy_group_mode: true) via the ND Manage API.

    One ND policy group per NAC policy, identified by description nac_<policy>.

    Args:
        fabric (str): fabric name.
        config (list): desired groups rendered by ndfc_policy_group.j2.
        nd_version (str): ND version, e.g. "4.3.1"; groups need ND >= 4.2.
        state (str): "merged" (create/update, never delete; before creating a group without
            delete_allowed, fails if per-switch nac_* copies of the policy still exist),
            "deleted" (delete nac_* groups that are not in config), or
            "migrate" (create role, before the per-switch push): only acts
            when config is empty (policy_group_mode: false) and nac_* groups
            are still on ND; deletes them if delete_allowed, else fails.
        delete_allowed (bool): policy_delete_mode from group_vars.

    ND rules (lab, ND 4.3.1):
      - PUT cannot change switchIds together with templateInputs/priority, so
        intent and membership are updated in separate PUTs.
      - A membership PUT is rejected while earlier group changes are pending,
        so switches are deployed between an intent and a membership update.
      - switchIds cannot be empty; a group without switches is deleted instead.
    """

    def run(self, tmp=None, task_vars=None):
        results = super(ActionModule, self).run(tmp, task_vars)
        results.update(changed=False, created=[], updated=[], deleted=[], deployed_switches=[])
        self._tmp = tmp
        self._task_vars = task_vars

        fabric = self._task.args["fabric"]
        desired = self._task.args.get("config") or []
        state = self._task.args.get("state", "merged")
        nd_version = str(self._task.args.get("nd_version") or "")
        delete_allowed = bool(self._task.args.get("delete_allowed", False))

        if not self._version_supported(nd_version):
            if state in ("deleted", "migrate") and not desired:
                # Nothing can exist on a controller without policy groups.
                results["msg"] = f"ND '{nd_version or 'unknown'}' has no policy groups; nothing to remove."
                return results
            results["failed"] = True
            results["msg"] = (
                f"policy_group_mode: true requires Nexus Dashboard 4.2 or later; detected '{nd_version or 'unknown'}'."
            )
            return results

        self._base = f"/api/v1/manage/fabrics/{quote(fabric, safe='')}"
        try:
            existing = self._query_nac_groups()
            if state == "migrate":
                self._migrate_to_per_switch(desired, existing, delete_allowed, results)
            elif state == "deleted":
                self._delete_stale(desired, existing, results)
            else:
                self._merge(desired, existing, results, delete_allowed)
        except PolicyGroupError as error:
            results["failed"] = True
            results["msg"] = str(error)

        return results

    # ------------------------------------------------------------------ #
    # Desired-state logic
    # ------------------------------------------------------------------ #

    def _merge(self, desired, existing, results, delete_allowed=False):
        to_create = []
        membership_updates = []
        deploy_first = set()

        for want in desired:
            have = existing.get(want["description"])
            if have is None:
                to_create.append(want)
                continue

            want_switches = sorted(want["switchIds"])
            have_switches = sorted(have.get("switchIds") or [])

            if not self._intent_matches(want, have):
                # Intent PUT keeps the current switch list (ND rejects both in one PUT).
                if not self._put_or_recreate(have, dict(self._intent(want), switchIds=have_switches), want):
                    results["updated"].append(want["description"])
                    continue  # recreated with the full desired state
                results["updated"].append(want["description"])
                if want_switches != have_switches:
                    deploy_first.update(have_switches)

            if want_switches != have_switches:
                membership_updates.append((have, want))

        if to_create and not delete_allowed:
            self._check_no_per_switch_copies(to_create)

        if to_create:
            self._create(to_create)
            results["created"].extend(item["description"] for item in to_create)

        if membership_updates and deploy_first:
            try:
                self._deploy(sorted(deploy_first))
                results["deployed_switches"].extend(sorted(deploy_first))
            except PolicyGroupError as error:
                # Not fatal: the membership update falls back to recreating the group if ND
                # still blocks it (e.g. pre-provisioned switches cannot be deployed).
                display.warning(f"Deploy before policy group membership change failed: {error}")

        for have, want in membership_updates:
            # Membership PUT re-sends the current intent unchanged.
            current = self._get_group(have["policyId"])
            self._put_or_recreate(have, dict(self._intent(current), switchIds=sorted(want["switchIds"])), want)
            if have["description"] not in results["updated"]:
                results["updated"].append(have["description"])

        results["changed"] = bool(results["created"] or results["updated"])

    def _put_or_recreate(self, have, body, want):
        """PUT a group update; recreate the group if ND blocks it because of undeployed changes.

        ND rejects any further change of a policy group while an earlier change of that
        group is not deployed. When the switches cannot be deployed (pre-provisioned
        switches, deploy fails with "Device connectivity failure") the pending state never
        clears, so the group is deleted and created again with the full desired state.

        Returns True if the PUT was applied, False if the group was recreated.
        """
        try:
            self._put(have["policyId"], body)
            return True
        except PolicyGroupError as error:
            if not any(marker in str(error) for marker in PENDING_CHANGE_ERRORS):
                raise
        display.warning(
            f"ND policy group {have['description']} has undeployed changes that block an update; "
            "recreating it with the desired configuration."
        )
        self._request("DELETE", f"{self._base}/policyGroups/{quote(have['policyId'], safe='')}")
        self._create([want])
        return False

    def _check_no_per_switch_copies(self, to_create):
        """false -> true: refuse to create a group while per-switch copies of the policy exist.

        The remove role deletes the per-switch copies only with policy_delete_mode: true.
        Without it they would stay next to the group and push the same config twice.
        Only runs when groups are about to be created (one GET per affected switch).
        """
        wanted = {item["description"] for item in to_create}
        serials = sorted({serial for item in to_create for serial in item["switchIds"]})
        leftovers = set()
        for serial in serials:
            data = self._request("GET", f"{PER_SWITCH_POLICY_PATH}/{quote(serial, safe='')}") or []
            for policy in data if isinstance(data, list) else []:
                if (
                    policy.get("description") in wanted
                    and not str(policy.get("policyId", "")).startswith("POLICY-GROUP-")
                    and not policy.get("deleted", False)
                    and not policy.get("source")
                ):
                    leftovers.add(f"{policy['description']} on {serial}")
        if leftovers:
            raise PolicyGroupError(
                "policy_group_mode is true but per-switch policies created by NAC still exist: "
                f"{', '.join(sorted(leftovers))}. Set policy_delete_mode: true to let NAC remove them "
                "(migration from policy_group_mode: false), or delete them in Nexus Dashboard, then re-run."
            )

    def _migrate_to_per_switch(self, desired, existing, delete_allowed, results):
        """true -> false: remove leftover nac_* groups before the per-switch push.

        dcnm_policy matches policies by description and also sees group
        attachments (POLICY-GROUP-<id>~<serial>) with the same nac_<policy>
        description, so the per-switch push must not run while they exist.
        """
        if desired or not existing:
            return
        if not delete_allowed:
            raise PolicyGroupError(
                "policy_group_mode is false but ND policy groups created by NAC still exist: "
                f"{', '.join(sorted(existing))}. Set policy_delete_mode: true to let NAC remove them "
                "(migration from policy_group_mode: true), or delete them in Nexus Dashboard, then re-run."
            )
        self._delete_stale(desired, existing, results)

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

    def _deploy(self, switch_ids):
        data = self._request("POST", f"{self._base}/switchActions/deploy", {"switchIds": switch_ids}) or {}
        failures = [
            f"{item.get('switchName') or item.get('switchId')}: {item.get('message')}"
            for item in data.get("switchIds") or []
            if (item.get("status") or "").lower() not in ("success", "notexecuted")
        ]
        if failures:
            raise PolicyGroupError("ND switch deploy failed: " + "; ".join(failures))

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
