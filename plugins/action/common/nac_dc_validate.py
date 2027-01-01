# Copyright (c) 2025 Cisco Systems, Inc. and its affiliates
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

from __future__ import absolute_import, division, print_function


__metaclass__ = type

from ansible.utils.display import Display
from ansible.plugins.action import ActionBase
from ansible.errors import AnsibleError

try:
    from nac_yaml.yaml import load_yaml_files
except ImportError as imp_yaml_exc:
    NAC_YAML_IMPORT_ERROR = imp_yaml_exc
else:
    NAC_YAML_IMPORT_ERROR = None


import re
import yaml
from io import BytesIO
from pathlib import Path


def _raise_walk_error(error):
    raise error


def _expand_model_files(paths):
    files = []

    for input_path in paths:
        path = Path(input_path)

        if path.is_file():
            files.append(path)
            continue

        if not path.is_dir():
            raise AnsibleError(f"Model input path does not exist: {path}")

        for directory, _subdirectories, filenames in os.walk(
            path,
            onerror=_raise_walk_error,
        ):
            for filename in filenames:
                file_path = Path(directory, filename)
                if file_path.suffix in (".yaml", ".yml"):
                    files.append(file_path)

    return files


class ModelFileError(ValueError):
    pass


def _invalid_root_kind(path):
    # Read only the first YAML events: nac-yaml >= 2.1 skips a file whose root is not a mapping with a warning
    try:
        with open(path, 'rb') as stream:
            for event in yaml.parse(stream):
                if isinstance(event, (yaml.StreamStartEvent, yaml.DocumentStartEvent)):
                    continue
                if isinstance(event, yaml.MappingStartEvent):
                    return 'set' if event.tag == 'tag:yaml.org,2002:set' else None
                if isinstance(event, yaml.SequenceStartEvent):
                    # !!omap is an ordered mapping written as a sequence of pairs
                    return None if event.tag == 'tag:yaml.org,2002:omap' else 'list'
                if isinstance(event, yaml.ScalarEvent):
                    # only a plain (unquoted) null is an empty document; "null" is a string
                    plain_null = event.style is None and event.value in ('', '~', 'null', 'Null', 'NULL')
                    return None if plain_null and event.tag in (None, 'tag:yaml.org,2002:null') else 'scalar'
                return 'alias' if isinstance(event, yaml.AliasEvent) else None
    except (yaml.YAMLError, UnicodeDecodeError, OSError):
        return None
    return None


def _has_merge_key(path):
    # A merge key can be written as <<, as an escaped "\u003c\u003c", or with the !!merge tag.
    # Cheap pre-filter on the raw bytes; the parser runs only on files that could contain one.
    try:
        with open(path, 'rb') as stream:
            data = stream.read()
    except OSError:
        return False
    if b'<<' not in data and b'merge' not in data and b'\\' not in data:
        return False
    try:
        for event in yaml.parse(BytesIO(data)):
            if isinstance(event, yaml.ScalarEvent) and (event.value == '<<' or event.tag == 'tag:yaml.org,2002:merge'):
                return True
    except yaml.YAMLError:
        return True  # let the strict loader report the file
    return False


def _check_model_files(model_files):
    for model_file in model_files:
        kind = _invalid_root_kind(model_file)
        if kind:
            raise ModelFileError(["Model file root is a {0}, not a mapping: '{1}'.".format(kind, model_file),
                                  "Model file not loaded: '{0}'.".format(model_file)])
        # The C parser accepts a repeated key next to a merge: reload such a file with the strict default parser
        if _has_merge_key(model_file):
            try:
                load_yaml_files([model_file])
            except Exception as file_error:
                raise ModelFileError(_file_error_lines(model_file, file_error)) from file_error


def _load_model_files(paths):
    model_files = _expand_model_files(paths)
    _check_model_files(model_files)
    try:
        return load_yaml_files(model_files, typ="safe")
    except TypeError:
        return load_yaml_files(model_files)


def _file_error_lines(model_file, file_error):
    problem = getattr(file_error, "problem", None) or str(file_error).splitlines()[0]
    if "duplicate key" in problem.lower():
        match = re.search(r"duplicate key ['\"]([^'\"]+)['\"]", problem, re.IGNORECASE)
        key = match.group(1) if match else "unknown"
        context_mark = getattr(file_error, "context_mark", None)
        problem_mark = getattr(file_error, "problem_mark", None)
        first_line = getattr(context_mark, "line", -1) + 1
        duplicate_line = getattr(problem_mark, "line", -1) + 1
        return [
            "Duplicate YAML key '{0}' in '{1}' (line {2}; first occurrence line {3}).".format(
                key, model_file, duplicate_line, first_line
            ),
            "Model file not loaded: '{0}'.".format(model_file),
        ]
    return [
        "YAML loading failed for '{0}': {1}".format(model_file, problem),
        "Model file not loaded: '{0}'.".format(model_file),
    ]


def _describe_model_load_error(paths, original_error):
    if isinstance(original_error, ModelFileError):
        return list(original_error.args[0])
    for model_file in _expand_model_files(paths):
        try:
            try:
                load_yaml_files([model_file], typ="safe")
            except TypeError:
                load_yaml_files([model_file])
        except Exception as file_error:
            return _file_error_lines(model_file, file_error)

    return [
        "Model files could not be loaded.",
        "Loader detail: {0}".format(str(original_error).splitlines()[0]),
    ]


try:
    import nac_validate.validator
    import yamale
    from yamale import YamaleError
except ImportError as imp_val_exc:
    NAC_VALIDATE_IMPORT_ERROR = imp_val_exc
else:
    NAC_VALIDATE_IMPORT_ERROR = None

try:
    # nac-validate >= 2.0.0 raises ValidationError subclasses (each carrying .errors)
    # from validate_syntax()/validate_semantics() instead of populating validator.errors
    from nac_validate.exceptions import ValidationError as _NacValidationError
except ImportError:
    class _NacValidationError(Exception):
        pass

import os
from ansible_collections.cisco.nac_dc_vxlan.plugins.plugin_utils.helper_functions import data_model_key_check
from ansible_collections.cisco.nac_dc_vxlan.plugins.plugin_utils.registry_loader import RegistryLoader
from ansible_collections.cisco.nac_dc_vxlan.plugins.plugin_utils.schema_errors import refine_errors

display = Display()

_ValidatorBase = nac_validate.validator.Validator if NAC_VALIDATE_IMPORT_ERROR is None else object


def _semantic_error_lines(validation_exc):
    # nac-validate >= 2.0.0 keeps only the rule title in .errors; the offending elements are in .structured_results
    lines = []
    for result in getattr(validation_exc, 'structured_results', None) or []:
        if getattr(result, 'blocking', True):
            details = [item.get('message', str(item)) if isinstance(item, dict) else str(item) for item in result.errors]
            lines.append("Semantic error, rule {0}: {1} ({2})".format(result.rule_id, result.description, details))
    return lines or list(getattr(validation_exc, 'errors', None) or [str(validation_exc)])


def _without_data(results):
    # Ansible prints the whole result of a failed task, and the model can hold decrypted vault values
    results.pop('data', None)
    return results


class OptimizedValidator(_ValidatorBase):

    def validate_syntax(self, input_paths, strict=True):
        # When the merged data model is already loaded (self.data), validate the
        # schema once against it instead of reloading and schema-checking every
        # input file. The stock per-file path re-parses all YAML and dominates
        # validate runtime on large fabrics (~8s -> sub-second here).
        if self.data is not None and self.schema is not None:
            try:
                yamale.validate(self.schema, [(self.data, str(input_paths[0]))], strict=strict)
            except YamaleError as syntax_exc:
                for result in syntax_exc.results:
                    for error in result.errors:
                        self.errors.append(f"Syntax error '{result.data}': {error}")
            if self.errors:
                # Failure only: the stock per-file validation names the file at fault
                merged_errors, self.errors = self.errors, []
                merged_data, self.data = self.data, None
                try:
                    super().validate_syntax(input_paths, strict)
                except _NacValidationError:
                    pass
                finally:
                    self.data = merged_data
                if not self.errors:
                    self.errors = merged_errors
                self.errors = refine_errors(self.errors, self.data, self.schema, strict)
            return bool(self.errors)
        return super().validate_syntax(input_paths, strict)


class ActionModule(ActionBase):

    def run(self, tmp=None, task_vars=None):
        results = super(ActionModule, self).run(tmp, task_vars)
        results['failed'] = False
        results['msg'] = None

        if NAC_YAML_IMPORT_ERROR:
            raise AnsibleError('nac-yaml not found and must be installed. Please pip install nac-yaml.') from NAC_YAML_IMPORT_ERROR

        if NAC_VALIDATE_IMPORT_ERROR:
            raise AnsibleError('nac-validate not found and must be installed. Please pip install nac-validate.') from NAC_VALIDATE_IMPORT_ERROR

        schema = os.path.join(RegistryLoader.get_collection_path(), 'nac', 'schema.yaml')
        rules = self._task.args.get('rules')
        enhanced_rules = self._task.args.get('enhanced_rules')
        mdata = self._task.args.get('mdata')

        # The schema ships with the collection, so a missing file means a broken installation
        if not os.path.isfile(schema):
            results['failed'] = True
            results['msg'] = "The schema ({0}) does not appear to exist!".format(schema)
            return results

        # Generate a warning if the Rules are not provided
        if 'rules' in locals() and (rules == "" or not os.path.exists(rules)):
            display.warning("The rules directory ({0}) does not appear to exist! ".format(rules))
        if 'enhanced_rules' in locals() and (enhanced_rules == "" or not os.path.exists(enhanced_rules)):
            display.warning("The enhanced rules directory ({0}) does not appear to exist! ".format(enhanced_rules))
        # The rules directory is considered empty if it is an empty dir or only contains the .gitkeep file
        if os.path.exists(rules) and (not os.listdir(rules) or (len(os.listdir(rules)) == 1 and '.gitkeep' in os.listdir(rules))):
            display.warning("The rules directory ({0}) exists but is empty! ".format(rules))

        # Verify That Data Sources Exists
        if mdata and not os.path.exists(mdata):
            results['failed'] = True
            results['msg'] = "The data directory ({0}) for this fabric does not appear to exist!".format(mdata)
            return results
        if len(os.listdir(mdata)) == 0:
            results['failed'] = True
            results['msg'] = "The data directory ({0}) for this fabric is empty!".format(mdata)
            return results

        rules_list = []
        data_model_loaded = None
        if rules and task_vars['role_path'] in rules:
            # Load in-memory data model using iac-validate
            # Perform the load in this if block to avoid loading the data model multiple times when custom enhanced rules are provided
            try:
                results["data"] = _load_model_files([mdata])
            except Exception as exc:
                results["failed"] = True
                diagnostics = _describe_model_load_error([mdata], exc)
                for line in diagnostics:
                    display.error(line)
                results["msg"] = diagnostics
                return results
            data_model_loaded = results['data']

            # Introduce common directory to the rules list by default once vrf and network rules are updated
            parent_keys = ['vxlan', 'fabric']
            check = data_model_key_check(results['data'], parent_keys)
            if 'fabric' in check['keys_found'] and 'fabric' in check['keys_data']:
                if 'type' in results['data']['vxlan']['fabric']:
                    if results['data']['vxlan']['fabric']['type'] in ('VXLAN_EVPN'):
                        rules_list.append(f'{rules}common')
                        rules_list.append(f'{rules}ibgp_vxlan/')
                        rules_list.append(f'{rules}common_vxlan')
                    elif results['data']['vxlan']['fabric']['type'] in ('eBGP_VXLAN'):
                        rules_list.append(f'{rules}common')
                        rules_list.append(f'{rules}ebgp_vxlan/')
                        rules_list.append(f'{rules}common_vxlan')
                    elif results['data']['vxlan']['fabric']['type'] in ('MSD', 'MCFG'):
                        rules_list.append(f'{rules}multisite/')
                    elif results['data']['vxlan']['fabric']['type'] in ('ISN'):
                        rules_list.append(f'{rules}isn/')
                    elif results['data']['vxlan']['fabric']['type'] in ('External'):
                        rules_list.append(f'{rules}common')
                        rules_list.append(f'{rules}external/')
                    else:
                        results['failed'] = True
                        results['msg'] = f"vxlan.fabric.type {results['data']['vxlan']['fabric']['type']} is not a supported fabric type."
                else:
                    results['failed'] = True
                    results['msg'] = "vxlan.fabric.type is not defined in the data model."
            else:
                # This else block is to be removed after the deprecation of vxlan.global.fabric_type
                parent_keys = ['vxlan', 'global']
                check = data_model_key_check(results['data'], parent_keys)
                if 'global' in check['keys_found'] and 'global' in check['keys_data']:
                    if 'fabric_type' in results['data']['vxlan']['global']:
                        deprecated_msg = (
                            "Attempting to use vxlan.global.fabric_type due to vxlan.fabric.type not being found. "
                            "vxlan.global.fabric_type is being deprecated. Please use vxlan.fabric.type."
                        )
                        display.deprecated(msg=deprecated_msg, version='1.0.0', collection_name='cisco.nac_dc_vxlan')

                        if results['data']['vxlan']['global']['fabric_type'] in ('VXLAN_EVPN'):
                            rules_list.append(f'{rules}common')
                            rules_list.append(f'{rules}ibgp_vxlan/')
                            rules_list.append(f'{rules}common_vxlan')
                        elif results['data']['vxlan']['global']['fabric_type'] in ('MSD', 'MCFG'):
                            rules_list.append(f'{rules}multisite/')
                        elif results['data']['vxlan']['global']['fabric_type'] in ('ISN'):
                            rules_list.append(f'{rules}isn/')
                        elif results['data']['vxlan']['global']['fabric_type'] in ('External'):
                            rules_list.append(f'{rules}common')
                            rules_list.append(f'{rules}external/')
                        elif results['data']['vxlan']['global']['fabric_type'] in ('eBGP_VXLAN'):
                            results['failed'] = True
                            results['msg'] = f"Fabric type {results['data']['vxlan']['global']['fabric_type']} requires using vxlan.fabric.type."
                        else:
                            results['failed'] = True
                            results['msg'] = f"vxlan.fabric.type {results['data']['vxlan']['global']['fabric_type']} is not a supported fabric type."
                    else:
                        results['failed'] = True
                        results['msg'] = "vxlan.fabric.type is not defined in the data model."

        if enhanced_rules:
            # Else block to pickup custom enhanced rules provided by the user
            display.warning("Using enhanced rules from directory: {0}".format(enhanced_rules))
            rules_list.append(f'{enhanced_rules}')

        # Ensure the merged data model is loaded before validation so the schema
        # (syntax) check runs once against it rather than reloading every file.
        if rules_list and data_model_loaded is None:
            data_model_loaded = _load_model_files([mdata])
            results['data'] = data_model_loaded

        if rules_list:
            syntax_validator = OptimizedValidator(schema, rules_list[0])
            syntax_validator.data = data_model_loaded
            try:
                syntax_validator.validate_syntax([mdata])
                syntax_errors = list(syntax_validator.errors)
            except _NacValidationError as validation_exc:
                syntax_errors = list(getattr(validation_exc, 'errors', None) or [str(validation_exc)])

            if syntax_errors:
                results['failed'] = True
                results['msg'] = "".join(error + "\n" for error in syntax_errors)
                return _without_data(results)

        for rules_item in rules_list:
            if not rules_item:
                continue
            validator = OptimizedValidator(schema, rules_item)
            validator.data = data_model_loaded
            try:
                validator.validate_semantics([mdata])
                iteration_errors = list(validator.errors)
            except _NacValidationError as validation_exc:
                iteration_errors = _semantic_error_lines(validation_exc)

            msg = ""
            for error in iteration_errors:
                msg += error + "\n"

            if msg:
                results['failed'] = True
                results['msg'] = msg
                break

        return _without_data(results) if results['failed'] else results
