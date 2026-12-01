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

from ansible.utils.display import Display

display = Display()

POLICY_GROUP_FABRIC_TYPES = ('VXLAN_EVPN', 'eBGP_VXLAN', 'External', 'ISN')


def to_policy_group_mode(value):
    """Return True/False for a policy_group_mode value, or None if invalid.

    Accepts YAML booleans and the strings 'true'/'false' (e.g. from --extra-vars).
    """
    if isinstance(value, bool):
        return value
    if value is None:
        return False
    text = str(value).strip().lower()
    if text in ('true', 'yes', '1'):
        return True
    if text in ('false', 'no', '0', ''):
        return False
    return None


class PreparePlugin:
    """
    Build ND policy groups from vxlan.policy when policy_group_mode is true.

    The selector lives in group_vars (policy_group_mode: true | false), not in
    the data model. With policy_group_mode: true each NAC policy becomes one ND policy group
    attached to every switch that receives it through any NAC group:

        vxlan.policy.policy_groups_nd = [
            {'name': 'F1-banner', 'description': 'nac_F1-banner',
             'priority': 100, 'switch_serials': ['SER1', 'SER2']}, ...]

    It runs before prep_108 (VRF-Lite) and prep_109 (route-control), so only
    user-authored policies become groups. After building the groups it clears
    vxlan.policy.switches, so the per-switch pipeline (ndfc_policy.j2,
    dcnm_policy, _unmanaged_policy) only sees the policies that prep_108/109
    add afterwards. Consequences, both by design:
      - VRF-Lite / route-control policies stay per-switch in both modes.
      - On a false -> true switch, the per-switch copies of user policies are
        no longer in the model, so the remove role (_unmanaged_policy, only
        with policy_delete_mode: true) deletes them.

    The result lands in model_extended, so the existing change detection
    covers it, including a mode switch (both rendered files change).
    With false (default) nothing is changed.
    """

    def __init__(self, **kwargs):
        self.kwargs = kwargs
        self.keys = []

    def prepare(self):
        results = self.kwargs['results']
        mode = to_policy_group_mode(self._raw_policy_group_mode())

        if mode is None:
            return self._fail(f"policy_group_mode '{self._raw_policy_group_mode()}' is invalid; allowed values: true, false.")
        if not mode:
            return results

        data_model = results['model_extended']
        vxlan = data_model.get('vxlan') or {}
        policy = vxlan.get('policy') or {}
        if not policy.get('switches'):
            return results

        fabric_type = (vxlan.get('fabric') or {}).get('type')
        if fabric_type not in POLICY_GROUP_FABRIC_TYPES:
            return self._fail(
                f"policy_group_mode: true is not supported for fabric type {fabric_type}; "
                f"supported: {', '.join(POLICY_GROUP_FABRIC_TYPES)}."
            )

        serial_by_switch = self._serials_by_switch(vxlan)
        groups_by_name = {group['name']: group for group in policy.get('groups') or []}
        default_priority = self._default_priority()

        nd_groups = {}
        errors = []
        for switch in policy['switches']:
            serial = serial_by_switch.get(switch['name'])
            if not serial:
                errors.append(f"Switch {switch['name']} in vxlan.policy.switches has no serial_number in this fabric's topology.")
                continue
            for group_name in switch.get('groups') or []:
                group = groups_by_name.get(group_name)
                if group is None:
                    continue  # reported by rule 501
                for group_policy in group.get('policies') or []:
                    priority = group_policy.get('priority', group.get('priority', default_priority))
                    entry = nd_groups.setdefault(group_policy['name'], {
                        'name': group_policy['name'],
                        'description': 'nac_' + '_'.join(group_policy['name'].split()),
                        'priority': group.get('priority', priority),
                        'priorities': set(),
                        'switch_serials': set(),
                    })
                    entry['priorities'].add(priority)
                    entry['switch_serials'].add(serial)

        if errors:
            return self._fail(' '.join(errors))

        policy_groups_nd = []
        for name in sorted(nd_groups):
            entry = nd_groups[name]
            priorities = entry.pop('priorities')
            if len(priorities) > 1:
                display.warning(
                    f"Policy {name} is used with different priorities {sorted(priorities)} with policy_group_mode: true; "
                    f"an ND policy group has one priority, using the NAC group priority {entry['priority']}."
                )
            else:
                entry['priority'] = priorities.pop()
            entry['switch_serials'] = sorted(entry['switch_serials'])
            policy_groups_nd.append(entry)

        policy['policy_groups_nd'] = policy_groups_nd
        # Group-managed policies leave the per-switch path (see class docstring).
        policy['switches'] = []
        results['model_extended'] = data_model
        return results

    def _raw_policy_group_mode(self):
        hostvars = self.kwargs.get('hostvars') or {}
        host_vars = hostvars.get(self.kwargs.get('host_name'), {}) or {}
        return host_vars.get('policy_group_mode', False)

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
