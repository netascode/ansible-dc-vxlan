"""Rule 504 to check route-control prefix-list entry uniqueness and route-map prefix-list references."""
import ipaddress


class Rule:
    """
    Class 504 - Verify route-control prefix-list uniqueness and route-map prefix-list references
    """

    id = "504"
    description = "Verify route-control prefix-list uniqueness and route-map prefix-list references"
    severity = "HIGH"
    results = []

    MATCH_LIST_KEYS = ('address_prefix_list', 'next_hop_prefix_list', 'route_src_prefix_list')

    @classmethod
    def match(cls, data_model):
        """
        Checks duplicate prefix-list entries and empty IPv4/IPv6 match lists in route-maps.
        """
        cls.results = []
        cls.validate_prefix_lists(data_model, "ipv4_prefix_lists", "IPv4")
        cls.validate_prefix_lists(data_model, "ipv6_prefix_lists", "IPv6")
        cls.validate_empty_match_lists(data_model)
        return cls.results

    @classmethod
    def canonical_mask(cls, mask):
        """Return the canonical text of an IP mask, so that equivalent spellings compare equal."""
        try:
            return str(ipaddress.ip_address(str(mask)))
        except ValueError:
            return str(mask)

    @classmethod
    def validate_prefix_lists(cls, data, prefix_list_key, address_family):
        """Report duplicate sequence numbers and duplicate normalized entries of one prefix list family."""
        prefix_lists = cls.safeget(data, [
            "vxlan", "overlay_extensions", "route_control", prefix_list_key])
        if not prefix_lists:
            return
        for prefix in prefix_lists:
            seen_sequences = set()
            seen_rules = {}
            location = 'vxlan.overlay_extensions.route_control.{0}.{1}'.format(
                prefix_list_key, prefix.get('name', '<unnamed>'))
            for entry in prefix.get("entries") or []:
                seq = entry.get('seq_number')
                if seq is not None:
                    if seq in seen_sequences:
                        cls.results.append('{0}: duplicate seq_number {1}'.format(location, seq))
                    seen_sequences.add(seq)
                if "prefix" not in entry:
                    continue
                network = cls._network(entry["prefix"])
                if network is None or network.version != (4 if address_family == 'IPv4' else 6):
                    # Syntax and address-family errors are reported by rule 503.
                    continue
                modifiers = tuple(cls._modifier(entry, key) for key in ('eq', 'ge', 'le', 'mask'))
                rule = (str(network), entry.get('operation'), modifiers)
                if rule in seen_rules:
                    cls.results.append(
                        '{0}: duplicate normalized prefix-list entry {1} '
                        'at sequences {2} and {3} (same operation and modifiers)'.format(
                            location, network, seen_rules[rule], seq))
                else:
                    seen_rules[rule] = seq

    @classmethod
    def _modifier(cls, entry, key):
        value = entry.get(key)
        if value is None:
            return None
        if key == 'mask':
            return cls.canonical_mask(value)
        return str(value)

    @classmethod
    def _network(cls, prefix):
        try:
            return ipaddress.ip_network(str(prefix), strict=False)
        except ValueError:
            return None

    @classmethod
    def validate_empty_match_lists(cls, data):
        """An IPv4 or IPv6 match with an explicit empty prefix-list would render a command without a list name."""
        route_maps = cls.safeget(data, ["vxlan", "overlay_extensions", "route_control", "route_maps"]) or []
        for route_map in route_maps:
            for entry in route_map.get("entries") or []:
                for match in entry.get("match") or []:
                    for family in ('ipv4', 'ipv6'):
                        block = match.get(family) if isinstance(match, dict) else None
                        if not isinstance(block, dict):
                            continue
                        for key in cls.MATCH_LIST_KEYS:
                            if key in block and not block[key]:
                                cls.results.append(
                                    'vxlan.overlay_extensions.route_control.route_maps.{0}.entries.{1}: '
                                    '{2} {3} is empty; a prefix-list name is required'.format(
                                        route_map.get('name', '<unnamed>'), entry.get('seq_number'),
                                        family, key))

    @classmethod
    def safeget(cls, dictionary, keys):
        """Return the nested value, or None if one of the keys is missing."""
        for key in keys:
            if not isinstance(dictionary, dict):
                return None
            dictionary = dictionary.get(key)
        return dictionary
