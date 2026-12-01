# Copyright (c) 2026 Cisco Systems, Inc. and its affiliates
#
# SPDX-License-Identifier: MIT

from __future__ import absolute_import, division, print_function

__metaclass__ = type

import copy

import pytest

from ansible_collections.cisco.nac_dc_vxlan.plugins.action.common.prepare_plugins.prep_007_policy_groups import (
    PreparePlugin,
    to_policy_group_mode,
)

HOST = "F1"

BASE_MODEL = {
    "vxlan": {
        "fabric": {"name": "F1", "type": "VXLAN_EVPN"},
        "topology": {"switches": [
            {"name": "leaf1", "serial_number": "SER1", "management": {"management_ipv4_address": "10.0.0.1"}},
            {"name": "leaf2", "serial_number": "SER2"},
        ]},
        "policy": {
            "policies": [{"name": "banner"}, {"name": "qos policy"}],
            "groups": [
                {"name": "common", "priority": 100, "policies": [{"name": "banner"}]},
                {"name": "leafs", "priority": 50, "policies": [{"name": "qos policy"}, {"name": "banner"}]},
            ],
            "switches": [
                {"name": "10.0.0.1", "groups": ["common"]},
                {"name": "leaf2", "groups": ["common", "leafs"]},
            ],
        },
    }
}


def run(mode, model=None, default_priority=500):
    results = {"failed": False, "msg": None, "model_extended": copy.deepcopy(model or BASE_MODEL)}
    plugin = PreparePlugin(
        host_name=HOST,
        hostvars={HOST: {"policy_group_mode": mode}},
        default_values={"vxlan": {"policy": {"priority": default_priority}}},
        templates_path="",
        results=results,
    )
    return plugin.prepare()


@pytest.mark.parametrize("value, expected", [
    (True, True), (False, False), (None, False), ("true", True), ("False", False),
    ("yes", True), ("0", False), ("", False), ("group", None),
])
def test_to_policy_group_mode(value, expected):
    assert to_policy_group_mode(value) is expected


def test_false_leaves_model_untouched():
    results = run(False)
    assert results["model_extended"] == BASE_MODEL


def test_invalid_mode_fails():
    results = run("group")
    assert results["failed"] and "invalid" in results["msg"]


def test_groups_built_and_switches_cleared():
    policy = run(True)["model_extended"]["vxlan"]["policy"]
    assert policy["switches"] == []
    groups = {group["name"]: group for group in policy["policy_groups_nd"]}
    assert [group["name"] for group in policy["policy_groups_nd"]] == ["banner", "qos policy"]
    # Switch referenced by management IP resolves to its serial.
    assert groups["banner"]["switch_serials"] == ["SER1", "SER2"]
    assert groups["qos policy"] == {
        "name": "qos policy", "description": "nac_qos_policy", "priority": 50, "switch_serials": ["SER2"],
    }


def test_priority_conflict_uses_lowest_independent_of_order():
    first = run(True)["model_extended"]["vxlan"]["policy"]["policy_groups_nd"]
    reordered = copy.deepcopy(BASE_MODEL)
    reordered["vxlan"]["policy"]["switches"].reverse()
    second = run(True, reordered)["model_extended"]["vxlan"]["policy"]["policy_groups_nd"]
    assert first == second
    assert {group["name"]: group["priority"] for group in first}["banner"] == 50


def test_policy_level_priority_wins_over_group():
    model = copy.deepcopy(BASE_MODEL)
    model["vxlan"]["policy"]["groups"][1]["policies"][0]["priority"] = 7
    groups = {g["name"]: g for g in run(True, model)["model_extended"]["vxlan"]["policy"]["policy_groups_nd"]}
    assert groups["qos policy"]["priority"] == 7


def test_default_priority_when_group_has_none():
    model = copy.deepcopy(BASE_MODEL)
    model["vxlan"]["policy"]["groups"] = [{"name": "common", "policies": [{"name": "banner"}]}]
    model["vxlan"]["policy"]["switches"] = [{"name": "leaf2", "groups": ["common", "missing"]}]
    groups = run(True, model, default_priority=321)["model_extended"]["vxlan"]["policy"]["policy_groups_nd"]
    assert groups == [{"name": "banner", "description": "nac_banner", "priority": 321, "switch_serials": ["SER2"]}]


def test_unknown_switch_fails():
    model = copy.deepcopy(BASE_MODEL)
    model["vxlan"]["policy"]["switches"].append({"name": "ghost", "groups": ["common"]})
    results = run(True, model)
    assert results["failed"] and "ghost" in results["msg"]


@pytest.mark.parametrize("fabric_type", ["MSD", "MCFG"])
def test_unsupported_fabric_type_fails(fabric_type):
    model = copy.deepcopy(BASE_MODEL)
    model["vxlan"]["fabric"]["type"] = fabric_type
    results = run(True, model)
    assert results["failed"] and fabric_type in results["msg"]


def test_no_policy_switches_is_noop():
    model = copy.deepcopy(BASE_MODEL)
    model["vxlan"]["policy"]["switches"] = []
    model["vxlan"]["fabric"]["type"] = "MSD"
    results = run(True, model)
    assert not results["failed"] and "policy_groups_nd" not in results["model_extended"]["vxlan"]["policy"]
