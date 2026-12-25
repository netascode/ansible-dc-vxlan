class Rule:
    id = "329"
    description = "Verify secondary_ipv4_addresses is only set on loopback interfaces with mode fabric_loopback"
    severity = "HIGH"

    @classmethod
    def match(cls, data_model):
        results = []
        switches = ((data_model.get('vxlan') or {}).get('topology') or {}).get('switches') or []
        for switch in switches:
            for interface in switch.get('interfaces', []):
                if interface.get('secondary_ipv4_addresses') and interface.get('mode') != 'fabric_loopback':
                    results.append(
                        f"For switch {switch.get('name')} interface {interface.get('name')} "
                        f"secondary_ipv4_addresses is only supported with mode fabric_loopback "
                        f"(ND template int_fabric_loopback_11_1)."
                    )
        return results
