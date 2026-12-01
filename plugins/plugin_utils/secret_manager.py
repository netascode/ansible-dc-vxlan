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
Secret Manager — Just-In-Time (JIT) secret resolution and zero-overhead
egress redaction for DTC pipeline plugins.

Invariants:
  1. Data remains tokenized (``env_var_*`` and ``__nac_cred__:*``) inside
     ``resource_data``, ``set_fact`` facts, rendered files, and disk caches.
  2. Secrets are resolved transiently right before module/REST invocation
     (merged into the omit-placeholder walk so zero extra traversals occur).
  3. Every object returned to Ansible (results, msite_data, errors, exceptions)
     is redacted by value in a single copy-on-write compiled regex pass, with
     an O(1) fast-path skip when no secrets were resolved or observed.
"""

from __future__ import absolute_import, division, print_function

__metaclass__ = type

import json
import os
import re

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


class SecretManager:
    """
    Per-action-run JIT secret resolver and value-based egress redactor.
    """

    def __init__(self, task_vars=None, data_model=None):
        self._task_vars = task_vars or {}
        self._data_model = data_model or {}
        self._secrets = set()
        self._has_short_secret = False
        self._short_secret_warned = False
        self._rx = None
        self._dirty = False
        self._switch_cred_index = None
        self._register_env_var_secrets()

    def _register_env_var_secrets(self):
        """
        Pre-register all ``env_var_*`` values present in the process environment.

        Cost: O(#env vars) (~5 microseconds) once per action run.
        Why: Ensures secrets referenced by a child fabric (e.g. embedded in a
        child fabric's ``AAA_SERVER_CONF`` or freeform blocks) are still
        redacted when echoed back to a parent MSD/MCFG host via
        ``_prepare_msite_data``, even though the parent host never directly
        resolved that token. Leaves ``_secrets`` empty (preserving the O(1)
        redaction fast path) when no ``env_var_*`` variables are exported.
        """
        for env_key, env_val in os.environ.items():
            if env_key.startswith(ENV_VAR_PREFIX) and env_val:
                self.register(env_val)

    @property
    def has_secrets(self):
        return bool(self._secrets or self._has_short_secret)

    # ══════════════════════════════════════════════════════════════════════════
    # Registration
    # ══════════════════════════════════════════════════════════════════════════

    def register(self, value):
        """
        Register a resolved or controller-echoed secret value for redaction.

        Values shorter than ``MIN_VALUE_REDACT_LEN`` are not added as global
        substring needles (to avoid corrupting unrelated fields such as VLAN IDs
        or booleans); instead they set ``_has_short_secret`` so ``invocation``
        and known sensitive keys are masked by key.
        """
        if not isinstance(value, str) or not value or value == MASK:
            return

        if len(value) < MIN_VALUE_REDACT_LEN:
            self._has_short_secret = True
            if not self._short_secret_warned:
                self._short_secret_warned = True
                display.warning(
                    f"Resolved secret shorter than {MIN_VALUE_REDACT_LEN} characters; "
                    "value-based redaction skipped to avoid corrupting output, "
                    "falling back to key/invocation redaction."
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
            host_name = self._task_vars.get('inventory_hostname', '')
            hostvars = self._task_vars.get('hostvars', {})
            host_entry = hostvars.get(host_name, {}) if isinstance(hostvars, dict) else {}
            resolved = host_entry.get(var_name, '')
            if resolved == '':
                resolved = self._task_vars.get(var_name, '')
            if isinstance(resolved, str) and ENV_VAR_PREFIX in resolved:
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
        """Lazily compile a single longest-first alternation regex."""
        if not self._secrets:
            return None
        if self._dirty or self._rx is None:
            # Longest-first prevents a shorter secret from partially masking a
            # longer secret that contains it as a substring.
            ordered = sorted(self._secrets, key=len, reverse=True)
            self._rx = re.compile('|'.join(re.escape(s) for s in ordered))
            self._dirty = False
        return self._rx

    def scrub_text(self, text):
        """Scrub all registered secrets from a plain text string (e.g. msg/error)."""
        if not isinstance(text, str) or not self._secrets:
            return text
        rx = self._get_regex()
        if rx is None or not rx.search(text):
            return text
        return rx.sub(MASK, text)

    def redact(self, obj):
        """
        Recursively redact all registered secret values (and sensitive NDFC
        nvPair keys) from an egress object before returning to Ansible.

        Performance:
          - O(1) instant return when no secrets were resolved or observed.
          - Copy-on-write: subtrees without matches are returned by identity
            with zero allocations.
          - Single C-level regex scan per string leaf.
        """
        # Also check if any key in SENSITIVE_NVPAIR_KEYS was seen so even short
        # NDFC-echoed nvPairs are redacted in place.
        if not self._secrets and not self._has_short_secret:
            return obj

        rx = self._get_regex()
        has_short = self._has_short_secret
        sensitive_keys = SENSITIVE_NVPAIR_KEYS
        env_prefix = ENV_VAR_PREFIX
        mask = MASK

        def _redact(node):
            if isinstance(node, str):
                if rx is not None and rx.search(node):
                    return rx.sub(mask, node)
                return node

            if isinstance(node, bytes):
                if rx is None:
                    return node
                decoded = node.decode('utf-8', errors='surrogateescape')
                if rx.search(decoded):
                    return rx.sub(mask, decoded).encode('utf-8', errors='surrogateescape')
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
                    elif (
                        has_short
                        and key == 'invocation'
                        and isinstance(val, dict)
                        and 'module_args' in val
                    ):
                        new_val = dict(val)
                        new_val['module_args'] = '<redacted: short secret present>'
                        new_val = _redact(new_val)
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

            if isinstance(node, tuple):
                changed = False
                new_items = []
                for item in node:
                    new_item = _redact(item)
                    if new_item is not item:
                        changed = True
                    new_items.append(new_item)
                return tuple(new_items) if changed else node

            return node

        return _redact(obj)
