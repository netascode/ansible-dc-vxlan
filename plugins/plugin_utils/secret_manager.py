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

"""
Secret Manager — Just-In-Time (JIT) env_var_ resolution and value masking
for DTC pipeline plugins.

How secrets are kept out of Ansible output:
  1. Data stays tokenized (``env_var_*``) inside ``resource_data``,
     ``set_fact`` facts, rendered files, and disk caches.
  2. NdfcModuleExecutor resolves tokens on a temporary copy right before each
     module/REST call (merged into the omit-placeholder walk).
  3. The create/remove action plugins return only a short summary per step
     (see dtc_action_base). ``redact()`` masks known secret values in that
     summary (error messages included) and, when ``debug_module_output`` is
     enabled, in the full module output.

Switch credentials are not resolved here: PipelineRunnerBase adds them right
before dcnm_inventory runs and registers them for masking.
"""

from __future__ import absolute_import, division, print_function

__metaclass__ = type

import json
import os
import re

from ansible.utils.display import Display

from ansible_collections.cisco.nac_dc_vxlan.plugins.action.common.prepare_plugins.prep_005_resolve_env_vars import (
    ENV_VAR_PATTERN,
    ENV_VAR_PREFIX,
    resolve_env_vars,
)

display = Display()

MASK = '********'
OMIT_PLACEHOLDER = '__omit_place_holder__'
MIN_VALUE_REDACT_LEN = 4

# Known NDFC fabric / policy nvPair keys that carry credentials echoed back
# by NDFC GET/PUT responses (including *_PREV keys whose values may not exist
# in the current host's environment variables, e.g. MSD child fabric GETs).
SENSITIVE_NVPAIR_KEYS = frozenset({
    'BFD_AUTH_KEY',
    'BFD_AUTH_KEY_PREV',
    'BGP_AUTH_KEY',
    'BGP_AUTH_KEY_PREV',
    'BGP_PASSWORD',
    'BGP_PASSWORD_PREV',
    'CLOUDSEC_KEY_STRING',
    'CLOUDSEC_KEY_STRING_PREV',
    'DCI_MACSEC_FALLBACK_KEY_STRING',
    'DCI_MACSEC_FALLBACK_KEY_STRING_PREV',
    'DCI_MACSEC_KEY_STRING',
    'DCI_MACSEC_KEY_STRING_PREV',
    'ISIS_AUTH_KEY',
    'ISIS_AUTH_KEY_PREV',
    'MACSEC_FALLBACK_KEY_STRING',
    'MACSEC_FALLBACK_KEY_STRING_PREV',
    'MACSEC_KEY_STRING',
    'MACSEC_KEY_STRING_PREV',
    'MS_IFC_BGP_PASSWORD',
    'MS_IFC_BGP_PASSWORD_PREV',
    'OSPF_AUTH_KEY',
    'OSPF_AUTH_KEY_PREV',
    'PIM_HELLO_AUTH_KEY',
    'PIM_HELLO_AUTH_KEY_PREV',
    'bgpPassword',
    'bgp_password',
    'designerPassword',
    'ntpAuthKey',
    'pimKeys',
})

# Secrets longer than this are matched as plain alternatives instead of being
# added to the prefix tree (keeps the tree's regex nesting shallow).
_TREE_MAX_SECRET_LEN = 256


def _build_secret_matcher(secrets):
    """
    Compile one regex that matches any of ``secrets``, preferring the longest.

    A flat ``s1|s2|...`` alternation makes the regex engine try every secret at
    every character position, so its cost grows with the number of secrets
    (about 1.7 ms per 1.5 KB string with 500 secrets). Factoring the secrets
    into a prefix tree, e.g. ``ab(?:c|d)`` for ``abc`` and ``abd``, means each
    position is checked against at most one character per tree level, which
    keeps the cost almost flat as the list grows (about 0.18 ms at 500 secrets).
    """
    tree = {}
    long_secrets = []
    for secret in secrets:
        if len(secret) > _TREE_MAX_SECRET_LEN:
            long_secrets.append(secret)
            continue
        node = tree
        for char in secret:
            node = node.setdefault(char, {})
        node[''] = None  # a secret ends here

    def emit(node):
        branches = [re.escape(char) + emit(child) for char, child in sorted(node.items()) if char]
        if not branches:
            return ''
        body = branches[0] if len(branches) == 1 else '(?:' + '|'.join(branches) + ')'
        if '' in node:
            # A shorter secret ends here: the optional (greedy) group tries the
            # longer secret first, so a secret is never half-masked.
            return '(?:' + body + ')?'
        return body

    # Long secrets first, so a shorter secret that is their prefix cannot win.
    parts = [re.escape(s) for s in sorted(long_secrets, key=len, reverse=True)]
    if tree:
        parts.append(emit(tree))
    return re.compile('|'.join(parts))


class SecretManager:
    """
    Per-action-run JIT secret resolver and value-based egress redactor.
    """

    def __init__(self):
        self._secrets = set()
        self._short_secret_warned = False
        self._rx = None
        self._dirty = False

    # ══════════════════════════════════════════════════════════════════════════
    # Registration
    # ══════════════════════════════════════════════════════════════════════════

    def register(self, value):
        """
        Register a resolved or controller-echoed secret value for redaction.

        Values shorter than ``MIN_VALUE_REDACT_LEN`` are not masked by value
        (that would corrupt unrelated fields such as VLAN IDs or booleans); they
        are only masked under known NDFC secret keys. The default summary output
        does not carry module data, so this matters only in debug mode.
        """
        if not isinstance(value, str) or not value or value == MASK:
            return

        if len(value) < MIN_VALUE_REDACT_LEN:
            if not self._short_secret_warned:
                self._short_secret_warned = True
                display.warning(
                    f"A secret value shorter than {MIN_VALUE_REDACT_LEN} characters "
                    "cannot be masked by value; it is masked only under known NDFC "
                    "secret keys. Keep nac_debug_module_output disabled outside labs."
                )
            return

        added = False
        if value not in self._secrets:
            self._secrets.add(value)
            added = True

        # Also register JSON-escaped form so secrets containing quotes,
        # backslashes, or newlines inside JSON strings (e.g. prep_006 nvPairs
        # or dcnm_rest json_data) are caught in both raw and escaped forms.
        escaped = json.dumps(value)[1:-1]
        if escaped != value and len(escaped) >= MIN_VALUE_REDACT_LEN and escaped not in self._secrets:
            self._secrets.add(escaped)
            added = True

        if added:
            self._dirty = True

    def register_env_tokens_in(self, data):
        """
        Register the value of every ``env_var_*`` token referenced in ``data``
        (e.g. the data model). Used where nothing was resolved in this run but
        output may still echo those secrets (deploy failure history). Unlike
        a scan of the whole environment, unrelated env values are not masked.
        """
        if isinstance(data, str):
            for token in ENV_VAR_PATTERN.findall(data):
                self.register(os.getenv(token))
        elif isinstance(data, dict):
            for value in data.values():
                self.register_env_tokens_in(value)
        elif isinstance(data, list):
            for item in data:
                self.register_env_tokens_in(item)

    def register_sensitive_nvpairs(self, obj):
        """
        Walk a small fabric response or child-fabric attributes dict and
        register any non-empty value stored under ``SENSITIVE_NVPAIR_KEYS``.

        Catches NDFC echoes whose values were not resolved from env vars on the
        current host (e.g. MSD/MCFG child fabric ``BGP_AUTH_KEY`` or fabric PUT
        ``*_PREV`` keys).
        """
        if isinstance(obj, dict):
            for key, value in obj.items():
                if key in SENSITIVE_NVPAIR_KEYS and isinstance(value, str):
                    if value and not value.startswith(ENV_VAR_PREFIX) and value != MASK:
                        self.register(value)
                elif isinstance(value, (dict, list)):
                    self.register_sensitive_nvpairs(value)
        elif isinstance(obj, list):
            for item in obj:
                if isinstance(item, (dict, list)):
                    self.register_sensitive_nvpairs(item)

    # ══════════════════════════════════════════════════════════════════════════
    # JIT Resolution
    # ══════════════════════════════════════════════════════════════════════════

    def resolve_value(self, value, path=''):
        """
        Resolve ``env_var_*`` tokens in a single scalar string and register
        every resolved secret value for egress masking.
        """
        if not isinstance(value, str) or ENV_VAR_PREFIX not in value:
            return value
        resolved, secrets = resolve_env_vars(value, path)
        for secret in secrets:
            self.register(secret)
        return resolved

    def prepare_and_resolve(self, data, context=''):
        """
        Single-pass preparation for module invocation: strips
        ``__omit_place_holder__`` dict entries AND resolves ``env_var_*``
        tokens just in time.

        Returns a freshly built structure, so modules and action plugins can
        never change the tokenized ``resource_data``. ``context`` (e.g. the
        module name) is used only in the error for an unset variable; validate
        has already reported the data-model path of every token.
        """
        env_prefix = ENV_VAR_PREFIX
        omit = OMIT_PLACEHOLDER
        resolve_val = self.resolve_value

        def _walk(obj):
            if isinstance(obj, dict):
                cleaned = {}
                for key, value in obj.items():
                    if isinstance(value, str):
                        if omit in value:
                            continue
                        cleaned[key] = resolve_val(value, context) if env_prefix in value else value
                    elif isinstance(value, (dict, list)):
                        cleaned[key] = _walk(value)
                    else:
                        cleaned[key] = value
                return cleaned
            if isinstance(obj, list):
                return [
                    (resolve_val(item, context) if env_prefix in item else item)
                    if isinstance(item, str)
                    else (_walk(item) if isinstance(item, (dict, list)) else item)
                    for item in obj
                ]
            if isinstance(obj, str) and env_prefix in obj:
                return resolve_val(obj, context)
            return obj

        return _walk(data)

    # ══════════════════════════════════════════════════════════════════════════
    # Egress Redaction
    # ══════════════════════════════════════════════════════════════════════════

    def _get_regex(self):
        """Compile (once per change of the secret list) the secret matcher."""
        if not self._secrets:
            return None
        if self._dirty or self._rx is None:
            self._rx = _build_secret_matcher(self._secrets)
            self._dirty = False
        return self._rx

    def redact(self, obj):
        """
        Return a copy of ``obj`` with every registered secret value replaced by
        ``MASK``, and every value stored under a known NDFC secret key masked.

        Used on what the action plugins return to Ansible: the short summary
        by default, the full module output in debug mode. Dict keys are never
        changed. One regex scan per string, using the prefix-tree matcher.
        """
        rx = self._get_regex()
        sensitive_keys = SENSITIVE_NVPAIR_KEYS
        env_prefix = ENV_VAR_PREFIX
        mask = MASK

        def _redact(node):
            if isinstance(node, str):
                return rx.sub(mask, node) if rx is not None and rx.search(node) else node
            if isinstance(node, dict):
                return {
                    key: (
                        mask
                        if key in sensitive_keys and isinstance(val, str) and val
                        and not val.startswith(env_prefix)
                        else _redact(val)
                    )
                    for key, val in node.items()
                }
            if isinstance(node, list):
                return [_redact(item) for item in node]
            return node

        return _redact(obj)
