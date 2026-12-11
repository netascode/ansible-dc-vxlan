import ipaddress


class Rule:
    id = "325"
    description = """Verify DHCP relay configuration: each dhcp_relay_servers entry requires both address and vrf;
        at most 4 servers on an SVI and 16 on routed, routed_po and routed_sub; SVI (mode: vlan) relay addresses must be IPv4"""
    severity = "HIGH"

    # SVI has four fixed relay slots; the routed parents take a list of up to 16
    MAX_SERVERS = {'vlan': 4, 'routed': 16, 'routed_po': 16, 'routed_sub': 16}

    @classmethod
    def match(cls, data_model):
        results = []
        switches_check = cls.data_model_key_check(data_model, ['vxlan', 'topology', 'switches'])
        if 'switches' not in switches_check['keys_data']:
            return results

        switches = data_model['vxlan']['topology']['switches']
        for switch in switches:
            for interface in switch.get('interfaces', []):
                servers = interface.get('dhcp_relay_servers')
                if not servers:
                    continue

                # Check 1: per-mode server limit
                max_servers = cls.MAX_SERVERS.get(interface.get('mode'), 4)
                if len(servers) > max_servers:
                    results.append(
                        f"For switch {switch.get('name')} "
                        f"interface {interface.get('name')} "
                        f"dhcp_relay_servers has {len(servers)} entries; "
                        f"at most {max_servers} are supported for mode {interface.get('mode')}."
                    )

                # Check 2: each entry requires both address and vrf
                for idx, entry in enumerate(servers, start=1):
                    if not isinstance(entry, dict):
                        continue
                    address = entry.get('ip_address')
                    vrf = entry.get('vrf')
                    if address is None:
                        results.append(
                            f"For switch {switch.get('name')} "
                            f"interface {interface.get('name')} "
                            f"dhcp_relay_servers entry {idx} is missing 'ip_address'."
                        )
                    # SVI relays use the four fixed IPv4 slots of int_vlan (dhcp_server_addr1-4)
                    if address is not None and interface.get('mode') == 'vlan' and not cls.is_ipv4(address):
                        results.append(
                            f"For switch {switch.get('name')} "
                            f"interface {interface.get('name')} "
                            f"DHCP relay entry {idx} must use an IPv4 address ({address})."
                        )
                    if vrf is None:
                        results.append(
                            f"For switch {switch.get('name')} "
                            f"interface {interface.get('name')} "
                            f"dhcp_relay_servers entry {idx} is missing 'vrf' "
                            f"(VRF is required for each DHCP relay server)."
                        )

        return results

    @staticmethod
    def is_ipv4(address):
        try:
            return isinstance(ipaddress.ip_address(str(address)), ipaddress.IPv4Address)
        except ValueError:
            return False

    @classmethod
    def data_model_key_check(cls, tested_object, keys):
        dm_key_dict = {
            'keys_found': [], 'keys_not_found': [],
            'keys_data': [], 'keys_no_data': [],
        }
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
