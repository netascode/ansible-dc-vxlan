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

DOCUMENTATION = r"""
  name: ip_canonical
  version_added: "0.8.0"
  short_description: Return the canonical text form of an IPv4 or IPv6 address
  description:
    - Return C(str(ipaddress.ip_address(value))), the form cisco.dcnm.dcnm_interface requires for DHCP relay servers.
    - IPv6 is compressed and lowercased; an IPv6 scope identifier (C(%eth0)) is kept; IPv4 is unchanged.
  positional: address
  options:
    address:
      description: The IPv4 or IPv6 address.
      type: str
      required: true
"""

EXAMPLES = r"""
srvr_ip: "{{ '2001:0DB8::10' | cisco.nac_dc_vxlan.ip_canonical }}"  # 2001:db8::10
"""

RETURN = r"""
  _value:
    description: The canonical address text.
    type: str
"""

import ipaddress

from ansible.errors import AnsibleFilterError
from ansible.module_utils.common.text.converters import to_native
from jinja2.runtime import Undefined


def ip_canonical(address):
    """Canonical text of an IP address, matching the dcnm_interface DHCP relay validator."""
    if isinstance(address, Undefined):
        return address
    try:
        return str(ipaddress.ip_address(to_native(address).strip()))
    except ValueError as e:
        raise AnsibleFilterError("ip_canonical: %r is not an IPv4 or IPv6 address" % (address,), orig_exc=e)


# ---- Ansible filters ----
class FilterModule(object):
    """ Canonical IP address filter """

    def filters(self):
        return {
            "ip_canonical": ip_canonical
        }
