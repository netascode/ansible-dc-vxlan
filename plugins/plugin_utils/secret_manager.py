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
Secret Manager — Just-In-Time (JIT) secret resolution and value masking
for DTC pipeline plugins.

How secrets are kept out of Ansible output:
  1. Data stays tokenized (``env_var_*`` and ``__nac_cred__:*``) inside
     ``resource_data``, ``set_fact`` facts, rendered files, and disk caches.
  2. Tokens are resolved on a temporary copy right before each module/REST
     call (merged into the omit-placeholder walk).
  3. The create/remove action plugins return only a short summary per step
     (see dtc_action_base). ``redact()`` masks known secret values in that
     summary (error messages included) and, when ``debug_module_output`` is
     enabled, in the full module output.
"""

from __future__ import absolute_import, division, print_function

__metaclass__ = type

import json
import os
import re
from collections.abc import Mapping

from ansible.utils.display import Display

from ansible_collections.cisco.nac_dc_vxlan.plugins.action.common.prepare_plugins.prep_005_resolve_env_vars import (
    ENV_VAR_PREFIX,
    resolve_env_vars_in_value_pure,
)

display = Display()

MASK = '********'
OMIT_PLACEHOLDER = '__omit_place_holder__'
CRED_TOKEN_PREFIX = '__nac_cred__:'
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

    def __init__(self, task_vars=None, data_model=None, templar=None, scan_environment=False):
        self._task_vars = task_vars or {}
        self._data_model = data_model or {}
        self._templar = templar
        self._secrets = set()
        self._short_secret_seen = False
        self._short_secret_warned = False
        self._rx = None
        self._dirty = False
        self._switch_cred_index = None
        if scan_environment:
            self._register_env_var_secrets()

    def _register_env_var_secrets(self):
        """
        Register every ``env_var_*`` value present in the process environment.

        Only used when full module output is requested (debug mode). The full
        output can contain secrets this host never resolved itself, e.g. a child
        fabric's ``AAA_SERVER_CONF`` echoed to the parent MSD/MCFG host by
        ``_prepare_msite_data``. In the default summary mode that data is not
        returned, so the scan (and the larger list of values to match) is skipped.
        """
        for env_key, env_val in os.environ.items():
            if env_key.startswith(ENV_VAR_PREFIX) and env_val:
                self.register(env_val)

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
            self._short_secret_seen = True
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

    def _build_switch_cred_index(self):
        """Lazily index per-switch credentials from data_model by management IP."""
        index = {}
        switches = (
            self._data_model.get('vxlan', {})
            .get('topology', {})
            .get('switches', [])
        )
        for sw in switches or []:
            mgmt = sw.get('management') or {}
            poap = sw.get('poap') or {}
            entry = {
                'username': mgmt.get('username', ''),
                'password': mgmt.get('password', ''),
                'discovery_username': poap.get('discovery_username', ''),
                'discovery_password': poap.get('discovery_password', ''),
            }
            for ip_key in ('management_ipv4_address', 'management_ipv6_address'):
                ip_val = mgmt.get(ip_key)
                if ip_val:
                    index[ip_val] = entry
        self._switch_cred_index = index
        return index

    def _resolve_cred_token(self, token):
        """
        Resolve a ``__nac_cred__:*`` placeholder emitted by ``get_credentials``
        when running in JIT mode (``resolve_credentials=False``).

        Supported formats:
          - ``__nac_cred__:hostvar:<var_name>``
          - ``__nac_cred__:switch:<field>:<seed_ip>``
        """
        spec = token[len(CRED_TOKEN_PREFIX):]
        parts = spec.split(':', 2)
        kind = parts[0]

        if kind == 'hostvar' and len(parts) == 2:
            var_name = parts[1]
            resolved = self._lookup_hostvar(var_name)
            if ENV_VAR_PREFIX in resolved:
                resolved = self.resolve_value(resolved, path=var_name)
            else:
                self.register(resolved)
            return resolved

        if kind == 'switch' and len(parts) == 3:
            field, seed_ip = parts[1], parts[2]
            index = (
                self._switch_cred_index
                if self._switch_cred_index is not None
                else self._build_switch_cred_index()
            )
            resolved = index.get(seed_ip, {}).get(field, '')
            if isinstance(resolved, str) and ENV_VAR_PREFIX in resolved:
                resolved = self.resolve_value(resolved, path=f"{seed_ip}.{field}")
            else:
                self.register(resolved)
            return resolved

        return token

    def _lookup_hostvar(self, var_name):
        """
        Read a host variable the same way ``get_credentials`` reads it.

        ``task_vars['hostvars']`` is Ansible's HostVars mapping (not a dict).
        Reading through it renders Jinja expressions such as env lookups and
        decrypts vault values. The raw ``task_vars`` value is only a fallback,
        templated here if it still holds a Jinja expression.
        """
        host_name = self._task_vars.get('inventory_hostname', '')
        hostvars = self._task_vars.get('hostvars')
        value = ''
        if isinstance(hostvars, Mapping):
            try:
                value = hostvars[host_name].get(var_name, '')
            except (KeyError, TypeError, AttributeError):
                value = ''
        if value in ('', None):
            value = self._task_vars.get(var_name, '')
            if isinstance(value, str) and '{{' in value and self._templar is not None:
                value = self._templar.template(value)
        if value is None:
            return ''
        if not isinstance(value, str):
            # e.g. a vault-encrypted value: str() returns the decrypted text
            value = str(value)
        return value

    def resolve_value(self, value, path=''):
        """
        Resolve ``env_var_*`` or ``__nac_cred__:*`` in a single scalar string
        and register every resolved secret value for egress redaction.
        """
        if not isinstance(value, str):
            return value

        if value.startswith(CRED_TOKEN_PREFIX):
            return self._resolve_cred_token(value)

        if ENV_VAR_PREFIX not in value:
            return value

        resolved, _count, secrets = resolve_env_vars_in_value_pure(value, path)
        for secret in secrets:
            self.register(secret)
        return resolved

    def prepare_and_resolve(self, data, strip_omit=True, path=''):
        """
        Single-pass preparation for module invocation: strips
        ``__omit_place_holder__`` entries (when ``strip_omit=True``) AND
        resolves ``env_var_*`` / ``__nac_cred__:*`` tokens just in time.

        Returns a freshly constructed structure so downstream modules/action
        plugins can never mutate the tokenized ``resource_data`` in memory.
        """
        env_prefix = ENV_VAR_PREFIX
        cred_prefix = CRED_TOKEN_PREFIX
        omit = OMIT_PLACEHOLDER
        resolve_val = self.resolve_value

        def _walk(obj, cur_path):
            if isinstance(obj, dict):
                cleaned = {}
                for key, value in obj.items():
                    if isinstance(value, str):
                        if strip_omit and omit in value:
                            continue
                        if env_prefix in value or value.startswith(cred_prefix):
                            next_path = f"{cur_path}.{key}" if cur_path else str(key)
                            cleaned[key] = resolve_val(value, next_path)
                        else:
                            cleaned[key] = value
                    elif isinstance(value, (dict, list)):
                        next_path = f"{cur_path}.{key}" if cur_path else str(key)
                        cleaned[key] = _walk(value, next_path)
                    else:
                        cleaned[key] = value
                return cleaned

            if isinstance(obj, list):
                out = []
                for idx, item in enumerate(obj):
                    if isinstance(item, str):
                        if env_prefix in item or item.startswith(cred_prefix):
                            out.append(resolve_val(item, f"{cur_path}[{idx}]"))
                        else:
                            out.append(item)
                    elif isinstance(item, (dict, list)):
                        out.append(_walk(item, f"{cur_path}[{idx}]"))
                    else:
                        out.append(item)
                return out

            if isinstance(obj, str):
                if env_prefix in obj or obj.startswith(cred_prefix):
                    return resolve_val(obj, cur_path)
            return obj

        return _walk(data, path)

    # ══════════════════════════════════════════════════════════════════════════
    # Egress Redaction (Copy-on-Write, Single Compiled Regex)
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
        Return ``obj`` with every registered secret value replaced by ``MASK``,
        and every value stored under a known NDFC secret key masked.

        Used on what the action plugins return to Ansible: the short summary
        by default, the full module output in debug mode.

          - Returns ``obj`` untouched when no secret was resolved or observed.
          - Copy-on-write: subtrees without matches are returned as-is.
          - One regex scan per string (dict keys included).
        """
        if not self._secrets and not self._short_secret_seen:
            return obj

        rx = self._get_regex()
        sensitive_keys = SENSITIVE_NVPAIR_KEYS
        env_prefix = ENV_VAR_PREFIX
        mask = MASK

        def _redact(node):
            if isinstance(node, str):
                if rx is not None and rx.search(node):
                    return rx.sub(mask, node)
                return node

            if isinstance(node, dict):
                changed = False
                new_dict = None
                for key, val in node.items():
                    new_key = key
                    if rx is not None and isinstance(key, str) and rx.search(key):
                        new_key = rx.sub(mask, key)

                    if (
                        key in sensitive_keys
                        and isinstance(val, str)
                        and val
                        and not val.startswith(env_prefix)
                        and val != mask
                    ):
                        new_val = mask
                    else:
                        new_val = _redact(val)

                    if new_key is not key or new_val is not val:
                        if not changed:
                            changed = True
                            new_dict = {}
                            for prev_k, prev_v in node.items():
                                if prev_k == key:
                                    break
                                new_dict[prev_k] = prev_v
                        new_dict[new_key] = new_val
                    elif changed:
                        new_dict[new_key] = new_val

                return new_dict if changed else node

            if isinstance(node, list):
                changed = False
                new_list = None
                for idx, item in enumerate(node):
                    new_item = _redact(item)
                    if new_item is not item:
                        if not changed:
                            changed = True
                            new_list = list(node[:idx])
                        new_list.append(new_item)
                    elif changed:
                        new_list.append(new_item)
                return new_list if changed else node

            return node

        return _redact(obj)
