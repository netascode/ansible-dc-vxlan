# Copyright (c) 2024 Cisco Systems, Inc. and its affiliates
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

"""Readable schema errors for a list item that must match one of several includes (yamale any(include(...), ...)).

yamale reports the errors of every alternative, so one bad interface produces the errors of all the interface types.
The item `mode` selects the alternative: only the errors of that alternative are kept.
"""

from __future__ import absolute_import, division, print_function

__metaclass__ = type

import re

DISCRIMINATOR = 'mode'
# an alternative that failed on the discriminator: "<item path>.mode: 'routed' not in ('access',)" or "...Required field missing"
_ON_DISCRIMINATOR = re.compile(r"^(?P<prefix>Syntax error '[^']*': )?(?P<item>.+?)\." + DISCRIMINATOR + r": (?:.* not in \(|Required field missing)")
_TOKEN = re.compile(r"\[[^\]]+\]|[^.\[\]]+")


def _resolve(data, path):
    node = data
    for token in _TOKEN.findall(path):
        if token.startswith('['):
            key, value = token[1:-1].partition('=')[::2]
            node = next((i for i in node if isinstance(i, dict) and str(i.get(key)) == value), None) if isinstance(node, list) else None
        elif isinstance(node, list) and token.isdigit():
            node = node[int(token)] if int(token) < len(node) else None
        elif isinstance(node, dict):
            node = node.get(token)
        else:
            return None
        if node is None:
            return None
    return node


def _alternatives(schema):
    # includes that have an enum discriminator, with the values they accept
    result = {}
    for name, include in getattr(schema, 'includes', {}).items():
        validator = getattr(include, '_schema', {}).get(DISCRIMINATOR)
        values = getattr(validator, 'args', None)
        if validator is not None and type(validator).__name__ == 'Enum' and values:
            result[name] = [str(v) for v in values]
    return result


def refine_errors(errors, data, schema, strict=True):
    """Replace the errors of the non matching alternatives by those of the alternative selected by the item mode."""
    alternatives = _alternatives(schema)
    items = {}
    for error in errors:
        match = _ON_DISCRIMINATOR.match(error)
        if match:
            items[(match.group('prefix') or '', match.group('item'))] = None
    if not items or not alternatives:
        return errors
    refined = {}
    for (prefix, item_path) in items:
        item = _resolve(data, item_path)
        if not isinstance(item, dict):
            continue
        mode = item.get(DISCRIMINATOR)
        candidates = [name for name, values in alternatives.items() if str(mode) in values]
        label = "{0}{1}".format(prefix, item_path)
        shown = label + (" [{0}]".format(item["name"]) if item.get("name") else "")
        if mode is None or not candidates:
            allowed = sorted({value for values in alternatives.values() for value in values})
            problem = "mode is required" if mode is None else "mode '{0}' is not valid".format(mode)
            refined[(prefix, item_path)] = ["{0}: {1}; expected one of: {2}".format(shown, problem, ', '.join(allowed))]
            continue
        results = {name: schema.includes[name].validate(item, item_path, strict).errors for name in candidates}
        fewest = min(len(found) for found in results.values())
        lines = []
        for name, found in results.items():
            if len(found) == fewest:
                suffix = " (mode '{0}'{1})".format(mode, ", {0}".format(name.replace('topology_switch_', '')) if len(candidates) > 1 else '')
                lines += ["{0}{1}: {2}".format(shown, suffix, line) for line in found]
        refined[(prefix, item_path)] = lines or [error for error in errors if error.startswith(label + '.')]
    output, done = [], set()
    for error in errors:
        owner = next(((p, i) for (p, i) in refined if error.startswith("{0}{1}.".format(p, i))), None)
        if owner is None:
            output.append(error)
        elif owner not in done:
            done.add(owner)
            output += refined[owner]
    return output
