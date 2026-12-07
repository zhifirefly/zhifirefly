# SPDX-License-Identifier: GPL-3.0-or-later

from functools import partial
from math import degrees, radians

import bmesh
import bpy
from mathutils import Euler, Quaternion, Vector


class SceneError(ValueError):
    pass


_NEW_OBJECT_TYPES = {"add_mesh": "MESH", "add_light": "LIGHT", "add_camera": "CAMERA"}
_TARGET_TYPES = {"set_material": "MESH", "set_light": "LIGHT", "set_camera": "CAMERA"}
_OBJECT_LIMIT = 64


def _rotation(obj):
    if obj.rotation_mode == "QUATERNION":
        return obj.rotation_quaternion.to_euler()
    if obj.rotation_mode == "AXIS_ANGLE":
        angle, *axis = obj.rotation_axis_angle
        return Quaternion(axis, angle).to_euler()
    return obj.rotation_euler.to_quaternion().to_euler()


def _rounded(values):
    return [round(value, 4) for value in values]


def summarize_scene(context):
    scene = context.scene
    active = context.view_layer.objects.active
    selected = {obj.name for obj in context.view_layer.objects if obj.select_get(view_layer=context.view_layer)}
    objects = list(scene.objects)
    objects.sort(key=lambda obj: (obj != active, obj.name not in selected, obj.name))
    summary = []
    for obj in objects[:_OBJECT_LIMIT]:
        item = {
            "name": obj.name,
            "type": obj.type,
            "selected": obj.name in selected,
            "location": _rounded(obj.location),
            "rotation": _rounded(degrees(value) for value in _rotation(obj)),
            "scale": _rounded(obj.scale),
            "dimensions": _rounded(obj.dimensions),
        }
        if obj.parent:
            item["parent"] = obj.parent.name
        if obj.active_material:
            item["material"] = obj.active_material.name
        if obj.type == "LIGHT":
            item.update(kind=obj.data.type, power=obj.data.energy)
            if obj.data.type == "AREA":
                item["size"] = obj.data.size
        if obj.type == "CAMERA":
            item["lens"] = obj.data.lens
        summary.append(item)
    return {
        "scene": scene.name,
        "active_object": active.name if active else None,
        "active_camera": scene.camera.name if scene.camera else None,
        "object_count": len(objects),
        "objects": summary,
    }


class _Journal:
    def __init__(self):
        self.steps = []

    def remember(self, action, *args, **kwargs):
        self.steps.append(partial(action, *args, **kwargs))

    def assign(self, owner, field, value):
        previous = getattr(owner, field)
        if isinstance(value, tuple):
            previous = tuple(previous)
        setattr(owner, field, value)
        self.remember(setattr, owner, field, previous)

    def created(self, collection, item):
        self.remember(collection.remove, item, do_unlink=True)
        return item

    def rollback(self):
        errors = []
        for step in reversed(self.steps):
            try:
                step()
            except Exception as error:
                errors.append(str(error))
        return errors


def _preflight(scene, collection, actions):
    existing = {obj.name: obj for obj in scene.objects}
    types = {name: obj.type for name, obj in existing.items()}
    light_kinds = {name: obj.data.type for name, obj in existing.items() if obj.type == "LIGHT"}
    for action in actions:
        operation, name = action["op"], action["name"]
        if operation in _NEW_OBJECT_TYPES:
            if name in types or bpy.data.objects.get(name) is not None:
                raise SceneError(f'An object named "{name}" already exists. Ask for a different name.')
            if not collection.is_editable:
                raise SceneError("The active collection is read-only")
            types[name] = _NEW_OBJECT_TYPES[operation]
            if operation == "add_light":
                light_kinds[name] = action["kind"]
        else:
            if name not in types:
                raise SceneError(f'Object "{name}" is missing from the current scene')
            if name in existing and not existing[name].is_editable:
                raise SceneError(f'Object "{name}" is read-only')
            expected = _TARGET_TYPES.get(operation)
            if expected and types[name] != expected:
                raise SceneError(f'Object "{name}" must be of type {expected}')
        if operation in {"add_camera", "set_camera"} and not scene.is_editable:
            raise SceneError("The active scene is read-only")
        if "size" in action and light_kinds[name] != "AREA":
            raise SceneError(f'Light size is only available for AREA lights ("{name}")')
        if "target" in action:
            direction = Vector(action["target"]) - Vector(action["location"])
            if direction.length_squared < 1e-12:
                raise SceneError(f'"{name}" needs a target apart from its location')
    return existing


def _transform(journal, obj, action):
    if "location" in action:
        journal.assign(obj, "location", action["location"])
    if "scale" in action:
        journal.assign(obj, "scale", action["scale"])
    if "rotation" in action:
        rotation = Euler(tuple(radians(value) for value in action["rotation"]), "XYZ")
        if obj.rotation_mode == "QUATERNION":
            journal.assign(obj, "rotation_quaternion", tuple(rotation.to_quaternion()))
        elif obj.rotation_mode == "AXIS_ANGLE":
            axis, angle = rotation.to_quaternion().to_axis_angle()
            journal.assign(obj, "rotation_axis_angle", (angle, *axis))
        else:
            euler = rotation.to_quaternion().to_euler(obj.rotation_mode)
            journal.assign(obj, "rotation_euler", tuple(euler))


def _mesh(journal, name, primitive):
    mesh = journal.created(bpy.data.meshes, bpy.data.meshes.new(name))
    if primitive == "plane":
        mesh.from_pydata([(-1, -1, 0), (1, -1, 0), (1, 1, 0), (-1, 1, 0)], [], [(0, 1, 2, 3)])
    else:
        bm = bmesh.new()
        try:
            if primitive == "cube":
                bmesh.ops.create_cube(bm, size=2)
            elif primitive == "sphere":
                bmesh.ops.create_uvsphere(bm, u_segments=32, v_segments=16, radius=1)
            else:
                bmesh.ops.create_cone(
                    bm, cap_ends=True, cap_tris=False, segments=32,
                    radius1=1, radius2=1 if primitive == "cylinder" else 0, depth=2,
                )
            bm.to_mesh(mesh)
        finally:
            bm.free()
    mesh.update()
    return mesh


def _linear_color(values):
    return tuple(value / 12.92 if value <= 0.04045 else ((value + 0.055) / 1.055) ** 2.4 for value in values)


def _private_data(journal, obj, collection):
    data = obj.data
    if data.users > 1 or not data.is_editable:
        data = journal.created(collection, data.copy())
        journal.assign(obj, "data", data)
    return data


def _restore_slot(slot, link, material):
    slot.link = link
    if link == "OBJECT":
        slot.material = material


def _material(journal, obj, action):
    material = journal.created(bpy.data.materials, bpy.data.materials.new(f"{obj.name} Material"))
    material.use_nodes = True
    color = (*_linear_color(action["color"]), 1.0)
    roughness = action.get("roughness", 0.5)
    metallic = action.get("metallic", 0.0)
    shader = next(node for node in material.node_tree.nodes if node.type == "BSDF_PRINCIPLED")
    shader.inputs["Base Color"].default_value = color
    shader.inputs["Roughness"].default_value = roughness
    shader.inputs["Metallic"].default_value = metallic
    material.diffuse_color = color
    material.roughness = roughness
    material.metallic = metallic
    if not obj.material_slots:
        mesh = _private_data(journal, obj, bpy.data.meshes)
        mesh.materials.append(material)
        journal.remember(mesh.materials.pop, index=0)
        return
    for slot in obj.material_slots:
        journal.remember(_restore_slot, slot, slot.link, slot.material)
        slot.link = "OBJECT"
        slot.material = material


def _light_settings(journal, obj, action):
    if not action.keys() & {"power", "color", "size"}:
        return
    light = _private_data(journal, obj, bpy.data.lights)
    if "power" in action:
        journal.assign(light, "energy", action["power"])
    if "color" in action:
        journal.assign(light, "color", _linear_color(action["color"]))
    if "size" in action:
        journal.assign(light, "size", action["size"])


def _add_object(journal, collection, action):
    name = action["name"]
    operation = action["op"]
    if operation == "add_mesh":
        data = _mesh(journal, name, action["primitive"])
    elif operation == "add_light":
        data = journal.created(bpy.data.lights, bpy.data.lights.new(name, action["kind"]))
        data.energy = 3 if action["kind"] == "SUN" else 250
    else:
        data = journal.created(bpy.data.cameras, bpy.data.cameras.new(name))
    obj = journal.created(bpy.data.objects, bpy.data.objects.new(name, data))
    collection.objects.link(obj)
    _transform(journal, obj, action)
    if "target" in action:
        direction = Vector(action["target"]) - obj.location
        obj.rotation_euler = direction.to_track_quat("-Z", "Y").to_euler()
    return obj


def apply_actions(context, actions):
    if context.mode != "OBJECT":
        raise SceneError("Switch to Object Mode to apply scene changes")
    scene = context.scene
    collection = context.view_layer.active_layer_collection.collection
    objects = _preflight(scene, collection, actions)
    journal = _Journal()
    try:
        for action in actions:
            operation, name = action["op"], action["name"]
            if operation in _NEW_OBJECT_TYPES:
                objects[name] = _add_object(journal, collection, action)
            obj = objects[name]
            if operation == "transform":
                _transform(journal, obj, action)
            elif operation == "set_material":
                _material(journal, obj, action)
            elif operation in {"add_light", "set_light"}:
                _light_settings(journal, obj, action)
            elif operation in {"add_camera", "set_camera"}:
                if "lens" in action:
                    camera = _private_data(journal, obj, bpy.data.cameras)
                    journal.assign(camera, "lens", action["lens"])
                journal.assign(scene, "camera", obj)
    except Exception as error:
        rollback_errors = journal.rollback()
        if rollback_errors:
            raise SceneError(f"Scene edit failed and could not be fully restored: {rollback_errors[0]}") from error
        raise SceneError(f"Scene edit failed and was reverted: {error}") from error
