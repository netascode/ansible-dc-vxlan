# Copyright (c) 2026 Cisco Systems, Inc. and its affiliates
#
# SPDX-License-Identifier: MIT

from __future__ import absolute_import, division, print_function

__metaclass__ = type

import pytest

from ansible_collections.cisco.nac_dc_vxlan.plugins.action.dtc.policy_groups import (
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

    def __init__(self, groups=None, errors=None):
        self.calls = []
        self.groups = groups or {}
        self.errors = dict(errors or {})

    def __call__(self, method, path, body=None):
        self.calls.append((method, path, body))
        error = self.errors.pop((method, path), None)
        if error:
            raise PolicyGroupError(f"{method} {path} failed: {error}")
        if method == "GET" and "/policyGroups/" in path:
            return self.groups[path.rsplit("/", 1)[1]]
        if method == "POST" and path.endswith("/policyGroups"):
            return {"policyGroups": [{"status": "success"} for _item in body["policyGroups"]]}
        return {}

    def methods(self):
        return [(method, path.replace(BASE, "")) for method, path, _body in self.calls]


def plugin(fake):
    module = ActionModule.__new__(ActionModule)
    module._base = BASE
    module._request = fake
    return module


def results():
    return {"changed": False, "created": [], "updated": [], "deleted": []}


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


def test_merge_create_is_one_post():
    fake = FakeND()
    res = results()
    plugin(fake)._merge([want()], {}, res)
    assert fake.methods() == [("POST", "/policyGroups")]
    assert res["created"] == ["nac_banner"] and res["changed"] is True


def test_merge_settings_only_is_one_put_keeping_switches():
    fake = FakeND()
    res = results()
    plugin(fake)._merge([want(conf="new\n")], {"nac_banner": have()}, res)
    assert fake.methods() == [("PUT", "/policyGroups/PG-1")]
    assert fake.calls[0][2]["switchIds"] == ["S1", "S2"]
    assert fake.calls[0][2]["templateInputs"] == {"BANNER": "new\n"}
    assert res["updated"] == ["nac_banner"] and res["changed"] is True


def test_merge_membership_only_is_one_put_keeping_settings():
    current = have(switches=("S1",))
    fake = FakeND(groups={"PG-1": current})
    res = results()
    plugin(fake)._merge([want()], {"nac_banner": have(switches=("S1",))}, res)
    assert fake.methods() == [("GET", "/policyGroups/PG-1"), ("PUT", "/policyGroups/PG-1")]
    assert fake.calls[1][2]["switchIds"] == ["S1", "S2"]
    assert res["updated"] == ["nac_banner"]


def test_merge_settings_and_membership_recreates_group_without_deploy():
    """ND rejects both in one PUT; recreate with the full desired state, never deploy."""
    fake = FakeND()
    res = results()
    plugin(fake)._merge([want(conf="new\n")], {"nac_banner": have(switches=("S1",))}, res)
    assert fake.methods() == [("DELETE", "/policyGroups/PG-1"), ("POST", "/policyGroups")]
    created = fake.calls[1][2]["policyGroups"][0]
    assert created["switchIds"] == ["S1", "S2"] and created["templateInputs"] == {"BANNER": "new\n"}
    assert res["updated"] == ["nac_banner"] and res["changed"] is True
    assert not any("deploy" in call[1] for call in fake.calls)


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
