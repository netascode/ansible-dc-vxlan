# Copyright (c) 2026 Cisco Systems, Inc. and its affiliates
#
# SPDX-License-Identifier: MIT

from __future__ import absolute_import, division, print_function

__metaclass__ = type

import pytest

from ansible_collections.cisco.nac_dc_vxlan.plugins.action.dtc.policy_groups import (
    PER_SWITCH_POLICY_PATH,
    ActionModule,
    PolicyGroupError,
)

BASE = "/api/v1/manage/fabrics/F1"


def want(name="nac_banner", switches=("S1", "S2"), priority=100, conf="banner motd #hi#\n"):
    return {
        "description": name, "templateName": "banner", "entityType": "switch", "entityName": "SWITCH",
        "priority": priority, "switchIds": list(switches), "templateInputs": {"BANNER": conf},
    }


def have(policy_id="PG-1", **kwargs):
    group = want(**kwargs)
    group.update(policyId=policy_id, templateInputs=dict(group["templateInputs"], POLICY_ID=policy_id))
    return group


class FakeND:
    """Records calls; answers GETs; raises for (method, path) listed in errors."""

    def __init__(self, groups=None, per_switch=None, errors=None):
        self.calls = []
        self.groups = groups or {}
        self.per_switch = per_switch or {}
        self.errors = dict(errors or {})

    def __call__(self, method, path, body=None):
        self.calls.append((method, path, body))
        error = self.errors.pop((method, path), None)
        if error:
            raise PolicyGroupError(f"{method} {path} failed: {error}")
        if method == "GET" and path.startswith(PER_SWITCH_POLICY_PATH):
            return self.per_switch.get(path.rsplit("/", 1)[1], [])
        if method == "GET" and "/policyGroups/" in path:
            return self.groups[path.rsplit("/", 1)[1]]
        if method == "POST" and path.endswith("/policyGroups"):
            return {"policyGroups": [{"status": "success"} for _ in body["policyGroups"]]}
        if method == "POST" and path.endswith("/switchActions/deploy"):
            return {"switchIds": [{"switchId": s, "status": "success"} for s in body["switchIds"]]}
        return {}

    def methods(self):
        return [(method, path.replace(BASE, "")) for method, path, _ in self.calls]


def plugin(fake):
    module = ActionModule.__new__(ActionModule)
    module._base = BASE
    module._request = fake
    return module


def results():
    return {"changed": False, "created": [], "updated": [], "deleted": [], "deployed_switches": []}


@pytest.mark.parametrize("version, ok", [("4.3.1", True), ("4.2.1e", True), ("12.2.2", True), ("3.2.1", False), ("", False)])
def test_version_supported(version, ok):
    assert ActionModule._version_supported(version) is ok


def test_intent_matches_ignores_nd_keys_but_not_trailing_newline():
    assert ActionModule._intent_matches(want(), have())
    assert not ActionModule._intent_matches(want(conf="banner motd #hi#"), have())
    assert not ActionModule._intent_matches(want(priority=5), have())


def test_merge_noop_is_idempotent():
    fake = FakeND()
    res = results()
    plugin(fake)._merge([want()], {"nac_banner": have()}, res)
    assert fake.calls == [] and res["changed"] is False


def test_merge_create_checks_per_switch_copies_without_delete_mode():
    fake = FakeND(per_switch={"S1": [{"description": "nac_banner", "policyId": "POLICY-1", "source": ""}]})
    with pytest.raises(PolicyGroupError, match="nac_banner on S1"):
        plugin(fake)._merge([want()], {}, results())
    assert ("POST", "/policyGroups") not in fake.methods()


def test_merge_create_ignores_group_attachments_and_deleted_copies():
    fake = FakeND(per_switch={"S1": [
        {"description": "nac_banner", "policyId": "POLICY-GROUP-1~S1", "source": ""},
        {"description": "nac_banner", "policyId": "POLICY-2", "source": "", "deleted": True},
    ]})
    res = results()
    plugin(fake)._merge([want()], {}, res)
    assert res["created"] == ["nac_banner"] and res["changed"]


def test_merge_create_with_delete_mode_skips_check():
    fake = FakeND()
    plugin(fake)._merge([want()], {}, results(), delete_allowed=True)
    assert fake.methods() == [("POST", "/policyGroups")]


def test_merge_intent_and_membership_are_separate_puts_with_deploy_between():
    current = have(switches=("S1",), conf="new\n")
    fake = FakeND(groups={"PG-1": current})
    res = results()
    plugin(fake)._merge([want(conf="new\n")], {"nac_banner": have(switches=("S1",))}, res)
    assert fake.methods() == [
        ("PUT", "/policyGroups/PG-1"), ("POST", "/switchActions/deploy"),
        ("GET", "/policyGroups/PG-1"), ("PUT", "/policyGroups/PG-1"),
    ]
    assert fake.calls[0][2]["switchIds"] == ["S1"]
    assert fake.calls[3][2]["switchIds"] == ["S1", "S2"]
    assert res["updated"] == ["nac_banner"] and res["deployed_switches"] == ["S1"]


def test_merge_recreates_group_when_nd_blocks_update():
    fake = FakeND(errors={("PUT", f"{BASE}/policyGroups/PG-1"): "Mark deleted configuration detected, deploy"})
    res = results()
    plugin(fake)._merge([want(conf="new\n")], {"nac_banner": have()}, res)
    assert fake.methods() == [("PUT", "/policyGroups/PG-1"), ("DELETE", "/policyGroups/PG-1"), ("POST", "/policyGroups")]
    assert res["updated"] == ["nac_banner"]


def test_merge_other_put_errors_are_fatal():
    fake = FakeND(errors={("PUT", f"{BASE}/policyGroups/PG-1"): "Invalid template"})
    with pytest.raises(PolicyGroupError, match="Invalid template"):
        plugin(fake)._merge([want(conf="new\n")], {"nac_banner": have()}, results())


def test_delete_stale_only_removes_unwanted():
    fake = FakeND()
    res = results()
    plugin(fake)._delete_stale([want()], {"nac_banner": have(), "nac_old": have("PG-9", name="nac_old")}, res)
    assert fake.methods() == [("DELETE", "/policyGroups/PG-9")] and res["deleted"] == ["nac_old"]


def test_migrate_fails_without_delete_mode_and_deletes_with_it():
    existing = {"nac_banner": have()}
    with pytest.raises(PolicyGroupError, match="policy_delete_mode"):
        plugin(FakeND())._migrate_to_per_switch([], existing, False, results())
    fake = FakeND()
    res = results()
    plugin(fake)._migrate_to_per_switch([], existing, True, res)
    assert res["deleted"] == ["nac_banner"]
    plugin(fake)._migrate_to_per_switch([want()], existing, False, results())  # mode true: no-op
    assert len(fake.calls) == 1
