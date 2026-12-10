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

POLICY_GROUP_FABRIC_TYPES = ('VXLAN_EVPN', 'eBGP_VXLAN', 'External', 'ISN')


class PreparePlugin:
    """
    Build ND policy groups for policies marked with ``managed_as: group``
    under ``vxlan.policy.policies``.

    Each policy chooses its own deployment method:
      - ``managed_as: group`` -> one ND policy group (``nac_<policy>``)
        attached to every switch that receives the policy through any NAC
        assignment group, stored in ``vxlan.policy.policy_groups_nd``:

            vxlan.policy.policy_groups_nd = [
                {'name': 'login-banner', 'description': 'nac_login-banner',
                 'priority': 500, 'switch_serials': ['SER1', 'SER2']}, ...]

      - ``managed_as: individual`` (default) -> stays on the per-switch path
        (``ndfc_policy.j2``, ``dcnm_policy``, ``_unmanaged_policy``).

    An assignment group under ``vxlan.policy.groups`` may contain a mix of
    both kinds. Grouped policies are removed from ``vxlan.policy.groups``
    (and any group or switch left without per-switch policies is dropped from
    ``vxlan.policy.groups`` / ``vxlan.policy.switches``) in ``model_extended``
    so the per-switch pipeline and ``_unmanaged_policy`` only see per-switch
    policies.

    Runs before ``prep_108_vrf_lites`` and ``prep_109_route_control``, so
    NaC-generated VRF-Lite and route-control policies always stay per-switch.

    If a grouped policy reaches the same switch through multiple groups, that
    switch is included once. Conflicting priorities for the same grouped
    policy fail the prepare step (runs in the validate role).
    """

    def __init__(self, **kwargs):
        self.kwargs = kwargs
        self.keys = []

    def prepare(self):
        results = self.kwargs['results']
        data_model = results['model_extended']
        vxlan = data_model.get('vxlan') or {}
        policy = vxlan.get('policy') or {}
        policies = policy.get('policies') or []
        if not policies:
            return results

        default_managed_as = self._default_managed_as()
        grouped_policy_names = {
            item['name']
            for item in policies
            if item.get('name') and item.get('managed_as', default_managed_as) == 'group'
        }
        if not grouped_policy_names:
            return results

        fabric_type = (vxlan.get('fabric') or {}).get('type') or (vxlan.get('global') or {}).get('fabric_type')
        if fabric_type not in POLICY_GROUP_FABRIC_TYPES:
            return self._fail(
                f"vxlan.policy.policies with managed_as: group is not supported for fabric type {fabric_type}; "
                f"supported: {', '.join(POLICY_GROUP_FABRIC_TYPES)}."
            )

        serial_by_switch = self._serials_by_switch(vxlan)
        groups_by_name = {group['name']: group for group in policy.get('groups') or [] if group.get('name')}
        default_priority = self._default_priority()

        nd_groups = {}
        errors = []
        missing_serials = set()

        for switch in policy.get('switches') or []:
            sw_name = switch['name']
            for group_name in switch.get('groups') or []:
                group = groups_by_name.get(group_name)
                if group is None:
                    continue  # reported by rule 501
                for group_policy in group.get('policies') or []:
                    policy_name = group_policy['name']
                    if policy_name not in grouped_policy_names:
                        continue
                    serial = serial_by_switch.get(sw_name)
                    if not serial:
                        if sw_name not in missing_serials:
                            missing_serials.add(sw_name)
                            errors.append(
                                f"Switch {sw_name} in vxlan.policy.switches has no serial_number in this fabric's topology."
                            )
                        continue
                    priority = int(group_policy.get('priority', group.get('priority', default_priority)))
                    entry = nd_groups.setdefault(policy_name, {
                        'name': policy_name,
                        'description': 'nac_' + '_'.join(policy_name.split()),
                        'priorities': {},
                        'switch_serials': set(),
                    })
                    entry['priorities'].setdefault(priority, set()).add(group_name)
                    entry['switch_serials'].add(serial)

        for name in sorted(nd_groups):
            prio_map = nd_groups[name]['priorities']
            if len(prio_map) > 1:
                details = '; '.join(
                    f"{prio} ({', '.join(sorted(groups))})"
                    for prio, groups in sorted(prio_map.items())
                )
                errors.append(
                    f"Policy '{name}' has managed_as: group and conflicting priorities: {details}. "
                    "An ND policy group supports only one priority; align the priorities or set managed_as: individual."
                )

        if errors:
            return self._fail(' '.join(errors))

        policy_groups_nd = []
        for name in sorted(nd_groups):
            entry = nd_groups[name]
            priority = next(iter(entry.pop('priorities')))
            entry['priority'] = priority
            entry['switch_serials'] = sorted(entry['switch_serials'])
            policy_groups_nd.append(entry)

        if policy_groups_nd:
            policy['policy_groups_nd'] = policy_groups_nd

        # Strip grouped policies from the per-switch structures so ndfc_policy.j2,
        # dcnm_policy and _unmanaged_policy only manage per-switch policies.
        filtered_groups = []
        remaining_group_names = set()
        for group in policy.get('groups') or []:
            remaining_policies = [
                gp for gp in (group.get('policies') or [])
                if gp.get('name') not in grouped_policy_names
            ]
            if remaining_policies:
                updated_group = dict(group)
                updated_group['policies'] = remaining_policies
                filtered_groups.append(updated_group)
                remaining_group_names.add(group['name'])

        filtered_switches = []
        for switch in policy.get('switches') or []:
            remaining_groups = [
                g_name for g_name in (switch.get('groups') or [])
                if g_name in remaining_group_names
            ]
            if remaining_groups:
                updated_switch = dict(switch)
                updated_switch['groups'] = remaining_groups
                filtered_switches.append(updated_switch)

        policy['groups'] = filtered_groups
        policy['switches'] = filtered_switches
        results['model_extended'] = data_model
        return results

    def _default_managed_as(self):
        defaults = self.kwargs.get('default_values') or {}
        return ((defaults.get('vxlan') or {}).get('policy') or {}).get('managed_as', 'individual')

    def _default_priority(self):
        defaults = self.kwargs.get('default_values') or {}
        return ((defaults.get('vxlan') or {}).get('policy') or {}).get('priority', 500)

    @staticmethod
    def _serials_by_switch(vxlan):
        """Map every name a policy switch may use (hostname, mgmt IPv4/IPv6) to its serial."""
        serial_by_switch = {}
        for switch in (vxlan.get('topology') or {}).get('switches') or []:
            serial = switch.get('serial_number')
            management = switch.get('management') or {}
            for key in (switch.get('name'), management.get('management_ipv4_address'), management.get('management_ipv6_address')):
                if key:
                    serial_by_switch[key] = serial
        return serial_by_switch

    def _fail(self, msg):
        self.kwargs['results']['failed'] = True
        self.kwargs['results']['msg'] = msg
        return self.kwargs['results']
