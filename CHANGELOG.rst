=============================================================
Cisco Ansible NetworkAsCode DC VXLAN Collection Release Notes
=============================================================

All notable changes to this project will be documented in this file.

This project adheres to `Semantic Versioning <http://semver.org/>`_.

.. contents:: ``Release Versions``

`0.11.0`_
=====================

**Release Date:** ``2027-01-05``

Added
-----

* Added per-VRF per-VTEP loopback and unique loopback support
* Added validation for duplicate prefix-list entries and sequence numbers
* Added validation for empty prefix-list references in route-map matches
* Added configurable storage for generated models and execution state using ``nac_generated_files_path``
* Added validation for duplicate fabric links

Modified
--------

* Removed the ``monitor`` option from dot1q port-channel interfaces
* Updated IPv6 prefix-list formatting (``::/0`` to ``0::/0``)
* Updated Python requirements to ``nac-yaml>=2.2.1`` and ``nac-validate>=2.0.0``
* Improved YAML loading, validation and default merging performance
* Improved resource generation and change comparison performance
* Improved validation error messages and model change output

Fixed
-----

* `Fixed IPv6 route-map match commands <https://github.com/netascode/ansible-dc-vxlan/pull/918>`_
* `Fixed fabric link updates and removal, including IPv6 link-local links and destination switch changes <https://github.com/netascode/ansible-dc-vxlan/pull/917>`_
* `Fixed fabric link description and freeform updates that only change capitalization <https://github.com/netascode/ansible-dc-vxlan/pull/917>`_
* `Fixed eBGP fabric creation when BGP ASN auto allocation is disabled <https://github.com/netascode/ansible-dc-vxlan/pull/920>`_


`0.10.0`_
=====================

**Release Date:** ``2026-12-10``

Added
-----

* Added PVLAN network support
* Added new interface properties
* Added validation rules for DHCP relay on SVIs
* Refactored policy engine to use yamale schema for JSON-encoded representation

Fixed
-----

* `Strictly convert boolean control flags passed as extra vars (-e key=value) <https://github.com/netascode/ansible-dc-vxlan/pull/911>`_
* `queuing_policy is constrainted to the enable_qos flag <https://github.com/netascode/ansible-dc-vxlan/pull/895>`_

`0.9.1`_
=====================

**Release Date:** ``2026-10-29``

Fixed
-----

* https://github.com/netascode/ansible-dc-vxlan/issues/867
* https://github.com/netascode/ansible-dc-vxlan/issues/871
* https://github.com/netascode/ansible-dc-vxlan/pull/845
* https://github.com/netascode/ansible-dc-vxlan/pull/897
* https://github.com/netascode/ansible-dc-vxlan/pull/905
* https://github.com/netascode/ansible-dc-vxlan/pull/907

`0.9.0`_
=====================

**Release Date:** ``2026-08-27``

Added
-----

* Added support for ND 4.3.1
* Added ``env_var_`` prefix support to secure data model secrets via environment variables
* Added FEC support for physical interfaces (ND ≥ 4.1)​
* Added discovery credential support for external and ISN fabrics
* Added VLAN ID Override and CLI Freeform config support for Network Attachments​
* Added SVI Admin State for Network Attachments (ND ≥ 4.1)​
* Added QoS Policies for routed interfaces
* Added NGOAM heartbeat timer and network xconnect support
* Added CDP enable/disable support on L2 interfaces
* Added storm control support on L2 interfaces
* Added BGP authentication Type 6 support
* Added manual underlay allocation support for eBGP fabrics

Fixed
-----

* https://github.com/netascode/ansible-dc-vxlan/issues/719
* https://github.com/netascode/ansible-dc-vxlan/issues/750
* https://github.com/netascode/ansible-dc-vxlan/issues/840
* https://github.com/netascode/ansible-dc-vxlan/issues/841
* https://github.com/netascode/ansible-dc-vxlan/issues/854
* https://github.com/netascode/ansible-dc-vxlan/issues/857
* https://github.com/netascode/ansible-dc-vxlan/issues/859
* https://github.com/netascode/ansible-dc-vxlan/issues/861
* https://github.com/netascode/ansible-dc-vxlan/issues/863
* https://github.com/netascode/ansible-dc-vxlan/issues/864
* https://github.com/netascode/ansible-dc-vxlan/issues/869
* https://github.com/netascode/ansible-dc-vxlan/issues/873

`0.8.1`_
=====================

**Release Date:** ``2026-07-15``

Added
-----

* Added support for ND 4.2.1
* Added BGP ASN auto allocation support
* Added greenfield cleanup option
* Added bootstrap cross-reference validation rules

Modified
--------

* With release 0.8.1, the ptp.vlan_id key has been removed from the data model for vxlan.global.ebgp, vxlan.global.external, and vxlan.multisite.isn as the PTP VLAN ID is not supported for these fabric types.
* With release 0.8.1, NaC VXLAN supports the following eBGP fabric scenarios with Nexus Dashboard 4.2 or later releases (See https://netascode.cisco.com for more info):
    •	Multi-AS Mode with ASN Auto Allocation
    •	Multi-AS Mode with Allow Same ASN On Leafs
    •	Same-Tier-AS Mode

Fixed
-----

* https://github.com/netascode/ansible-dc-vxlan/issues/688
* https://github.com/netascode/ansible-dc-vxlan/issues/727
* https://github.com/netascode/ansible-dc-vxlan/issues/749
* https://github.com/netascode/ansible-dc-vxlan/issues/758
* https://github.com/netascode/ansible-dc-vxlan/issues/799
* https://github.com/netascode/ansible-dc-vxlan/issues/810
* https://github.com/netascode/ansible-dc-vxlan/issues/813
* https://github.com/netascode/ansible-dc-vxlan/issues/814
* https://github.com/netascode/ansible-dc-vxlan/issues/822
* https://github.com/netascode/ansible-dc-vxlan/issues/825
* https://github.com/netascode/ansible-dc-vxlan/issues/829
* https://github.com/netascode/ansible-dc-vxlan/issues/834

`0.8.0`_
=====================

**Release Date:** ``2026-05-31``

Added
-----
* This release delivers the DTC Pythonic Consolidation
  * This is a major architectural refactor of the Direct-to-Controller (DTC) roles that replaces per-fabric YAML task files with a unified, data-driven pipeline powered by Python action plugins and externalized YAML registries.
* ``cr_manage_vrfs_networks`` split into independent ``cr_manage_vrfs`` and ``cr_manage_networks`` tags
* Added ``role_create`` and ``role_remove`` top-level role tags
* Added ``cr_manage_links`` and ``cr_manage_tor_pairing`` to iBGP and eBGP VXLAN tag sets
* General performance improvements

Fixed
-----

* https://github.com/netascode/ansible-dc-vxlan/issues/767
* https://github.com/netascode/ansible-dc-vxlan/issues/783
* https://github.com/netascode/ansible-dc-vxlan/issues/786

* Template Fixes
  
  * ndfc_bgw_anycast_vip.j2, ndfc_underlay_ip_address.j2, ndfc_vpc_domain_id_resource.j2

    * Switched from bare ``vxlan.*`` references to fully-qualified ``data_model_extended.vxlan.*``

  * ndfc_fabric_links.j2

    * Added ``peer1_ipv4_addr`` / ``peer2_ipv4_addr`` support for numbered fabric links

  * ndfc_policy.j2

    * Added guard for empty switches list to prevent empty policy render

  * dc_vxlan_fabric_attach_vrfs_loopbacks.j2, msd_fabric_attach_vrfs_loopbacks.j2, mcfg_fabric_attach_vrfs_loopbacks.j2

    * Widened loopback attach condition to include ``loopback_ipv4``, ``loopback_ipv6``, and ``freeform_config``

  * ndfc_underlay_ip_address.j2

    * Added anycast RP resource allocation for multicast replication mode

  * mcfg_fabric_attach_vrfs_loopbacks.j2

    * Fixed ``vlan_id`` type (quoted string for NDFC API)


`0.7.2`_
=====================

**Release Date:** ``2026-05-01``

Added
-----
* Added support for network attachments on TOR devices that are part of Multisite fabrics

Fixed
-----

* https://github.com/netascode/ansible-dc-vxlan/issues/786


`0.7.1`_
=====================

**Release Date:** ``2026-03-17``

Fixed
-----

* https://github.com/netascode/ansible-dc-vxlan/issues/742
* https://github.com/netascode/ansible-dc-vxlan/issues/744


`0.7.0`_
=====================

**Release Date:** ``2026-03-13``

Added
-----

* NEW Feature: ToR Pairing support
   * ToR switch with port channel directly connected to the leaf switch (standalone)
   * ToR switch connected to leaf switches in a vPC pair
   * ToR switches with back-to-back vPC connections with leaf and ToR switches in vPC pair
* Added discovery credentials support
* Added MPLS Hand-off fabric settings for VXLAN iBGP EVPN fabric
* Added interface QoS settings support for the following interface types:
   * access
   * trunk
   * port-channel access
   * port-channel trunk
   * vPC access
   * vPC trunk
* Added MVPN VRI ID range support in VXLAN iBGP and eBGP EVPN fabric types
* Added various fabric setting freeform support for VXLAN iBGP and eBGP fabric types under vxlan.global.ibgp or vxlan.global.ebgp:
   * pre-interface leaf freeform
   * pre-interface spine freeform
   * pre-interface tor freeform
   * post-interface leaf freeform
   * post-interface spine freeform
   * post-interface tor freeform
   * infra fabric link freeform
   * aaa freeform
   * banner freeform
   * bootstrap freeform (iBGP VXLAN, eBGP VXLAN, and also External fabric type)
   * spine ibgp peer template freeform (iBGP VXLAN only)
   * leaf ibgp peer template freeform (iBGP VXLAN only)
* Added MTU support under edge_connections

Modified
--------

* Updated External fabric type to leverage base collection fabric module 
   * Backwards compatibility maintained for previously created External fabrics
* Moved enable_mvpn_vri_id_range from residing under vxlan.global.ibgp or vxlan.global.ebgp to reside under vxlan.underlay.multicast
   * Aligns support for added MVPN VRI ID range under vxlan.underlay.multicast
   * New data model path: vxlan.underlay.multicast.enable_mvpn_vri_id_range

Fixed
-----

* https://github.com/netascode/ansible-dc-vxlan/issues/718
* https://github.com/netascode/ansible-dc-vxlan/issues/721
* https://github.com/netascode/ansible-dc-vxlan/pull/722
* https://github.com/netascode/ansible-dc-vxlan/issues/723
* https://github.com/netascode/ansible-dc-vxlan/issues/734
* https://github.com/netascode/ansible-dc-vxlan/issues/737


`0.6.0`_
=====================

**Release Date:** ``2026-02-05``

Added
-----

* NEW Feature: Support for Multi-Cluster Fabric Groups (MCFG)
    * Support for MCFG Parent Fabric Group
    * Support for VXLAN Child Fabric
    * Support for ISN Child Fabric
* NEW Feature: Support for up to 16 DHCP servers.  Increased from 3 to 16.
* NEW Feature: Support for service account / discovery credentials for POAP
* Added support monitor mode for interfaces in data model
* Added native vlan support for vPC interfaces

Fixed
-----
* https://github.com/netascode/ansible-dc-vxlan/issues/201
* https://github.com/netascode/ansible-dc-vxlan/issues/333
* https://github.com/netascode/ansible-dc-vxlan/issues/398
* https://github.com/netascode/ansible-dc-vxlan/issues/492
* https://github.com/netascode/ansible-dc-vxlan/issues/568
* https://github.com/netascode/ansible-dc-vxlan/issues/631
* https://github.com/netascode/ansible-dc-vxlan/issues/644
* https://github.com/netascode/ansible-dc-vxlan/issues/645
* https://github.com/netascode/ansible-dc-vxlan/issues/647
* https://github.com/netascode/ansible-dc-vxlan/issues/649
* https://github.com/netascode/ansible-dc-vxlan/issues/652
* https://github.com/netascode/ansible-dc-vxlan/issues/655
* https://github.com/netascode/ansible-dc-vxlan/issues/656
* https://github.com/netascode/ansible-dc-vxlan/issues/660
* https://github.com/netascode/ansible-dc-vxlan/issues/662
* https://github.com/netascode/ansible-dc-vxlan/issues/667
* https://github.com/netascode/ansible-dc-vxlan/issues/676
* https://github.com/netascode/ansible-dc-vxlan/issues/677
* https://github.com/netascode/ansible-dc-vxlan/issues/689
* https://github.com/netascode/ansible-dc-vxlan/issues/691
* https://github.com/netascode/ansible-dc-vxlan/issues/697
* https://github.com/netascode/ansible-dc-vxlan/issues/699
* https://github.com/netascode/ansible-dc-vxlan/issues/702
* https://github.com/netascode/ansible-dc-vxlan/issues/708


`0.5.1`_
=====================

**Release Date:** ``2025-10-27``

Modified
--------

* Deprecated keys under `vxlan.global` that are now available only under the following fabric types:
    * iBGP EVPN fabric type: `vxlan.global.ibgp`
    * External fabric type: `vxlan.global.external`

* Improved performance when managing interfaces, fabric links, networks, VRFs, vPC peers, vPC Domain IDs, and underlay IP addresses when the `force_run_all` flag is set to `false`. These performance improvements are not currently supported for pipeline workflows.

Fixed
-----
* https://github.com/netascode/ansible-dc-vxlan/issues/649
* https://github.com/netascode/ansible-dc-vxlan/issues/652
* https://github.com/netascode/ansible-dc-vxlan/pull/622
* https://github.com/netascode/ansible-dc-vxlan/pull/623
* https://github.com/netascode/ansible-dc-vxlan/pull/624
* https://github.com/netascode/ansible-dc-vxlan/pull/629
* https://github.com/netascode/ansible-dc-vxlan/pull/632
* https://github.com/netascode/ansible-dc-vxlan/pull/633
* https://github.com/netascode/ansible-dc-vxlan/pull/637
* https://github.com/netascode/ansible-dc-vxlan/pull/642

`0.5.0`_
=====================

**Release Date:** ``2025-09-22``

Added
-----

* Added initial support for VXLAN eBGP EVPN fabric type that includes:
    * Fabric management
    * Underlay & Overlay configuration using provided documentation and examples: https://netascode.cisco.com/docs/data_models/vxlan/global/global/
    * Device discovery
    * vPC
    * Interfaces
    * Overlay (VRFs and Networks)
    * Policy
    * **Note**: eBGP EVPN fabric type introduces and only supports global configuration under `vxlan.global.ebgp`
* Added additional backwards compatiability support for NDFC 3.1
* Added support for creating and managing vPC domain / vPC pair in data model for external fabric
* Added support for L3VNI without VLAN for iBGP and eBGP EVPN fabric types
* Added support for additional LACP attributes in data model for port-channels
* Added support for individual per-switch credentials
    * Support documentation can be found here: https://github.com/netascode/ansible-dc-vxlan/blob/0.5.0/docs/SWITCH_CREDENTIALS_GUIDE.md
* Added support for breakout interfaces with pre-provision device workflows
* Added initial support for unified Nexus Dashboard 4.1 via legacy, backwards compatiable NDFC APIs

Modified
--------

* Updated iac-validate to use nac-validate in validate role
* Updated `vxlan.global` keys to align with supported fabric types
    * iBGP EVPN fabric type should use: `vxlan.global.ibgp`
    * External fabric type should use: `vxlan.global.external`
    * eBGP EVPN fabric type introduces properties `vxlan.global.ebgp` starting in this release, `0.5.0`
    * Backwards compatiability is provided for `vxlan.global` keys for iBGP and External fabric types
* Updated pointer to defaults used for ISN and MSD fabric types to use `defaults.vxlan.multisite` keys

Fixed
-----
* https://github.com/netascode/ansible-dc-vxlan/issues/301
* https://github.com/netascode/ansible-dc-vxlan/issues/315
* https://github.com/netascode/ansible-dc-vxlan/issues/337
* https://github.com/netascode/ansible-dc-vxlan/issues/383
* https://github.com/netascode/ansible-dc-vxlan/issues/390
* https://github.com/netascode/ansible-dc-vxlan/issues/407
* https://github.com/netascode/ansible-dc-vxlan/issues/413
* https://github.com/netascode/ansible-dc-vxlan/issues/425
* https://github.com/netascode/ansible-dc-vxlan/issues/430
* https://github.com/netascode/ansible-dc-vxlan/issues/435
* https://github.com/netascode/ansible-dc-vxlan/issues/439
* https://github.com/netascode/ansible-dc-vxlan/issues/441
* https://github.com/netascode/ansible-dc-vxlan/issues/442
* https://github.com/netascode/ansible-dc-vxlan/issues/443
* https://github.com/netascode/ansible-dc-vxlan/issues/445
* https://github.com/netascode/ansible-dc-vxlan/issues/447
* https://github.com/netascode/ansible-dc-vxlan/issues/451
* https://github.com/netascode/ansible-dc-vxlan/issues/457
* https://github.com/netascode/ansible-dc-vxlan/issues/458
* https://github.com/netascode/ansible-dc-vxlan/issues/466
* https://github.com/netascode/ansible-dc-vxlan/issues/468
* https://github.com/netascode/ansible-dc-vxlan/issues/472
* https://github.com/netascode/ansible-dc-vxlan/issues/490
* https://github.com/netascode/ansible-dc-vxlan/issues/505
* https://github.com/netascode/ansible-dc-vxlan/issues/513
* https://github.com/netascode/ansible-dc-vxlan/issues/528
* https://github.com/netascode/ansible-dc-vxlan/issues/532
* https://github.com/netascode/ansible-dc-vxlan/issues/537
* https://github.com/netascode/ansible-dc-vxlan/issues/540
* https://github.com/netascode/ansible-dc-vxlan/issues/545
* https://github.com/netascode/ansible-dc-vxlan/issues/550
* https://github.com/netascode/ansible-dc-vxlan/issues/551
* https://github.com/netascode/ansible-dc-vxlan/issues/553
* https://github.com/netascode/ansible-dc-vxlan/issues/555
* https://github.com/netascode/ansible-dc-vxlan/issues/558
* https://github.com/netascode/ansible-dc-vxlan/issues/566
* https://github.com/netascode/ansible-dc-vxlan/issues/589
* https://github.com/netascode/ansible-dc-vxlan/issues/595

`0.4.3`_
=====================

**Release Date:** ``2025-07-02``

Added
-----

* Added support for manual underlay IP address allocation
* Added support for manually allocating vPC domain IDs
* Added support for breakout interfaces
* Added support for dot1q interface type
* Added support for orphan ports, duplex, and native VLAN for interface types access, access port-channel, trunk, and trunk port-channel

Modified
--------

* Updated defaults to include ``domain_id`` and ``lb_id`` defaults for PTP
* Removed the requirement to have ports defined for ``vxlan.overlay.networks.network_attach_groups`` in VXLAN fabrics
* Updated POAP and pre-provision workflow
    * This update allows devices to be discovered using discovery mode, poap and pre-provision workflows. Previously the solution did not allow both poap and pre-provision in the same datafile.
    * Note: The poap.boostrap setting under the device is only used for POAP mode without pre-provision first. It is not used by a pre-provision or pre-provision + POAP workflow.

Fixed
-----
* https://github.com/netascode/ansible-dc-vxlan/issues/32
* https://github.com/netascode/ansible-dc-vxlan/issues/388
* https://github.com/netascode/ansible-dc-vxlan/issues/391
* https://github.com/netascode/ansible-dc-vxlan/issues/400
* https://github.com/netascode/ansible-dc-vxlan/issues/405
* https://github.com/netascode/ansible-dc-vxlan/issues/409
* https://github.com/netascode/ansible-dc-vxlan/issues/411
* https://github.com/netascode/ansible-dc-vxlan/issues/421
* https://github.com/netascode/ansible-dc-vxlan/issues/424

`0.4.2`_
=====================

**Release Date:** ``2025-06-02``

Added
-----

* Added support for the following model properties:
    - ``vxlan.multisite.layer2_vni_range``
    - ``vxlan.multisite.layer3_vni_range``
    - ``vxlan.global.layer2_vni_range``
    - ``vxlan.global.layer3_vni_range``
    - ``vxlan.global.layer2_vlan_range``
    - ``vxlan.global.layer3_vlan_range``
    - ``vxlan.underlay.ipv6.underlay_routing_loopback_ip_range``
    - ``vxlan.underlay.ipv6.underlay_vtep_loopback_ip_range``
    - ``vxlan.underlay.ipv6.underlay_rp_loopback_ip_range``
    - ``vxlan.underlay.ipv6.underlay_subnet_ip_range``
    - ``vxlan.underlay.multicast.ipv4.authentication_enable``
    - ``vxlan.underlay.multicast.ipv4.authentication_key``
    - ``vxlan.underlay.multicast.ipv6.group_subnet``
    - ``vxlan.underlay.multicast.ipv6.trmv6_enable``
    - ``vxlan.underlay.multicast.ipv6.trmv6_default_group``

Modified
--------

* The following keys have been relocated under ``vxlan.underlay.ipv4`` and data model files will need to be updated accordingly:
    - ``vxlan.underlay.ipv4.fabric_interface_numbering``
    - ``vxlan.underlay.ipv4.subnet_mask``
* The following keys have been relocated under ``vxlan.underlay.multicast.ipv4`` and data model files will need to be updated accordingly:
    - ``vxlan.underlay.multicast.ipv4.group_subnet``
    - ``vxlan.underlay.multicast.ipv4.trm_enable``
    - ``vxlan.underlay.multicast.ipv4.trm_default_group``

Fixed
-----
* https://github.com/netascode/ansible-dc-vxlan/issues/239
* https://github.com/netascode/ansible-dc-vxlan/issues/262
* https://github.com/netascode/ansible-dc-vxlan/issues/349
* https://github.com/netascode/ansible-dc-vxlan/issues/350
* https://github.com/netascode/ansible-dc-vxlan/issues/352
* https://github.com/netascode/ansible-dc-vxlan/issues/371
* https://github.com/netascode/ansible-dc-vxlan/issues/373
* https://github.com/netascode/ansible-dc-vxlan/issues/380
* https://github.com/netascode/ansible-dc-vxlan/issues/386

`0.4.1`_
=====================

**Release Date:** ``2025-04-24``

Added
-----

* Added ability to manage edge connections to external fabrics
* Added support for checking if a fabric is in a multisite domain and disallow management of ``vxlan.overlay.vrfs`` and ``vxlan.overlay.networks`` under the child fabric

Modified
--------

* Added various multisite fixes and introduced new ``child_fabrics`` model key under ``vxlan.multisite.overlay.vrfs`` and ``vxlan.multisite.overlay.networks`` for defining site-specific attributes

Fixed
-----

* https://github.com/netascode/ansible-dc-vxlan/issues/232
* https://github.com/netascode/ansible-dc-vxlan/issues/274
* https://github.com/netascode/ansible-dc-vxlan/issues/292
* https://github.com/netascode/ansible-dc-vxlan/issues/293
* https://github.com/netascode/ansible-dc-vxlan/issues/294
* https://github.com/netascode/ansible-dc-vxlan/issues/295
* https://github.com/netascode/ansible-dc-vxlan/issues/296
* https://github.com/netascode/ansible-dc-vxlan/issues/302
* https://github.com/netascode/ansible-dc-vxlan/issues/303
* https://github.com/netascode/ansible-dc-vxlan/issues/308
* https://github.com/netascode/ansible-dc-vxlan/issues/311
* https://github.com/netascode/ansible-dc-vxlan/issues/314
* https://github.com/netascode/ansible-dc-vxlan/issues/320
* https://github.com/netascode/ansible-dc-vxlan/issues/325
* https://github.com/netascode/ansible-dc-vxlan/issues/327
* https://github.com/netascode/ansible-dc-vxlan/issues/331
* https://github.com/netascode/ansible-dc-vxlan/issues/335
* https://github.com/netascode/ansible-dc-vxlan/issues/336
* https://github.com/netascode/ansible-dc-vxlan/issues/340
* https://github.com/netascode/ansible-dc-vxlan/issues/343
* https://github.com/netascode/ansible-dc-vxlan/issues/345
* https://github.com/netascode/ansible-dc-vxlan/issues/355

`0.4.0`_
=====================

**Release Date:** ``2025-02-28``

Added
-----

* NEW Feature: Support for data model defined policy based VRF-LITE
* NEW Feature: Support for data model defined policy based Route-Control
* NEW Feature: Support for Multi-Site Domain (MSD)
    * Support for VXLAN Child Fabric
    * Support for ISN Child Fabric
    * Support for MSD Parent Fabric
    * Support for new multisite child fabric, vrf and network delete mode protection flags
    * Only MSD is supported for MultiSite deployments.  MFD will be supported in a future release.
* NEW Feature: Support for managing inter-fabric links and External fabrics with ansible tag support to limit execution
* Enhanced data model validation and preprocessing
* Added new model keys for defining fabric ``name`` and ``type``

Example:

.. code-block:: yaml

    vxlan:
        fabric:
            name: nac-fabric1
            type: VXLAN_EVPN # Other allowed fabric types: MSD, ISN, External
        global:
            # name: nac-fabric1
            # fabric_type: VXLAN_EVPN


The ``name`` and ``fabric`` keys under ``vxlan.global`` are still supported but will be deprecated in future releases.

Modified
--------

* Updated model key ``vxlan.overlay_services`` to be ``vxlan.overlay`` (backwards compatible)

Fixed
-----

* https://github.com/netascode/ansible-dc-vxlan/issues/234
* https://github.com/netascode/ansible-dc-vxlan/issues/235
* https://github.com/netascode/ansible-dc-vxlan/issues/236
* https://github.com/netascode/ansible-dc-vxlan/issues/237
* https://github.com/netascode/ansible-dc-vxlan/issues/243
* https://github.com/netascode/ansible-dc-vxlan/issues/246
* https://github.com/netascode/ansible-dc-vxlan/issues/252
* https://github.com/netascode/ansible-dc-vxlan/issues/253
* https://github.com/netascode/ansible-dc-vxlan/issues/256
* https://github.com/netascode/ansible-dc-vxlan/issues/259
* https://github.com/netascode/ansible-dc-vxlan/issues/265
* https://github.com/netascode/ansible-dc-vxlan/issues/270
* https://github.com/netascode/ansible-dc-vxlan/issues/272
* https://github.com/netascode/ansible-dc-vxlan/issues/276


`0.3.0`_
=====================

**Release Date:** ``2024-11-12``

Added
-----

* Support for selective execution based on data model changes
* Support for defining custom default values for data model
* Support for defining custom NDFC Policies
* Performance improvements for adding devices to a fabric
* Support for POAP when adding devices to a fabric
* New connectivity_check role for verifying connectivity and authentication to NDFC
* Updated tag support to include the following tags:
    - cc_verify
    - cr_manage_policy
    - rr_manage_policy
* Update to service model keys:
    - VRF `attach_group` changes to `vrf_attach_group`` under `vxlan.overlay_services.vrfs`
    - Network `attach_group` changes to `network_attach_group`` under `vxlan.overlay_services.networks`
* Support for Spanning-Tree in data model and fabric creation in NDFC 12.2.2 or later
* Support for IPv6 fabric underlay
* Support new and update pre-validation rules:
    - 201: Verify a spanning tree protocol mutually exclusive parameters
    - 202: Verify Fabric Underlay Supports Multicast for TRM
    - 203: Verify Fabric Underlay ISIS Authentication
    - 401: Cross Reference VRFs and Networks items in the Service Model
    - 402: Verify VRF elements are enabled in fabric overlay services
    - 403: Verify Network elements are enabled in fabric overlay services
    - 501: Verify Policy Cross Reference Between Policies, Groups, and Switches

Fixed
-----
- https://github.com/netascode/ansible-dc-vxlan/issues/21
- https://github.com/netascode/ansible-dc-vxlan/issues/67
- https://github.com/netascode/ansible-dc-vxlan/issues/104
- https://github.com/netascode/ansible-dc-vxlan/issues/119
- https://github.com/netascode/ansible-dc-vxlan/issues/120
- https://github.com/netascode/ansible-dc-vxlan/issues/151
- https://github.com/netascode/ansible-dc-vxlan/issues/153
- https://github.com/netascode/ansible-dc-vxlan/issues/170
- https://github.com/netascode/ansible-dc-vxlan/issues/184
- https://github.com/netascode/ansible-dc-vxlan/issues/188
- https://github.com/netascode/ansible-dc-vxlan/issues/192

`0.2.0`_
=====================

**Release Date:** ``2024-06-28``

Added
-----

* Support for the following device inventory roles.  Only applies to adding devices to a fabric with these role types.
    - border_spine
    - border_gateway
    - border_gateway_spine
    - super_spine
    - border_super_spine
    - border_gateway_super_spine
* Added SysLog Server Support - Fabric Creation Stage
* Added DHCP Support and Secondary IP Address Support - Network Creation Stage
* Support for Ansible Tags
    - Tags to limit execution and target specific roles in the collection
    - Tags to limit execution and target specific stages inside a role

Fixed
-----
- https://github.com/netascode/ansible-dc-vxlan/issues/111
- https://github.com/netascode/ansible-dc-vxlan/issues/112
- https://github.com/netascode/ansible-dc-vxlan/issues/127
- https://github.com/netascode/ansible-dc-vxlan/issues/135

`0.1.0`_
=====================

**Release Date:** ``2024-06``

- Initial release of the Ansible NetworkAsCode DC VXLAN collection

Added
-----

The following roles have been added to the collection:


* Role: `cisco.nac_dc_vxlan.validate <https://github.com/netascode/ansible-dc-vxlan/blob/develop/roles/validate/README.md>`_
* Role: `cisco.nac_dc_vxlan.dtc.create <https://github.com/netascode/ansible-dc-vxlan/blob/develop/roles/dtc/create/README.md>`_
* Role: `cisco.nac_dc_vxlan.dtc.deploy <https://github.com/netascode/ansible-dc-vxlan/blob/develop/roles/dtc/deploy/README.md>`_
* Role: `cisco.nac_dc_vxlan.dtc.remove <https://github.com/netascode/ansible-dc-vxlan/blob/develop/roles/dtc/remove/README.md>`_

This version of the collection includes support for an IPv4 Underlay only.  Support for IPv6 Underlay will be available in the next release.

.. _0.11.0: https://github.com/netascode/ansible-dc-vxlan/compare/0.10.0...0.11.0
.. _0.10.0: https://github.com/netascode/ansible-dc-vxlan/compare/0.9.1...0.10.0
.. _0.9.1: https://github.com/netascode/ansible-dc-vxlan/compare/0.9.0...0.9.1
.. _0.9.0: https://github.com/netascode/ansible-dc-vxlan/compare/0.8.1...0.9.0
.. _0.8.1: https://github.com/netascode/ansible-dc-vxlan/compare/0.8.0...0.8.1
.. _0.8.0: https://github.com/netascode/ansible-dc-vxlan/compare/0.7.2...0.8.0
.. _0.7.2: https://github.com/netascode/ansible-dc-vxlan/compare/0.7.1...0.7.2
.. _0.7.1: https://github.com/netascode/ansible-dc-vxlan/compare/0.7.0...0.7.1
.. _0.7.0: https://github.com/netascode/ansible-dc-vxlan/compare/0.6.0...0.7.0
.. _0.6.0: https://github.com/netascode/ansible-dc-vxlan/compare/0.5.1...0.6.0
.. _0.5.1: https://github.com/netascode/ansible-dc-vxlan/compare/0.5.0...0.5.1
.. _0.5.0: https://github.com/netascode/ansible-dc-vxlan/compare/0.4.3...0.5.0
.. _0.4.3: https://github.com/netascode/ansible-dc-vxlan/compare/0.4.2...0.4.3
.. _0.4.2: https://github.com/netascode/ansible-dc-vxlan/compare/0.4.1...0.4.2
.. _0.4.1: https://github.com/netascode/ansible-dc-vxlan/compare/0.4.0...0.4.1
.. _0.4.0: https://github.com/netascode/ansible-dc-vxlan/compare/0.3.0...0.4.0
.. _0.3.0: https://github.com/netascode/ansible-dc-vxlan/compare/0.2.0...0.3.0
.. _0.2.0: https://github.com/netascode/ansible-dc-vxlan/compare/0.1.0...0.2.0
.. _0.1.0: https://github.com/netascode/ansible-dc-vxlan/compare/0.1.0...0.1.0
