# Copyright (c) 2026 Cisco Systems, Inc. and its affiliates
#
# SPDX-License-Identifier: MIT

"""Unit tests for JIT env_var_ resolution and egress masking."""

from __future__ import absolute_import, division, print_function

__metaclass__ = type

import json
import os
import unittest
from unittest import mock

from ansible_collections.cisco.nac_dc_vxlan.plugins.action.common.prepare_plugins.prep_005_resolve_env_vars import (
    UnresolvedEnvVarError,
    resolve_env_vars,
    validate_env_vars_recursive,
)
from ansible_collections.cisco.nac_dc_vxlan.plugins.plugin_utils.secret_manager import (
    MASK,
    OMIT_PLACEHOLDER,
    SecretManager,
    _build_secret_matcher,
)

ENV = {
    'env_var_BGP_KEY': 'Bgp-Secret-1',
    'env_var_QUOTED': 'q"uo\\te',
    'env_var_SHORT': 'ab',
    'env_var_EMPTY': '',
}


@mock.patch.dict(os.environ, ENV)
class TestResolveEnvVars(unittest.TestCase):

    def test_plain_string_substitution(self):
        value, secrets = resolve_env_vars('key env_var_BGP_KEY end', 'p')
        self.assertEqual(value, 'key Bgp-Secret-1 end')
        self.assertEqual(secrets, ['Bgp-Secret-1'])

    def test_no_token_unchanged(self):
        self.assertEqual(resolve_env_vars('no tokens', 'p'), ('no tokens', []))

    def test_empty_value_resolves_but_is_not_a_secret(self):
        self.assertEqual(resolve_env_vars('env_var_EMPTY', 'p'), ('', []))

    def test_unset_variable_fails_closed(self):
        with self.assertRaises(UnresolvedEnvVarError) as ctx:
            resolve_env_vars('env_var_NOT_SET_ANYWHERE', 'vxlan.x')
        self.assertIn('vxlan.x', str(ctx.exception))

    def test_json_string_stays_valid_with_special_characters(self):
        raw = json.dumps({'KEY': 'env_var_QUOTED', 'nested': ['env_var_BGP_KEY', 5]})
        value, secrets = resolve_env_vars(raw, 'p')
        self.assertEqual(json.loads(value), {'KEY': 'q"uo\\te', 'nested': ['Bgp-Secret-1', 5]})
        self.assertEqual(sorted(secrets), sorted(['q"uo\\te', 'Bgp-Secret-1']))

    def test_brace_prefixed_non_json_uses_plain_substitution(self):
        value, _ = resolve_env_vars('{not json env_var_BGP_KEY', 'p')
        self.assertEqual(value, '{not json Bgp-Secret-1')

    def test_validate_reports_every_missing_path(self):
        data = {'a': 'env_var_BGP_KEY', 'b': [{'c': 'env_var_MISSING_ONE'}]}
        count, missing = validate_env_vars_recursive(data)
        self.assertEqual(count, 1)
        self.assertEqual(missing, [('env_var_MISSING_ONE', 'b[0].c')])


@mock.patch.dict(os.environ, ENV)
class TestSecretManager(unittest.TestCase):

    def test_prepare_and_resolve_resolves_strips_omit_and_copies(self):
        data = {
            'fabric': 'f1',
            'nv_pairs': {'BGP_AUTH_KEY': 'env_var_BGP_KEY', 'DROP': OMIT_PLACEHOLDER},
            'list': ['env_var_BGP_KEY', {'x': 1}, 3],
        }
        original = json.dumps(data, sort_keys=True)
        sm = SecretManager()
        out = sm.prepare_and_resolve(data, context='dcnm_fabric')
        self.assertEqual(out['nv_pairs'], {'BGP_AUTH_KEY': 'Bgp-Secret-1'})
        self.assertEqual(out['list'], ['Bgp-Secret-1', {'x': 1}, 3])
        # Tokenized input is never changed.
        self.assertEqual(json.dumps(data, sort_keys=True), original)
        # The resolved secret is now masked on egress.
        self.assertEqual(sm.redact('err: Bgp-Secret-1'), 'err: ' + MASK)

    def test_prepare_and_resolve_unset_variable_names_context(self):
        with self.assertRaises(UnresolvedEnvVarError) as ctx:
            SecretManager().prepare_and_resolve({'k': 'env_var_NOT_SET_X'}, 'dcnm_policy')
        self.assertIn('dcnm_policy', str(ctx.exception))

    def test_resolve_value_passthrough(self):
        sm = SecretManager()
        self.assertEqual(sm.resolve_value(42), 42)
        self.assertEqual(sm.resolve_value('plain'), 'plain')
        self.assertIsNone(sm._get_regex())

    def test_redact_masks_json_escaped_form(self):
        sm = SecretManager()
        sm.resolve_value('env_var_QUOTED')
        escaped = json.dumps({'k': 'q"uo\\te'})
        self.assertNotIn('uo', sm.redact(escaped))

    def test_redact_masks_sensitive_keys_but_not_tokens_or_dict_keys(self):
        sm = SecretManager()
        out = sm.redact({
            'BGP_AUTH_KEY_PREV': 'from-controller',
            'BGP_PASSWORD': 'env_var_BGP_KEY',
            'other': {'pimKeys': 'x'},
            'Bgp-Secret-1': 'key text',
        })
        self.assertEqual(out['BGP_AUTH_KEY_PREV'], MASK)
        self.assertEqual(out['BGP_PASSWORD'], 'env_var_BGP_KEY')
        self.assertEqual(out['other']['pimKeys'], MASK)
        self.assertIn('Bgp-Secret-1', out)

    def test_short_values_masked_only_under_known_keys(self):
        sm = SecretManager()
        sm.resolve_value('env_var_SHORT')
        out = sm.redact({'vlan': 'ab', 'msg': 'ab', 'BGP_AUTH_KEY': 'ab'})
        self.assertEqual(out, {'vlan': 'ab', 'msg': 'ab', 'BGP_AUTH_KEY': MASK})

    def test_register_env_tokens_in_only_registers_referenced_values(self):
        sm = SecretManager()
        sm.register_env_tokens_in({'a': ['x env_var_BGP_KEY'], 'b': 7})
        self.assertEqual(sm.redact('Bgp-Secret-1 q"uo\\te'), MASK + ' q"uo\\te')

    def test_register_sensitive_nvpairs_from_controller_echo(self):
        sm = SecretManager()
        sm.register_sensitive_nvpairs({'nvPairs': {'BGP_AUTH_KEY': 'Child-Key-9', 'BGP_AS': '65001'}})
        self.assertEqual(sm.redact('show Child-Key-9 65001'), 'show ' + MASK + ' 65001')

    def test_redact_returns_copy(self):
        sm = SecretManager()
        sm.register('Secret-Value')
        data = {'msg': ['Secret-Value']}
        sm.redact(data)
        self.assertEqual(data, {'msg': ['Secret-Value']})


class TestSecretMatcher(unittest.TestCase):

    def test_longest_secret_wins_over_prefix(self):
        rx = _build_secret_matcher({'abcd', 'abcdefgh', 'abxy'})
        self.assertEqual(rx.sub('*', 'abcdefgh abcd abxy abc'), '* * * abc')

    def test_regex_metacharacters_are_literal(self):
        rx = _build_secret_matcher({'a.b*c', '(x|y)'})
        self.assertEqual(rx.sub('*', 'a.b*c axbc (x|y) x'), '* axbc * x')

    def test_very_long_secret_uses_plain_alternative(self):
        long_secret = 'L' * 300
        rx = _build_secret_matcher({long_secret, 'LLLL'})
        self.assertEqual(rx.sub('*', long_secret + ' LLLL'), '* *')


if __name__ == '__main__':
    unittest.main()
