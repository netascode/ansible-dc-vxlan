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

import re

from ansible.errors import AnsibleActionFail
from ansible.utils.display import Display
from ansible.plugins.action import ActionBase
from ansible_collections.cisco.nac_dc_vxlan.plugins.plugin_utils.helper_functions import (
    FABRIC_LINK_TEMPLATE_NUM,
    FABRIC_LINK_TEMPLATE_PRE_PROVISION,
    FABRIC_LINK_TEMPLATE_UNNUM,
    FABRIC_LINK_TEMPLATE_IPV6_LINK_LOCAL,
    fabric_link_endpoints,
    link_endpoint_key,
    lookup_switch_ip,
    resolve_link_endpoints,
    switch_mgmt_ip_map,
    switch_serial_ip_map,
)

display = Display()

ARGUMENT_SPEC = dict(
    existing_links=dict(type='list', elements='dict', required=True),
    fabric_links=dict(type='list', elements='dict', required=True),
    switch_data_model=dict(type='list', elements='dict', required=True),
    declared_links=dict(type='list', elements='dict', required=False, default=[]),
)

REMOVABLE_TEMPLATES = (
    FABRIC_LINK_TEMPLATE_PRE_PROVISION, FABRIC_LINK_TEMPLATE_NUM, FABRIC_LINK_TEMPLATE_UNNUM, FABRIC_LINK_TEMPLATE_IPV6_LINK_LOCAL,
)


def normalize_interface(name):
    """Lower-case interface name with the eth / e short forms expanded to ethernet."""
    name = str(name).lower()
    return re.sub(r'^e(?:th(?:ernet)?)?(?=\d)', 'ethernet', name)


class ActionModule(ActionBase):
    """
    This class is used to compare the existing links with the links that you are
    looking to remove from the fabric. If the link is not required, it will be
    added to links_to_be_removed (full run) and links_removable_in_diff_run (diff run).
    links_audit lists the controller links that are not in the data model but kept (in a full run only, for links without fabricName), with the reason.
    """
    def run(self, tmp=None, task_vars=None):
        results = super(ActionModule, self).run(tmp, task_vars)
        results['changed'] = False

        try:
            # Also rejects a null fabric_links, which would otherwise mark every link for removal.
            _validation, args = self.validate_argument_spec(argument_spec=ARGUMENT_SPEC)
        except AnsibleActionFail as error:
            results.update(failed=True, msg=f"links_filter_and_remove: {error.message}")
            return results

        serial_ip_map = switch_serial_ip_map(args['switch_data_model'])
        name_ip_map = switch_mgmt_ip_map(args['switch_data_model'])
        known_devices = {str(ip).lower() for ip in (*serial_ip_map.values(), *name_ip_map.values())}
        managed_link_keys = {
            link_endpoint_key(*fabric_link_endpoints(link)) for link in args['fabric_links']
        }
        # Data model entries without a template (e.g. manual underlay allocation) are not rendered as links but still declare the link
        for link in args['declared_links']:
            src = lookup_switch_ip(name_ip_map, link.get('source_device'), link.get('source_device'))
            dst = lookup_switch_ip(name_ip_map, link.get('dest_device'), link.get('dest_device'))
            managed_link_keys.add(link_endpoint_key(
                (src, normalize_interface(link.get('source_interface'))), (dst, normalize_interface(link.get('dest_interface')))))
        links_to_be_removed = []
        links_removable_in_diff_run = []
        links_audit = []

        for existing_link in args['existing_links']:
            if existing_link.get('templateName') not in REMOVABLE_TEMPLATES:
                continue

            endpoints = resolve_link_endpoints(existing_link, serial_ip_map, name_ip_map)
            if endpoints is None:
                display.vvv("links_filter_and_remove: skipping controller link with incomplete sw1-info/sw2-info")
                continue
            if link_endpoint_key(*endpoints) in managed_link_keys:
                continue

            (src_device, src_interface), (dst_device, dst_interface) = endpoints
            audit = {'link': f"{src_device}:{src_interface} -> {dst_device}:{dst_interface}", 'template': existing_link['templateName']}
            unknown_devices = [device for device in (src_device, dst_device) if str(device).lower() not in known_devices]
            sw1_fabric = (existing_link.get('sw1-info') or {}).get('fabric-name')
            if unknown_devices:
                display.warning(
                    f"links_filter_and_remove: not removing link {src_device}:{src_interface} -> "
                    f"{dst_device}:{dst_interface}; device(s) {', '.join(map(str, unknown_devices))} "
                    f"not found in the switch data model"
                )
                links_audit.append(dict(audit, reason='kept: device not found in the switch data model'))
                continue
            if existing_link.get('port-channel-id') is not None:
                links_audit.append(dict(audit, reason='kept: member of a port-channel'))
                continue
            if sw1_fabric != (existing_link.get('sw2-info') or {}).get('fabric-name'):
                links_audit.append(dict(audit, reason='kept: link to another fabric'))
                continue

            dst_fabric = existing_link.get('fabricName') or sw1_fabric
            if dst_fabric is None:
                links_audit.append(dict(audit, reason='kept: fabric name unknown'))
                continue

            link_to_remove = {
                'dst_fabric': dst_fabric,
                'src_device': src_device,
                'src_interface': src_interface,
                'dst_device': dst_device,
                'dst_interface': dst_interface,
            }
            links_removable_in_diff_run.append(link_to_remove)
            # Links without a fabricName were not created by dcnm_links (adopted, converted or system links).
            # A full run never removes them; a diff run does when they were removed from the data model.
            if existing_link.get('fabricName') is None:
                links_audit.append(dict(audit, reason='no fabricName: kept in a full run, removed in a diff run when it left the data model'))
                continue
            links_to_be_removed.append(link_to_remove)

        results['links_to_be_removed'] = links_to_be_removed
        results['links_removable_in_diff_run'] = links_removable_in_diff_run
        results['links_audit'] = links_audit
        return results
