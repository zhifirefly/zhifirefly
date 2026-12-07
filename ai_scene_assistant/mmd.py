# SPDX-License-Identifier: GPL-3.0-or-later

import os
import re
from itertools import groupby
from pathlib import Path

import bpy

from .scene import SceneError, apply_actions


_OPERATIONS = {
    "mmd_import_model": ("import_model", "model", {".pmx", ".pmd"}),
    "mmd_import_motion": ("import_vmd", "motion", {".vmd"}),
}


def is_mmd(action):
    return action["op"] in _OPERATIONS


def _operator(name):
    operator = getattr(bpy.ops.mmd_tools, name)
    try:
        operator.get_rna_type()
    except (KeyError, RuntimeError):
        return None
    return operator


def available_operations():
    return [name for name, (op, _asset, _suffixes) in _OPERATIONS.items() if _operator(op) is not None]


def _root(obj):
    while obj is not None:
        if getattr(obj, "mmd_type", "NONE") == "ROOT":
            return obj
        obj = obj.parent
    return None


def describe(context, files):
    operations = available_operations()
    if not operations:
        return None
    active = _root(context.view_layer.objects.active)
    return {
        "operations": operations,
        "active_root": active.name if active else None,
        "roots": [obj.name for obj in context.view_layer.objects if getattr(obj, "mmd_type", "NONE") == "ROOT"][:32],
        "selected_files": {slot: bpy.path.basename(path) for slot, path in files.items() if path},
    }


def _asset(action, selected_path, extensions, instruction):
    explicit = action.get("filepath")
    if explicit:
        # File paths from the model must come from this request or the local file picker.
        literal = os.path.normcase(explicit.replace("\\", "/"))
        prompt = os.path.normcase(instruction.replace("\\", "/"))
        supplied = re.search(r"(?<![A-Za-z0-9_.:/\\-])" + re.escape(literal) + r"(?![A-Za-z0-9_.:/\\-])", prompt)
        if not supplied and literal != os.path.normcase(selected_path.replace("\\", "/")):
            raise SceneError("Choose the MMD file in the sidebar or give its full path in your instruction.")
    value = explicit or selected_path
    if not value:
        raise SceneError("Choose the MMD file in the sidebar or give its full path in your instruction.")
    path = Path(bpy.path.abspath(value)).expanduser()
    if not path.is_absolute() or path.suffix.lower() not in extensions or not path.is_file():
        raise SceneError("Select an existing MMD file with the expected extension.")
    return str(path)


def _target(layer, name):
    root = _root(layer.objects.get(name))
    if root is None or not root.is_editable or not root.visible_get(view_layer=layer):
        raise SceneError(f'"{name}" must be an editable MMD model in the active view layer.')
    return root


def prepare(context, actions, files, instruction):
    if context.mode != "OBJECT":
        raise SceneError("Switch to Object Mode to apply scene changes")
    prepared = []
    imports = set()
    for action in actions:
        if not is_mmd(action):
            prepared.append(action)
            continue
        name = action["name"]
        operator_name, slot, extensions = _OPERATIONS[action["op"]]
        operator = _operator(operator_name)
        if operator is None:
            raise SceneError("Enable MMD Tools in Blender to use MMD actions.")
        path = _asset(action, files.get(slot, ""), extensions, instruction)
        parameters = {"filepath": path}
        if "scale" in action:
            parameters["scale"] = action["scale"]
        if action["op"] == "mmd_import_model":
            if name in imports or bpy.data.objects.get(name) is not None:
                raise SceneError(f'An object named "{name}" already exists. Ask for a different name.')
            imports.add(name)
        else:
            if name not in imports:
                _target(context.view_layer, name)
            parameters["update_scene_settings"] = False
        prepared.append({**action, "operator": operator, "parameters": parameters})
    return prepared


def _run(operator, parameters):
    if not operator.poll() or "FINISHED" not in operator("EXEC_DEFAULT", False, **parameters):
        raise SceneError("MMD Tools did not complete the operation.")


def _import_model(context, name, operator, parameters):
    if bpy.data.objects.get(name) is not None:
        raise SceneError(f'An object named "{name}" already exists. Ask for a different name.')
    before = {obj.as_pointer() for obj in context.scene.objects}
    _run(operator, parameters)
    imported = [obj for obj in context.scene.objects if obj.as_pointer() not in before]
    roots = [obj for obj in imported if getattr(obj, "mmd_type", "NONE") == "ROOT"]
    if len(roots) != 1:
        raise SceneError("MMD Tools did not create one model root.")
    roots[0].name = name
    if roots[0].name != name:
        raise SceneError(f'The imported model could not use the requested name "{name}".')


def apply(context, actions):
    for uses_mmd, group in groupby(actions, key=is_mmd):
        if not uses_mmd:
            apply_actions(context, list(group))
            continue
        for action in group:
            name, operator, parameters = action["name"], action["operator"], action["parameters"]
            if action["op"] == "mmd_import_model":
                _import_model(context, name, operator, parameters)
            else:
                root = _target(context.view_layer, name)
                with context.temp_override(selected_objects=[root], active_object=root, object=root):
                    _run(operator, parameters)
