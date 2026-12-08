# Copyright (c) 2026 Cisco Systems, Inc. and its affiliates
#
# SPDX-License-Identifier: MIT

from __future__ import absolute_import, division, print_function

__metaclass__ = type

import copy

import pytest

from ansible_collections.cisco.nac_dc_vxlan.plugins.action.common.prepare_plugins.prep_007_policy_groups import (
    PreparePlugin,
)

HOST = "F1"

MIXED_MODEL = {
    "vxlan": {
        "fabric": {"name": "F1", "type": "VXLAN_EVPN"},
        "topology": {"switches": [
            {"name": "leaf-1", "serial_number": "SER1", "management": {"management_ipv4_address": "10.0.0.1"}},
            {"name": "leaf-2", "serial_number": "SER2"},
        ]},
        "policy": {
            "policies": [
                {"name": "login-banner", "managed_as": "group"},
                {"name": "enable-grpc", "managed_as": "individual"},
            ],
            "groups": [
                {
                    "name": "leaf-settings",
                    "priority": 500,
                    "policies": [
                        {"name": "login-banner"},
                        {"name": "enable-grpc", "priority": 50},
                    ],
                },
            ],
            "switches": [
                {"name": "10.0.0.1", "groups": ["leaf-settings"]},
                {"name": "leaf-2", "groups": ["leaf-settings"]},
            ],
        },
    }
}


def run(model=None, default_priority=500, default_managed_as="individual"):
    results = {"failed": False, "msg": None, "model_extended": copy.deepcopy(model or MIXED_MODEL)}
    plugin = PreparePlugin(
        host_name=HOST,
        hostvars={HOST: {}},
        default_values={"vxlan": {"policy": {"priority": default_priority, "managed_as": default_managed_as}}},
        templates_path="",
        results=results,
    )
    return plugin.prepare()


def test_no_grouped_policies_leaves_model_untouched():
    model = copy.deepcopy(MIXED_MODEL)
    model["vxlan"]["policy"]["policies"][0].pop("managed_as")
    results = run(model)
    assert not results["failed"]
    assert results["model_extended"] == model
    assert "policy_groups_nd" not in results["model_extended"]["vxlan"]["policy"]


def test_mixed_group_splits_grouped_and_per_switch_policies():
    res = run()
    assert not res["failed"]
    policy = res["model_extended"]["vxlan"]["policy"]

    # login-banner becomes one ND policy group with mgmt IP resolved to serial
    assert policy["policy_groups_nd"] == [{
        "name": "login-banner",
        "description": "nac_login-banner",
        "priority": 500,
        "switch_serials": ["SER1", "SER2"],
    }]

    # enable-grpc remains on the per-switch path inside leaf-settings
    assert policy["groups"] == [{
        "name": "leaf-settings",
        "priority": 500,
        "policies": [{"name": "enable-grpc", "priority": 50}],
    }]
    assert policy["switches"] == [
        {"name": "10.0.0.1", "groups": ["leaf-settings"]},
        {"name": "leaf-2", "groups": ["leaf-settings"]},
    ]


def test_all_grouped_clears_per_switch_groups_and_switches():
    model = copy.deepcopy(MIXED_MODEL)
    model["vxlan"]["policy"]["policies"][1]["managed_as"] = "group"
    res = run(model)
    assert not res["failed"]
    policy = res["model_extended"]["vxlan"]["policy"]

    assert [g["name"] for g in policy["policy_groups_nd"]] == ["enable-grpc", "login-banner"]
    assert policy["policy_groups_nd"][0]["priority"] == 50
    assert policy["policy_groups_nd"][1]["priority"] == 500
    assert policy["groups"] == []
    assert policy["switches"] == []


def test_same_switch_via_multiple_groups_is_deduplicated():
    model = copy.deepcopy(MIXED_MODEL)
    model["vxlan"]["policy"]["groups"].append({
        "name": "extra",
        "priority": 500,
        "policies": [{"name": "login-banner"}],
    })
    model["vxlan"]["policy"]["switches"][1]["groups"].append("extra")
    res = run(model)
    assert not res["failed"]
    groups = res["model_extended"]["vxlan"]["policy"]["policy_groups_nd"]
    assert groups == [{
        "name": "login-banner",
        "description": "nac_login-banner",
        "priority": 500,
        "switch_serials": ["SER1", "SER2"],
    }]


def test_conflicting_priorities_fail_defensively():
    model = copy.deepcopy(MIXED_MODEL)
    model["vxlan"]["policy"]["groups"].append({
        "name": "other",
        "priority": 100,
        "policies": [{"name": "login-banner"}],
    })
    model["vxlan"]["policy"]["switches"][1]["groups"].append("other")
    res = run(model)
    assert res["failed"]
    assert "login-banner" in res["msg"] and "100" in res["msg"] and "500" in res["msg"]


def test_default_priority_and_spaces_in_name():
    model = copy.deepcopy(MIXED_MODEL)
    model["vxlan"]["policy"]["policies"] = [{"name": "qos policy", "managed_as": "group"}]
    model["vxlan"]["policy"]["groups"] = [{"name": "g1", "policies": [{"name": "qos policy"}]}]
    model["vxlan"]["policy"]["switches"] = [{"name": "leaf-2", "groups": ["g1", "missing"]}]
    res = run(model, default_priority=321)
    assert not res["failed"]
    assert res["model_extended"]["vxlan"]["policy"]["policy_groups_nd"] == [{
        "name": "qos policy",
        "description": "nac_qos_policy",
        "priority": 321,
        "switch_serials": ["SER2"],
    }]


def test_default_managed_as_group_applies_to_unspecified_policies():
    model = copy.deepcopy(MIXED_MODEL)
    model["vxlan"]["policy"]["policies"][0].pop("managed_as")
    res = run(model, default_managed_as="group")
    assert not res["failed"]
    # login-banner inherits default True; enable-grpc explicitly False stays per-switch
    policy = res["model_extended"]["vxlan"]["policy"]
    assert [g["name"] for g in policy["policy_groups_nd"]] == ["login-banner"]
    assert policy["groups"][0]["policies"] == [{"name": "enable-grpc", "priority": 50}]


def test_unknown_switch_serial_fails():
    model = copy.deepcopy(MIXED_MODEL)
    model["vxlan"]["policy"]["switches"].append({"name": "ghost", "groups": ["leaf-settings"]})
    res = run(model)
    assert res["failed"] and "ghost" in res["msg"]


@pytest.mark.parametrize("fabric_type", ["MSD", "MCFG"])
def test_unsupported_fabric_type_fails(fabric_type):
    model = copy.deepcopy(MIXED_MODEL)
    model["vxlan"]["fabric"]["type"] = fabric_type
    res = run(model)
    assert res["failed"] and fabric_type in res["msg"]


def test_unassigned_grouped_policy_creates_no_empty_group():
    model = copy.deepcopy(MIXED_MODEL)
    model["vxlan"]["policy"]["switches"] = []
    res = run(model)
    assert not res["failed"]
    assert "policy_groups_nd" not in res["model_extended"]["vxlan"]["policy"]
