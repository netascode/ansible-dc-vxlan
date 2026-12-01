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

from ansible_collections.cisco.nac_dc_vxlan.plugins.action.common.prepare_plugins.prep_005_resolve_env_vars import (
    ENV_VAR_PREFIX,
    resolve_env_vars_in_value_pure,
)

display = Display()


class ActionModule(ActionBase):
    """
    This class is used to compare the existing links with the links that you are
    looking to add to the fabric. If the link already exists, it will be added to
    the not_required_links list.
    """

    # Profile field -> nvPairs key mapping for value-level comparison
    PROFILE_TO_NV = {
        'admin_state': 'ADMIN_STATE',
        'mtu': 'MTU',
        'peer1_description': 'PEER1_DESC',
        'peer2_description': 'PEER2_DESC',
        'peer1_cmds': 'PEER1_CONF',
        'peer2_cmds': 'PEER2_CONF',
        'peer1_ipv4_addr': 'PEER1_IP',
        'peer2_ipv4_addr': 'PEER2_IP',
        'enable_macsec': 'ENABLE_MACSEC',
    }

    # Optional/conditional fields that may be absent from desired profile
    # but present on controller (field removal detection)
    REMOVAL_KEYS = {
        'peer1_cmds': 'PEER1_CONF',
        'peer2_cmds': 'PEER2_CONF',
    }

    def _link_profile_changed(self, link, existing_link):
        """
        Compare enriched link profile against controller nvPairs.

        Returns True if any profile value differs from the controller,
        or if the controller has non-empty values for fields absent
        from the desired profile (field removal detection).
        """
        nv = existing_link.get('nvPairs', {})
        profile = link.get('profile', {})
        src = link.get('src_device', '')
        src_if = link.get('src_interface', '')
        dst = link.get('dst_device', '')
        dst_if = link.get('dst_interface', '')

        # Forward check: desired profile keys differ from controller.
        # Values are never logged: freeform fields (PEER*_CONF) can hold secrets.
        for pkey, nv_key in self.PROFILE_TO_NV.items():
            if pkey in profile:
                desired_val = str(profile[pkey]).strip()
                if ENV_VAR_PREFIX in desired_val:
                    # Desired data stays tokenized (env_var_*) while the controller
                    # holds the resolved value: resolve a local copy for this
                    # comparison only, so unchanged links stay idempotent.
                    desired_val = resolve_env_vars_in_value_pure(
                        desired_val, f"{src}:{src_if}.{pkey}"
                    )[0].strip()
                ctrl_val = str(nv.get(nv_key, '')).strip()
                if desired_val.lower() != ctrl_val.lower():
                    display.vvv(
                        f"existing_links_check: DIFF [{src}:{src_if}->{dst}:{dst_if}]: "
                        f"{pkey} differs from controller {nv_key}"
                    )
                    return True

        # Reverse check: controller has non-empty values for keys
        # absent from desired profile (field was removed by user)
        for pkey, nv_key in self.REMOVAL_KEYS.items():
            if pkey not in profile:
                ctrl_val = str(nv.get(nv_key, '')).strip()
                if ctrl_val:
                    display.vvv(
                        f"existing_links_check: DIFF [{src}:{src_if}->{dst}:{dst_if}]: "
                        f"{nv_key} set on controller but "
                        f"{pkey} absent from desired profile (removed)"
                    )
                    return True

        display.vvv(
            f"existing_links_check: NO DIFF [{src}:{src_if}->{dst}:{dst_if}]: "
            f"profile matches controller"
        )
        return False

    def run(self, tmp=None, task_vars=None):
        results = super(ActionModule, self).run(tmp, task_vars)
        existing_links = self._task.args['existing_links']
        fabric_links = self._task.args['fabric_links']
        switch_list = self._task.args['switch_data_model']
        required_links = []
        not_required_links = []
        display.vvv(f"existing_links_check: {len(fabric_links)} configured links, {len(existing_links)} existing links from NDFC")
        for link in fabric_links:
            display.vvv(
                f"existing_links_check: evaluating configured link "
                f"src={link.get('src_device')}:{link.get('src_interface')} → "
                f"dst={link.get('dst_device')}:{link.get('dst_interface')} "
                f"template={link.get('template')}"
            )
            for existing_link in existing_links:
                if (
                    'sw1-info' in existing_link and
                    'sw2-info' in existing_link and
                    'sw-sys-name' in existing_link['sw1-info'] and
                    'sw-sys-name' in existing_link['sw2-info']
                ):
                    for switch in switch_list:
                        if existing_link['sw1-info']['sw-sys-name'].lower() == switch['name'].lower():
                            existing_link['sw1-info']['sw-sys-name'] = switch['management']['management_ipv4_address']
                        if existing_link['sw2-info']['sw-sys-name'].lower() == switch['name'].lower():
                            existing_link['sw2-info']['sw-sys-name'] = switch['management']['management_ipv4_address']

                    # Check if the existing link matches the fabric link in either direction
                    if ((existing_link['sw1-info']['sw-sys-name'].lower() == link['src_device'].lower() and
                         existing_link['sw1-info']['if-name'].lower() == link['src_interface'].lower() and
                         existing_link['sw2-info']['sw-sys-name'].lower() == link['dst_device'].lower() and
                         existing_link['sw2-info']['if-name'].lower() == link['dst_interface'].lower()) or
                        (existing_link['sw1-info']['sw-sys-name'].lower() == link['dst_device'].lower() and
                         existing_link['sw1-info']['if-name'].lower() == link['dst_interface'].lower() and
                         existing_link['sw2-info']['sw-sys-name'].lower() == link['src_device'].lower() and
                         existing_link['sw2-info']['if-name'].lower() == link['src_interface'].lower())):

                        existing_template = existing_link.get('templateName', '<missing>')
                        display.vvv(
                            f"existing_links_check: MATCH found — "
                            f"existing sw1={existing_link['sw1-info']['sw-sys-name']}:{existing_link['sw1-info']['if-name']} "
                            f"sw2={existing_link['sw2-info']['sw-sys-name']}:{existing_link['sw2-info']['if-name']} "
                            f"templateName={existing_template}"
                        )

                        # If the link is in reverse order, swap the src and dst to match
                        # swap also in profile peer1 and peer2
                        # Don't swap IP addresses, bc they are assigned based on existing link
                        # and should not change
                        if (
                            existing_link['sw1-info']['sw-sys-name'].lower() == link['dst_device'].lower()
                            and existing_link['sw1-info']['if-name'].lower() == link['dst_interface'].lower()
                            and existing_link['sw2-info']['sw-sys-name'].lower() == link['src_device'].lower()
                            and existing_link['sw2-info']['if-name'].lower() == link['src_interface'].lower()
                        ):
                            link['src_device'], link['dst_device'] = link['dst_device'], link['src_device']
                            link['src_interface'], link['dst_interface'] = link['dst_interface'], link['src_interface']
                            # Safely swap descriptions without creating keys when absent
                            p1_desc = link['profile'].pop('peer1_description', None)
                            p2_desc = link['profile'].pop('peer2_description', None)
                            if p2_desc is not None:
                                link['profile']['peer1_description'] = p2_desc
                            if p1_desc is not None:
                                link['profile']['peer2_description'] = p1_desc
                            # Freeform commands render as peer1_cmds/peer2_cmds
                            # (ndfc_fabric_links.j2), not peer1_freeform.
                            p1_cmds = link['profile'].pop('peer1_cmds', None)
                            p2_cmds = link['profile'].pop('peer2_cmds', None)
                            if p2_cmds is not None:
                                link['profile']['peer1_cmds'] = p2_cmds
                            if p1_cmds is not None:
                                link['profile']['peer2_cmds'] = p1_cmds
                            # Explicit model IPv4 addresses follow their endpoints.
                            # Numbered links overwrite these from the controller below.
                            p1_ip = link['profile'].pop('peer1_ipv4_addr', None)
                            p2_ip = link['profile'].pop('peer2_ipv4_addr', None)
                            if p2_ip is not None:
                                link['profile']['peer1_ipv4_addr'] = p2_ip
                            if p1_ip is not None:
                                link['profile']['peer2_ipv4_addr'] = p1_ip

                        if 'templateName' not in existing_link:
                            # Discovered-only adjacency (no policy attached on NDFC).
                            # Link is in the data model and direction is already
                            # normalized above, so push the intent. Next run returns a
                            # real templateName and the diff branches below stay idempotent.
                            display.vvv("existing_links_check: → REQUIRED (templateName missing, configuring data-model link on discovered adjacency)")
                            required_links.append(link)
                        elif existing_link['templateName'] == 'int_pre_provision_intra_fabric_link':
                            display.vvv("existing_links_check: → REQUIRED (pre-provision)")
                            required_links.append(link)
                        elif existing_link['templateName'] == 'int_intra_fabric_num_link':
                            # Populate additional fields from existing link
                            # into the required link. IPs are assigned by ND and not managed in NaC Fabric link
                            # at this time.
                            # When template is defined as int_pre_provision_intra_fabric_link, template is converted
                            # by ND to int_intra_fabric_num_link, when fabric-link is P2P and IPs are assigned.
                            link['template'] = 'int_intra_fabric_num_link'
                            link['profile']['peer1_ipv4_addr'] = existing_link['nvPairs']['PEER1_IP']
                            link['profile']['peer2_ipv4_addr'] = existing_link['nvPairs']['PEER2_IP']
                            if existing_link.get('nvPairs').get('ENABLE_MACSEC'):
                                link['profile']['enable_macsec'] = existing_link['nvPairs']['ENABLE_MACSEC']
                            else:
                                link['profile']['enable_macsec'] = 'false'
                            if self._link_profile_changed(link, existing_link):
                                display.vvv("existing_links_check: → REQUIRED (num_link, enriched, profile changed)")
                                required_links.append(link)
                            else:
                                display.vvv("existing_links_check: → NOT REQUIRED (num_link, enriched, profile matches)")
                                not_required_links.append(link)
                        elif existing_link['templateName'] == 'int_intra_fabric_unnum_link':
                            link["template"] = "int_intra_fabric_unnum_link"
                            if self._link_profile_changed(link, existing_link):
                                display.vvv("existing_links_check: → REQUIRED (unnum_link, profile changed)")
                                required_links.append(link)
                            else:
                                display.vvv("existing_links_check: → NOT REQUIRED (unnum_link, profile matches)")
                                not_required_links.append(link)
                        else:
                            display.vvv(
                                f"existing_links_check: → NOT REQUIRED "
                                f"(unrecognized templateName={existing_link['templateName']})"
                            )
                            not_required_links.append(link)
            if link not in required_links and link not in not_required_links:
                display.vvv("existing_links_check: → REQUIRED (no existing match, new link)")
                required_links.append(link)

        display.vvv(
            f"existing_links_check: RESULT — "
            f"required={len(required_links)}, not_required={len(not_required_links)}"
        )
        results['required_links'] = required_links
        return results
