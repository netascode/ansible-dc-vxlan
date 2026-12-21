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

# This is an example file for help functions that can be called by
# our various action plugins for common routines.
#
# For example in prepare_serice_model.py we can do the following:
#  from ..helper_functions import do_something

from ansible.errors import AnsibleError

# Public boolean control flags (defaults in roles/common_global/defaults/main.yml).
# Every delete_mode_guard in resources/*.yml must be listed in DELETE_MODE_FLAGS.
DELETE_MODE_FLAGS = (
    'edge_connections_delete_mode',
    'interface_delete_mode',
    'inventory_delete_mode',
    'link_fabric_delete_mode',
    'link_vpc_delete_mode',
    'multisite_child_fabric_delete_mode',
    'multisite_network_delete_mode',
    'multisite_vrf_delete_mode',
    'network_delete_mode',
    'policy_delete_mode',
    'tor_pairing_delete_mode',
    'vpc_delete_mode',
    'vrf_delete_mode',
)
CONTROL_FLAGS = ('force_run_all', 'stage_remove') + DELETE_MODE_FLAGS

MISSING = object()
# Same accepted values as Ansible's Jinja '| bool' filter so plugins and role conditions agree.
# Surrounding whitespace is deliberately not stripped because '| bool' does not strip it either.
_TRUE_STRINGS = frozenset(('true', 'yes', 'on', '1'))
_FALSE_STRINGS = frozenset(('false', 'no', 'off', '0'))


def to_bool(value, name, default=MISSING):
    """
    Strictly convert a NaC control flag to a bool.

    Extra vars given as '-e key=value' arrive as strings, so plain truthiness would treat
    'false' as True. Accepts real bools, the integers 0/1 and (case-insensitive)
    true/false, yes/no, on/off, 1/0. 'default' is only used when the value is MISSING
    (key absent); explicit None, empty and any other value raise AnsibleError naming the flag.
    """
    if value is MISSING:
        if default is MISSING:
            raise AnsibleError(f"Missing required boolean flag '{name}'")
        return default
    if isinstance(value, bool):
        return value
    if isinstance(value, int) and value in (0, 1):
        return bool(value)
    if isinstance(value, str):
        lowered = value.lower()
        if lowered in _TRUE_STRINGS:
            return True
        if lowered in _FALSE_STRINGS:
            return False
    raise AnsibleError(
        f"Invalid value {repr(value)[:64]} for '{name}': expected a boolean "
        "(true/false, yes/no, on/off or 1/0)"
    )


def task_var_to_bool(templar, task_vars, name, default=MISSING):
    """
    Render (if templated) and strictly convert a flag read from task_vars.

    Action plugins see raw task_vars, so a var defined as "{{ other }}" arrives unrendered.
    """
    value = task_vars.get(name, MISSING)
    if templar is not None and isinstance(value, str) and templar.is_template(value):
        value = templar.template(value)
    return to_bool(value, name, default)


import os


def resolve_files_root(task_vars, scope, templar=None):
    """
    Return the directory used to read/write generated files for ``scope``.

    scope:
        'validate' -> service model JSON + run_map files (roles/validate/files)
        'common'   -> rendered resource data, change-detection flags and
                      comparison files (roles/dtc/common/files)

    The directory facts resolved once per host by the common_global role
    (``nac_dc_vxlan_common_files_dir`` / ``nac_dc_vxlan_validate_files_dir``) are
    used when present, so Python and the YAML tasks always agree. Otherwise,
    when ``nac_generated_files_path`` is set (surrounding whitespace ignored),
    generated artifacts go under ``{nac_generated_files_path}/{scope}``; else the
    in-collection default is used, preserving historical behavior. The returned
    directory is created if it does not already exist.
    """
    task_vars = task_vars or {}
    if scope not in ('validate', 'common'):
        raise ValueError("scope must be 'validate' or 'common', got: {0}".format(scope))

    fact = task_vars.get('nac_dc_vxlan_validate_files_dir' if scope == 'validate' else 'nac_dc_vxlan_common_files_dir')
    if templar is not None and isinstance(fact, str) and '{{' in fact:
        fact = templar.template(fact, fail_on_undefined=False)
    fact = ('' if fact is None else str(fact)).strip()
    if fact in ('None', 'AnsibleUndefined'):
        fact = ''
    if fact:
        root = fact
    else:
        raw = task_vars.get('nac_generated_files_path')
        # group_vars/host_vars values reach action plugins as raw, untemplated
        # strings (e.g. "{{ lookup('ansible.builtin.env', 'X') }}"); render with
        # the plugin templar so the literal Jinja text is never used as a path.
        if templar is not None and isinstance(raw, str) and '{{' in raw:
            raw = templar.template(raw, fail_on_undefined=False)
        base = ('' if raw is None else str(raw)).strip()
        if base in ('None', 'AnsibleUndefined'):
            base = ''
        if base:
            root = os.path.join(base, scope)
        else:
            role_path = task_vars.get('role_path') or task_vars.get('common_role_path') or ''
            if '/roles/' in role_path:
                collection_root = role_path.rsplit('/roles/', 1)[0]
            else:
                collection_root = os.path.dirname(os.path.dirname(role_path))
            rel = 'roles/validate/files' if scope == 'validate' else 'roles/dtc/common/files'
            root = os.path.join(collection_root, rel)

    os.makedirs(root, exist_ok=True)
    return root


class NdfcBulkPolicyApiUnavailable(Exception):
    """
    Raised when the NDFC bulk policy lookup API is not available.
    """


class NdfcDuplicatePolicyError(Exception):
    """
    Raised when NDFC has duplicate policies for a switch/template pair.
    """


FABRIC_LINK_TEMPLATE_PRE_PROVISION = 'int_pre_provision_intra_fabric_link'
FABRIC_LINK_TEMPLATE_NUM = 'int_intra_fabric_num_link'
FABRIC_LINK_TEMPLATE_UNNUM = 'int_intra_fabric_unnum_link'
FABRIC_LINK_TEMPLATE_IPV6_LINK_LOCAL = 'int_intra_fabric_ipv6_link_local'


def _ndfc_policy_id_list(policies):
    """
    Return a comma-separated policyId/id list for error messages.
    """
    policy_ids = []
    for policy in policies:
        policy_ids.append(str(policy.get("policyId") or policy.get("id") or "unknown"))
    return ", ".join(policy_ids)


def data_model_key_check(tested_object, keys):
    """
    Check if key(s) are found and exist in the data model.

    :Parameters:
        :tested_object (dict): Data model to check for keys.
        :keys (list): List of keys to check in the data model.

    :Returns:
        :dm_key_dict (dict): Dictionary of lists for keys found, not found, and corresponding data or empty data.

    :Raises:
        N/A
    """
    dm_key_dict = {'keys_found': [], 'keys_not_found': [], 'keys_data': [], 'keys_no_data': []}
    for key in keys:
        if tested_object and key in tested_object:
            dm_key_dict['keys_found'].append(key)
            tested_object = tested_object[key]
            if tested_object:
                dm_key_dict['keys_data'].append(key)
            else:
                dm_key_dict['keys_no_data'].append(key)
        else:
            dm_key_dict['keys_not_found'].append(key)

    return dm_key_dict


def hostname_to_ip_mapping(data_model):
    """
    Update in-memory data model with IP address mapping to hostname.

    :Parameters:
        :data_model (dict): The in-memory data model.

    :Returns:
        :data_model: The updated in-memory data model with IP address mapping to hostname.

    :Raises:
        N/A
    """
    topology_switches = data_model['vxlan']['topology']['switches']
    for switch in data_model['vxlan']['policy']['switches']:
        if any(sw['name'] == switch['name'] for sw in topology_switches):
            found_switch = next((item for item in topology_switches if item["name"] == switch['name']))
            if found_switch.get('management').get('management_ipv4_address'):
                switch['mgmt_ip_address'] = found_switch['management']['management_ipv4_address']
            elif found_switch.get('management').get('management_ipv6_address'):
                switch['mgmt_ip_address'] = found_switch['management']['management_ipv6_address']

    return data_model


def resolve_switch_by_identifier(identifier, topology_switches):
    """Return the topology switch dict whose name matches identifier, or None."""
    if not identifier or not topology_switches:
        return None
    for sw in topology_switches:
        if sw.get('name') == identifier:
            return sw
    return None


def resolve_child_fabric_switch(identifier, child_fabric_switches):
    """Return the child fabric switch dict whose hostname matches identifier, or None.

    FQDN-tolerant: also matches when either side is the bare form of the
    other (e.g. data model uses 'leaf1' but NDFC returns 'leaf1.example.com').
    Preprovisioned switches (hostname == None) are skipped.
    """
    if not identifier or not child_fabric_switches:
        return None
    import re
    for sw in child_fabric_switches:
        sw_hostname = sw.get('hostname')
        if sw_hostname is None:
            continue
        fwd = f"^{re.escape(identifier)}$|^{re.escape(identifier)}\\..*$"
        rev = f"^{re.escape(sw_hostname)}$|^{re.escape(sw_hostname)}\\..*$"
        if re.search(fwd, sw_hostname) or re.search(rev, identifier):
            return sw
    return None


def _mgmt_ip(switch):
    mgmt = switch.get('management') or {}
    return mgmt.get('management_ipv4_address') or mgmt.get('management_ipv6_address')


class _SwitchIpMap(dict):
    """dict {name: management IP} that remembers the lowercase names shared by several switches."""
    ambiguous = frozenset()


def switch_mgmt_ip_map(switches, key='name'):
    """
    Return {switch <key> (e.g. 'name'): management IP}, preferring IPv4 over IPv6.

    Keys keep their case so two switches whose names differ only by case stay distinct; the
    lowercase form is added only when it is unambiguous. Use lookup_switch_ip() to read it.
    """
    ip_map = _SwitchIpMap()
    lowered = {}
    for switch in switches or []:
        identifier = switch.get(key)
        mgmt_ip = _mgmt_ip(switch)
        if identifier and mgmt_ip:
            identifier = str(identifier)
            ip_map[identifier] = mgmt_ip
            lowered.setdefault(identifier.lower(), set()).add(identifier)
    for low, identifiers in lowered.items():
        if len(identifiers) == 1 and low not in ip_map:
            ip_map[low] = ip_map[next(iter(identifiers))]
    ip_map.ambiguous = frozenset(low for low, identifiers in lowered.items() if len(identifiers) > 1)
    return ip_map


def switch_serial_ip_map(switches):
    """
    Return {lowercase serial: management IP} for the switch serial_number and, during a POAP
    replacement, the temporary poap.preprovision.serial_number that the controller may still report.
    A real serial always wins over the preprovision serial of another switch.
    """
    ip_map = {}
    pending = {}
    for switch in switches or []:
        mgmt_ip = _mgmt_ip(switch)
        if not mgmt_ip:
            continue
        if switch.get('serial_number'):
            ip_map[str(switch['serial_number']).lower()] = mgmt_ip
        preprovision_serial = ((switch.get('poap') or {}).get('preprovision') or {}).get('serial_number')
        if preprovision_serial:
            pending[str(preprovision_serial).lower()] = mgmt_ip
    for serial, mgmt_ip in pending.items():
        ip_map.setdefault(serial, mgmt_ip)
    return ip_map


def lookup_switch_ip(ip_map, identifier, default=None):
    """Management IP for a switch name: exact match first, then the case-insensitive form when unambiguous."""
    if identifier is None:
        return default
    identifier = str(identifier)
    if identifier in ip_map:
        return ip_map[identifier]
    low = identifier.lower()
    if low in getattr(ip_map, 'ambiguous', ()):
        return default
    return ip_map.get(low, default)


def resolve_link_endpoints(existing_link, serial_ip_map, name_ip_map):
    """
    Return ((sw1_device, sw1_if), (sw2_device, sw2_if)) for an NDFC link, or None if incomplete.

    Each side is translated to its management IP by sw-serial-number (stable across hostname
    changes), including the temporary POAP serial of a pending replacement. When the serial is
    unknown, or the controller omits it, the sw-sys-name is used.
    Unresolved identifiers are returned as-is, so they never match a data model IP.
    """
    endpoints = []
    for side in ('sw1-info', 'sw2-info'):
        info = existing_link.get(side) or {}
        serial = info.get('sw-serial-number')
        name = info.get('sw-sys-name')
        interface = info.get('if-name')
        if not interface or not (serial or name):
            return None
        device = serial_ip_map.get(str(serial).lower()) if serial else None
        if device is None and name:
            device = lookup_switch_ip(name_ip_map, name)
        endpoints.append((device if device is not None else (serial or name), interface))
    return tuple(endpoints)


def fabric_link_endpoints(link):
    """Return ((src_device, src_if), (dst_device, dst_if)) for a data model fabric link."""
    return (
        (link.get('src_device'), link.get('src_interface')),
        (link.get('dst_device'), link.get('dst_interface')),
    )


def link_endpoint_key(endpoint_a, endpoint_b):
    """Return a direction-independent, case-insensitive key for a link's two endpoints."""
    return frozenset(
        (str(device).lower(), str(interface).lower())
        for device, interface in (endpoint_a, endpoint_b)
    )


def ndfc_get_switch_policy(self, task_vars, tmp, switch_serial_number):
    """
    Get NDFC policy for a given managed switch by the switch's serial number.

    :Parameters:
        :self: Ansible action plugin instance object.
        :task_vars (dict): Ansible task vars.
        :tmp (None, optional): Ansible tmp object. Defaults to None via Action Plugin.
        :switch_serial_number (str): The serial number of the managed switch for which the NDFC policy is to be retrieved.

    :Returns:
        :policy_data: The NDFC policy data for the given switch.

    :Raises:
        N/A
    """
    policy_data = self._execute_module(
        module_name="cisco.dcnm.dcnm_rest",
        module_args={
            "method": "GET",
            "path": f"/appcenter/cisco/ndfc/api/v1/lan-fabric/rest/control/policies/switches/{switch_serial_number}/SWITCH/SWITCH"
        },
        task_vars=task_vars,
        tmp=tmp
    )

    return policy_data


def ndfc_get_switch_policy_using_template(self, task_vars, tmp, switch_serial_number, template_name):
    """
    Get NDFC policy for a given managed switch by the switch's serial number and a specified NDFC template name.

    :Parameters:
        :self: Ansible action plugin instance object.
        :task_vars (dict): Ansible task vars.
        :tmp (None, optional): Ansible tmp object. Defaults to None via Action Plugin.
        :switch_serial_number (str): The serial number of the managed switch for which the NDFC policy is to be retrieved.
        :template_name (str): The name of the NDFC template for which the policy is to be retrieved.

    :Returns:
        :policy_match: The NDFC policy data for the given switch and matching template.

    :Raises:
        :Exception: If the policy for the given switch and template is not found.
    """
    policy_data = ndfc_get_switch_policy(self, task_vars, tmp, switch_serial_number)

    policy_response = policy_data.get("response") or policy_data.get("msg") or {}
    return_code = policy_response.get("RETURN_CODE")
    if return_code != 200:
        raise Exception(f"Policy lookup failed for switch {switch_serial_number}: {policy_response}")

    policy_matches = [
        item for item in policy_response.get("DATA", [])
        if item["templateName"] == template_name and item['serialNumber'] == switch_serial_number
    ]

    if len(policy_matches) > 1 and template_name == "host_11_1":
        raise NdfcDuplicatePolicyError(
            f"Duplicate host_11_1 policies found for switch serial {switch_serial_number}. "
            f"Policy IDs: {_ndfc_policy_id_list(policy_matches)}. "
            "Duplicate hostname policies are controller drift and must be reconciled before continuing."
        )

    if not policy_matches:
        if template_name == "host_11_1":
            policy_match = None
        else:
            err_msg = f"Policy for template {template_name} and switch {switch_serial_number} not found!"
            err_msg += f" Please ensure switch with serial number {switch_serial_number} is part of the fabric."
            raise Exception(err_msg)
    else:
        policy_match = policy_matches[0]

    return policy_match


def ndfc_get_switch_policy_using_desc(self, task_vars, tmp, switch_serial_number, prefix):
    """
    Get NDFC policy for a given managed switch by the switch's serial number and the prepanded string nac.

    :Parameters:
        :self: Ansible action plugin instance object.
        :task_vars (dict): Ansible task vars.
        :tmp (None, optional): Ansible tmp object. Defaults to None via Action Plugin.
        :switch_serial_number (str): The serial number of the managed switch for which the NDFC policy is to be retrieved.

    :Returns:
        :policy_match: The NDFC policy data for the given switch and matching template.

    :Raises:
        N/A
    """
    policy_data = ndfc_get_switch_policy(self, task_vars, tmp, switch_serial_number)

    # Fallback to an empty dict if the result is not a dictionary
    policy_response = policy_data.get("response") or policy_data.get("msg")
    if not isinstance(policy_response, dict):
        policy_response = {}

    return_code = policy_response.get("RETURN_CODE")
    if return_code != 200:
        raise Exception(f"Policy lookup failed for switch {switch_serial_number}: {policy_response}")

    policy_match = [
        item for item in policy_response.get("DATA", [])
        if item.get("description", None) and item.get("description", None).startswith(prefix) and item["source"] == ""
    ]

    return policy_match


def ndfc_get_fabric_attributes(self, task_vars, tmp, fabric):
    """
    Get NDFC fabric attributes.

    :Parameters:
        :self: Ansible action plugin instance object.
        :task_vars (dict): Ansible task vars.
        :tmp (None, optional): Ansible tmp object. Defaults to None via Action Plugin.
        :fabric (str): The fabric name to be retrieved.

    :Returns:
        :fabric_attributes: The NDFC fabric attributes data for the given fabric.

    :Raises:
        N/A
    """
    fabric_response = self._execute_module(
        module_name="cisco.dcnm.dcnm_rest",
        module_args={
            "method": "GET",
            "path": f"/appcenter/cisco/ndfc/api/v1/lan-fabric/rest/control/fabrics/{fabric}",
        },
        task_vars=task_vars,
        tmp=tmp
    )

    fabric_attributes = fabric_response['response']['DATA']['nvPairs']

    return fabric_attributes


def ndfc_get_fabric_switches(self, task_vars, tmp, fabric):
    """
    Get NDFC fabric switches.

    :Parameters:
        :self: Ansible action plugin instance object.
        :task_vars (dict): Ansible task vars.
        :tmp (None, optional): Ansible tmp object. Defaults to None via Action Plugin.
        :fabric (str): The fabric name to be retrieved.

    :Returns:
        :fabric_switches: The NDFC fabric switches data for the given fabric.

    :Raises:
        N/A
    """
    fabric_response = self._execute_module(
        module_name="cisco.dcnm.dcnm_inventory",
        module_args={
            "fabric": fabric,
            "state": "query"
        },
        task_vars=task_vars,
        tmp=tmp
    )

    fabric_switches = []
    for fabric_switch in fabric_response['response']:
        if 'logicalName' in fabric_switch:
            fabric_switches.append(
                {
                    'hostname': fabric_switch['logicalName'],
                    'name': fabric_switch['logicalName'],
                    'mgmt_ip_address': fabric_switch['ipAddress'],
                    'fabric_name': fabric_switch['fabricName'],
                    'serial_number': fabric_switch['serialNumber'],
                    'role': fabric_switch['switchRole'],
                }
            )

    return fabric_switches


def restructure_leaf_tor_data(switches_list, topology_switches, tor_peers):
    """Transform a flat switches list into the nested structure with TOR
    entries under their parent leaf switches.

    Each TOR is placed under ALL of its parent leaves that are present in the
    attach group. If a parent leaf is not explicitly listed in the attach group,
    a synthetic leaf entry is created automatically from topology data.

    Args:
        switches_list: List of switch dicts from network_attach_group
        topology_switches: List of switch dicts from vxlan.topology.switches
        tor_peers: List of tor_peers dicts from vxlan.topology.tor_peers

    Returns:
        Restructured switches list with TOR entries nested under parent leaves

    Example output:
         switches:
           - hostname: leaf-1
             mgmt_ip_address: 192.168.1.10
             tors:
               - hostname: tor-1
                 mgmt_ip_address: 192.168.1.30

           - hostname: leaf-2
             mgmt_ip_address: 192.168.1.20
             tors:
               - hostname: tor-1
                 mgmt_ip_address: 192.168.1.30
    """
    # Build set of TOR hostnames from topology
    tor_hostnames = {
        sw['name'] for sw in topology_switches if sw.get("role") == "tor"
    }

    # Build TOR -> parent leaves mapping from tor_peers
    # Each TOR maps to a list of its parent leaf hostnames
    tor_to_parents = {}
    for peer in tor_peers:
        parent_leaves = []
        if peer.get("parent_leaf1"):
            parent_leaves.append(peer['parent_leaf1'])
        if peer.get("parent_leaf2"):
            parent_leaves.append(peer['parent_leaf2'])

        for key in ("tor1", "tor2"):
            tor_name = peer.get(key)
            if tor_name:
                tor_to_parents[tor_name] = parent_leaves

    # # Build topology hostname -> switch data mapping for creating synthetic entries
    # topology_by_name = {sw['name']: sw for sw in topology_switches}

    # Separate leaf entries and TOR entries
    leaf_entries = []
    tor_entries = []

    for sw in switches_list:
        hostname = sw.get("hostname", "")
        if hostname in tor_hostnames:
            tor_entries.append(sw)
        else:
            leaf_entries.append(sw)

    # Initialize empty 'tors' list for each leaf entry
    for leaf in leaf_entries:
        if "tors" not in leaf:
            leaf['tors'] = []

    # Build hostname -> leaf entry mapping for quick lookup
    leaf_by_hostname = {leaf['hostname']: leaf for leaf in leaf_entries}

    # Collect all required parent leaf hostnames from TOR entries
    # and create synthetic leaf entries for any that are not in the attach group
    for tor_entry in tor_entries:
        tor_hostname = tor_entry['hostname']
        parent_leaves = tor_to_parents.get(tor_hostname, [])
        for parent_hostname in parent_leaves:
            if parent_hostname not in leaf_by_hostname:
                # Create a synthetic leaf entry from topology data
                synthetic_leaf = {'hostname': parent_hostname, 'tors': []}
                leaf_entries.append(synthetic_leaf)
                leaf_by_hostname[parent_hostname] = synthetic_leaf

    # Assign each TOR to ALL of its parent leaves present in this attach group
    for tor_entry in tor_entries:
        tor_hostname = tor_entry['hostname']
        parent_leaves = tor_to_parents.get(tor_hostname, [])
        valid_parents = [p for p in parent_leaves if p in leaf_by_hostname]

        if valid_parents:
            for parent_hostname in valid_parents:
                leaf_by_hostname[parent_hostname]['tors'].append(tor_entry)
        else:
            # No parent leaf defined in tor_peers - keep TOR as top-level entry
            leaf_entries.append(tor_entry)

    return leaf_entries


def ndfc_get_fabric_policies_by_template(self, task_vars, tmp, fabric_name, template_name):
    """
    Get all NDFC policies for a given fabric and template name in bulk.

    :Parameters:
        :self: Ansible action plugin instance object.
        :task_vars (dict): Ansible task vars.
        :tmp (None, optional): Ansible tmp object. Defaults to None via Action Plugin.
        :fabric_name (str): The name of the fabric.
        :template_name (str): The name of the NDFC template.

    :Returns:
        :policies_dict: Dictionary mapping serial_number to policy data.

    :Raises:
        NdfcBulkPolicyApiUnavailable: If the bulk policy lookup API is not installed.
        NdfcDuplicatePolicyError: If duplicate host_11_1 policies are found for a switch serial.
        Exception: If the bulk policy lookup fails for another reason.
    """
    policy_response = self._execute_module(
        module_name="cisco.dcnm.dcnm_rest",
        module_args={
            "method": "GET",
            "path": f"/appcenter/cisco/ndfc/api/v1/lan-fabric/rest/control/policies/{fabric_name}/policy?templateName={template_name}"
        },
        task_vars=task_vars,
        tmp=tmp
    )

    policy_result = policy_response.get("response") or policy_response.get("msg") or {}
    return_code = policy_result.get("RETURN_CODE")

    if return_code == 404:
        raise NdfcBulkPolicyApiUnavailable(
            f"Bulk policy lookup API is unavailable for fabric {fabric_name} and template {template_name}."
        )

    if return_code != 200:
        raise Exception(
            f"Bulk policy lookup failed for fabric {fabric_name} and template {template_name}: {policy_result}"
        )

    # Build a dictionary mapping serial number to policy
    policies_dict = {}
    duplicate_check = {}
    for policy in policy_result.get('DATA') or []:
        serial_number = policy['serialNumber']
        policies_dict[serial_number] = policy
        duplicate_check.setdefault(serial_number, []).append(policy)

    if template_name == "host_11_1":
        duplicate_details = [
            f"{serial_number}: {_ndfc_policy_id_list(policies)}"
            for serial_number, policies in duplicate_check.items()
            if len(policies) > 1
        ]
        if duplicate_details:
            raise NdfcDuplicatePolicyError(
                "Duplicate host_11_1 policies found. "
                f"Serial/policy IDs: {'; '.join(duplicate_details)}. "
                "Duplicate hostname policies are controller drift and must be reconciled before continuing."
            )

    return policies_dict
