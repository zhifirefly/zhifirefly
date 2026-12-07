# SPDX-License-Identifier: GPL-3.0-or-later

import json
import sqlite3
from dataclasses import dataclass, field
from pathlib import Path
from textwrap import wrap
from time import monotonic
from unicodedata import east_asian_width

import bpy
from bpy.app.handlers import persistent
from bpy.props import BoolProperty, EnumProperty, IntProperty, StringProperty

from . import mmd
from .api import (
    APIError, DEFAULT_URLS, MAGPIE_CATALOG, decision_request, magpie_catalog_request,
    model_test_request, text_request,
)
from .protocol import MAX_PROMPT_LENGTH, SYSTEM_MESSAGE, Plan, decode_plan
from .history import HistoryStore, scene_scope
from .scene import SceneError, apply_actions, summarize_scene
from .translations import TRANSLATIONS
from .worker import ModelRequest


_CONTEXT_TURNS = 8
_HISTORY_PAGE = 12
_session_key = ""
_configuration_revision = 0
_pending = None
_check = None
_chats = {}
_mmd_execution = None
_MAGPIE_PLACEHOLDER = ("UNSELECTED", "Choose a saved Magpie model", "", 0)
_magpie_menu_strings = {}


@dataclass
class _Chat:
    scope: str
    thread_id: int | None = None
    turns: list[tuple[str, Plan]] = field(default_factory=list)
    unsaved: list[tuple[str, Plan]] = field(default_factory=list)
    visible_turns: int = _HISTORY_PAGE
    error: str = ""
    history_error: str = ""


@dataclass
class _PendingRequest:
    task: ModelRequest
    protocol: str
    revision: int
    started: float
    prompt: str | None = None
    scene_id: int | None = None
    window_id: int | None = None
    mmd_files: dict[str, str] = field(default_factory=dict)


@dataclass
class _ConnectionCheck:
    elapsed: float = 0.0
    error: str = ""


@dataclass
class _MmdExecution:
    actions: list[dict]
    error: str = ""


@dataclass
class _MagpieCatalog:
    url: str = ""
    models: tuple[dict, ...] = ()
    items: tuple[tuple, ...] = (_MAGPIE_PLACEHOLDER,)
    error: str = ""


_magpie = _MagpieCatalog()


def _connection_changed(_preferences=None, _context=None):
    global _configuration_revision, _check
    _configuration_revision += 1
    _check = None


def _source_changed(preferences, _context):
    _connection_changed()
    if preferences.connection_source == "MAGPIE" and not _magpie.url:
        _magpie.error = ""
        _schedule_magpie_catalog()


def _magpie_items(_preferences, _context):
    return _magpie.items


def _magpie_selection_get(preferences):
    for index, model in enumerate(_magpie.models, 1):
        if model["id"] == preferences.magpie_model:
            return index
    return 0


def _magpie_selection_set(preferences, index):
    preferences.magpie_model = _magpie.models[index - 1]["id"] if 0 < index <= len(_magpie.models) else ""


def _selected_magpie(preferences):
    selection = _magpie_selection_get(preferences)
    return _magpie.models[selection - 1] if selection else None


def _update_magpie_catalog(preferences, result):
    global _magpie
    models = tuple(result["models"])
    items = [_MAGPIE_PLACEHOLDER]
    # Blender's dynamic enum can keep using the previous strings while redrawing.
    for index, model in enumerate(models, 1):
        texts = (f"MODEL_{index}", model["label"], model["id"])
        items.append((*(_magpie_menu_strings.setdefault(text, text) for text in texts), index))
    _magpie = _MagpieCatalog(url=result["url"], models=models, items=tuple(items))

    if preferences.magpie_model:
        return
    saved_name = preferences.model.strip()
    exact = [model["id"] for model in models if model["id"] == saved_name]
    matches = exact or [model["id"] for model in models if model["id"].rsplit("/", 1)[-1] == saved_name]
    if len(matches) == 1:
        preferences.magpie_model = matches[0]
    elif len(models) == 1:
        preferences.magpie_model = models[0]["id"]


def _get_key(_preferences):
    return _session_key


def _set_key(_preferences, value):
    global _session_key
    if _session_key != value:
        _session_key = value
        _connection_changed()


def _base_url_changed(_preferences, _context):
    global _session_key
    _session_key = ""
    _connection_changed()


def _protocol_changed(preferences, _context):
    current = preferences.base_url.strip().rstrip("/")
    default = DEFAULT_URLS[preferences.api_protocol]
    if current != default and (not current or current in DEFAULT_URLS.values()):
        preferences.base_url = default
    else:
        _connection_changed()


def _preferences(context):
    return context.preferences.addons[__package__].preferences


class AI_SCENE_ASSISTANT_Preferences(bpy.types.AddonPreferences):
    bl_idname = __package__

    connection_source: EnumProperty(
        name="Connection Source",
        items=(
            ("MAGPIE", "Magpie", "Use models already configured in local Magpie"),
            ("CUSTOM", "Custom API", "Connect to a model provider with its API settings"),
        ),
        default="MAGPIE", update=_source_changed,
    )
    magpie_model: StringProperty(name="Saved Magpie model ID", options={"HIDDEN"}, update=_connection_changed)
    magpie_selection: EnumProperty(
        name="Magpie Model", items=_magpie_items, get=_magpie_selection_get, set=_magpie_selection_set,
        options={"SKIP_SAVE"},
    )
    api_protocol: EnumProperty(
        name="API Protocol",
        items=(
            ("CHAT", "OpenAI Compatible", "OpenAI Chat Completions"),
            ("RESPONSES", "OpenAI Responses", "OpenAI Responses over HTTP"),
            ("ANTHROPIC", "Anthropic Compatible", "Anthropic Messages"),
            ("GEMINI", "Gemini Compatible", "Gemini generateContent"),
            ("SYSTEM_ONE", "System One", "System One decisions about the current scene"),
        ),
        default="CHAT", update=_protocol_changed,
    )
    base_url: StringProperty(
        name="Base URL", default=DEFAULT_URLS["CHAT"], maxlen=1024, update=_base_url_changed,
    )
    model: StringProperty(name="Model", maxlen=200, update=_connection_changed)
    bearer_auth: BoolProperty(
        name="Use Bearer Authentication",
        description="Use an Authorization header if your gateway requires Bearer authentication",
        update=_connection_changed,
    )
    api_key: StringProperty(
        name="API Key", subtype="PASSWORD", maxlen=4096,
        description="The API key is kept for this session",
        get=_get_key, set=_set_key, options={"SKIP_SAVE"},
    )

    def draw(self, context):
        _connection_fields(self.layout, self, _layout_width(context))


def _history_store():
    path = Path(bpy.utils.user_resource("CONFIG")) / "ai_scene_assistant" / "history.sqlite3"
    return HistoryStore(path)


def _scene_scope(scene):
    return scene_scope(bpy.data.filepath, scene.name)


def _chat(scene_id):
    chat = _chats.get(scene_id)
    if chat is not None:
        return chat
    scene = next(scene for scene in bpy.data.scenes if scene.session_uid == scene_id)
    chat = _Chat(_scene_scope(scene))
    try:
        chat.thread_id, chat.turns = _history_store().load(chat.scope)
    except (sqlite3.Error, OSError, ValueError):
        chat.history_error = "Could not load the local chat history."
    _chats[scene_id] = chat
    return chat


def _flush_history(chat):
    if not chat.unsaved:
        return
    try:
        chat.thread_id = _history_store().append(chat.scope, chat.thread_id, chat.unsaved)
    except (sqlite3.Error, OSError, ValueError):
        chat.history_error = "Could not save the local chat history."
    else:
        chat.unsaved.clear()
        chat.history_error = ""


def _mmd_files(manager):
    return {
        slot: bpy.path.abspath(path) if path else ""
        for slot, path in (
            ("model", manager.ai_scene_assistant_mmd_model), ("motion", manager.ai_scene_assistant_mmd_motion),
        )
    }


def _messages(context, prompt, chat, files):
    messages = [{"role": "system", "content": SYSTEM_MESSAGE}]
    for request, plan in chat.turns[-_CONTEXT_TURNS:]:
        previous = json.dumps({"reply": plan.reply, "actions": plan.actions}, ensure_ascii=False)
        messages.extend(({"role": "user", "content": request}, {"role": "assistant", "content": previous}))
    summary = summarize_scene(context)
    tools = mmd.describe(context, files)
    if tools:
        summary["mmd_tools"] = tools
    current = {"request": prompt, "scene_summary": summary}
    messages.append({"role": "user", "content": json.dumps(current, ensure_ascii=False)})
    return messages


def _redraw():
    manager = bpy.context.window_manager
    if manager is None:
        return
    for window in manager.windows:
        for area in window.screen.areas:
            if area.type in {"VIEW_3D", "PREFERENCES"}:
                area.tag_redraw()


def _stop_pending():
    global _pending
    pending, _pending = _pending, None
    if pending is not None:
        pending.task.close()


def _abort_request():
    if bpy.app.timers.is_registered(_poll_request):
        bpy.app.timers.unregister(_poll_request)
    _stop_pending()


def _request_window(pending):
    for window in bpy.context.window_manager.windows:
        if window.as_pointer() == pending.window_id and window.scene.session_uid == pending.scene_id:
            return window
    raise SceneError("The scene or window changed during the request. Send the prompt again in the current scene.")


def _translate(text):
    return bpy.app.translations.pgettext_iface(text)


def _error_text(error):
    message = _translate(str(error).removeprefix("Error: ").strip())
    if isinstance(error, APIError):
        if error.status is not None:
            message = f"HTTP {error.status} · {message}"
        if error.detail:
            message = f"{message}\n{error.detail}"
    return message


def _decision_plan(result):
    labels = {"yes": "Condition met", "no": "Condition not met", "unknown": "Insufficient scene information"}
    reply = _translate(labels[result["choice"]])
    if result["confidence"] is not None:
        confidence = _translate("Confidence {value}").format(value=f"{result['confidence']:.0%}")
        reply = f"{reply}\n{confidence}"
    return Plan(reply, [])


def _apply_model_actions(context, content, plan, pending):
    global _mmd_execution
    execution = None
    if any(mmd.is_mmd(action) for action in plan.actions):
        prepared = mmd.prepare(context, plan.actions, pending.mmd_files, pending.prompt)
        if not context.preferences.edit.use_global_undo or not bpy.ops.ed.undo_push.poll():
            raise SceneError("Enable Global Undo in Blender to apply MMD actions.")
        if "FINISHED" not in bpy.ops.ed.undo_push(message="Before AI MMD operation"):
            raise SceneError("Blender could not prepare an undo step for the MMD operation.")
        execution = _MmdExecution(prepared)

    _mmd_execution = execution
    try:
        applied = bpy.ops.ai_scene_assistant.apply_plan("EXEC_DEFAULT", True, plan_json=content)
    finally:
        _mmd_execution = None
    if "FINISHED" not in applied:
        raise SceneError("Blender could not apply the scene changes")
    if execution and execution.error:
        try:
            restored = bpy.ops.ed.undo.poll() and "FINISHED" in bpy.ops.ed.undo()
        except RuntimeError:
            restored = False
        message = "MMD Tools failed and the scene was restored." if restored else "MMD Tools failed. Check the scene and Blender Undo."
        raise SceneError(f"{_translate(message)}\n{execution.error}")


def _handle_scene_reply(pending, result):
    window = _request_window(pending)
    chat = _chat(pending.scene_id)
    if pending.protocol == "SYSTEM_ONE":
        plan = _decision_plan(result)
    else:
        content = result["text"]
        plan = decode_plan(content)
        if plan.actions:
            area = next((area for area in window.screen.areas if area.type == "VIEW_3D"), None)
            with bpy.context.temp_override(window=window, area=area, region=None):
                _apply_model_actions(bpy.context, content, plan, pending)
    turn = (pending.prompt, plan)
    chat.turns.append(turn)
    chat.unsaved.append(turn)
    _flush_history(chat)
    manager = bpy.context.window_manager
    if manager.ai_scene_assistant_prompt.strip() == pending.prompt:
        manager.ai_scene_assistant_prompt = ""


def _poll_request():
    global _check, _magpie
    pending = _pending
    if pending is None:
        return None
    testing = pending.prompt is None
    refreshing = pending.protocol == MAGPIE_CATALOG
    if not testing and bpy.app.is_job_running("RENDER"):
        return 0.15
    try:
        if pending.revision != _configuration_revision:
            raise APIError("Connection settings changed. Send the request again.")
        result = pending.task.result_if_ready()
        if result is None:
            return 0.15
        if refreshing:
            _update_magpie_catalog(_preferences(bpy.context), result)
        elif testing:
            _check = _ConnectionCheck(elapsed=monotonic() - pending.started)
        else:
            _handle_scene_reply(pending, result)
    except (KeyError, TypeError, ValueError, RuntimeError, OSError) as error:
        if not testing:
            chat = _chats.get(pending.scene_id)
            if chat is not None:
                chat.error = _error_text(error)
        elif pending.revision == _configuration_revision:
            if refreshing:
                _magpie = _MagpieCatalog(error=_error_text(error))
            else:
                _check = _ConnectionCheck(error=_error_text(error))
    _stop_pending()
    _redraw()
    return None


@persistent
def _load_pre(_filepath):
    _abort_request()
    for chat in _chats.values():
        _flush_history(chat)
    _chats.clear()


@persistent
def _load_post(_filepath):
    if not _magpie.url:
        _schedule_magpie_catalog()


@persistent
def _save_post(_filepath):
    for scene in bpy.data.scenes:
        chat = _chats.get(scene.session_uid)
        if chat is None:
            continue
        current = _scene_scope(scene)
        if current != chat.scope:
            try:
                chat.thread_id = _history_store().relocate(chat.thread_id, chat.scope, current)
                chat.scope = current
            except (sqlite3.Error, OSError, ValueError):
                chat.history_error = "Could not move the local chat history to the saved scene."
                continue
        _flush_history(chat)


def _launch_request(context, call, key="", prompt=None, files=None):
    global _pending
    scene_id = None if prompt is None else context.scene.session_uid
    window_id = None if prompt is None else context.window.as_pointer()
    started = monotonic()
    _pending = _PendingRequest(
        task=ModelRequest(call, key), protocol=call.protocol, revision=_configuration_revision,
        started=started, prompt=prompt, scene_id=scene_id, window_id=window_id, mmd_files=files or {},
    )
    bpy.app.timers.register(_poll_request, first_interval=0.15)


def _refresh_magpie_catalog(context):
    global _check, _magpie
    _check = None
    _magpie.error = ""
    try:
        _launch_request(context, magpie_catalog_request())
    except (OSError, ValueError, RuntimeError) as error:
        _stop_pending()
        _magpie = _MagpieCatalog(error=_error_text(error))
        _redraw()
        return {"CANCELLED"}
    _redraw()
    return {"FINISHED"}


def _auto_magpie_catalog():
    context = bpy.context
    addon = context.preferences.addons.get(__package__)
    if addon is None or addon.preferences.connection_source != "MAGPIE" or _magpie.url or _magpie.error:
        return None
    if _pending is not None:
        return 0.25
    _refresh_magpie_catalog(context)
    return None


def _schedule_magpie_catalog():
    if not bpy.app.timers.is_registered(_auto_magpie_catalog):
        bpy.app.timers.register(_auto_magpie_catalog, first_interval=0.25)


def _start_request(context, prompt=None):
    global _check
    testing = prompt is None
    chat = None if testing else _chat(context.scene.session_uid)
    if testing:
        _check = None
    else:
        chat.error = ""
    try:
        if not bpy.app.online_access:
            raise APIError("Enable Allow Online Access in Blender Preferences to send a request")
        if not testing and not prompt:
            raise APIError("Enter a prompt first")
        preferences = _preferences(context)
        if preferences.connection_source == "MAGPIE":
            chosen = _selected_magpie(preferences)
            if not _magpie.url:
                raise APIError("Load the models from local Magpie first.")
            if chosen is None:
                raise APIError("Choose a model from Magpie's saved models.")
            protocol, base_url, model = chosen["protocol"], _magpie.url, chosen["id"]
            key, bearer = "", False
        else:
            protocol = preferences.api_protocol
            base_url, model = preferences.base_url, preferences.model.strip()
            key, bearer = preferences.api_key.strip(), preferences.bearer_auth
        if testing:
            call = model_test_request(protocol, base_url, model, bearer=bearer)
            files = {}
        elif protocol == "SYSTEM_ONE":
            call = decision_request(base_url, model, prompt, summarize_scene(context))
            files = {}
        else:
            files = _mmd_files(context.window_manager)
            call = text_request(
                protocol, base_url, model, _messages(context, prompt, chat, files), bearer=bearer,
            )
        _launch_request(context, call, key, prompt, files)
    except (OSError, ValueError, RuntimeError) as error:
        _stop_pending()
        if testing:
            _check = _ConnectionCheck(error=_error_text(error))
        else:
            chat.error = _error_text(error)
        _redraw()
        return {"CANCELLED"}
    _redraw()
    return {"FINISHED"}


class AI_SCENE_ASSISTANT_OT_send(bpy.types.Operator):
    bl_idname = "ai_scene_assistant.send"
    bl_label = "Send Instruction"
    bl_description = "Ask the configured model about the current Blender scene"

    @classmethod
    def poll(cls, context):
        return context.scene is not None and context.window is not None and _pending is None

    def execute(self, context):
        prompt = context.window_manager.ai_scene_assistant_prompt.strip()
        return _start_request(context, prompt)


class AI_SCENE_ASSISTANT_OT_test_model(bpy.types.Operator):
    bl_idname = "ai_scene_assistant.test_model"
    bl_label = "Test Model"
    bl_description = "Send a short request to verify the selected model and connection settings"

    @classmethod
    def poll(cls, _context):
        return _pending is None

    def execute(self, context):
        return _start_request(context)


class AI_SCENE_ASSISTANT_OT_refresh_magpie(bpy.types.Operator):
    bl_idname = "ai_scene_assistant.refresh_magpie"
    bl_label = "Refresh Magpie Models"
    bl_description = "Load the saved models from the local Magpie gateway"

    @classmethod
    def poll(cls, context):
        return _pending is None and _preferences(context).connection_source == "MAGPIE"

    def execute(self, context):
        return _refresh_magpie_catalog(context)


class AI_SCENE_ASSISTANT_OT_apply_plan(bpy.types.Operator):
    bl_idname = "ai_scene_assistant.apply_plan"
    bl_label = "AI Scene Changes"
    bl_options = {"INTERNAL", "UNDO"}

    plan_json: StringProperty(options={"HIDDEN", "SKIP_SAVE"})

    def execute(self, context):
        execution = _mmd_execution
        if execution is not None:
            try:
                mmd.apply(context, execution.actions)
            except Exception as error:
                # Keep an undo step even when a third-party operator fails after making changes.
                lines = str(error).strip().splitlines()
                execution.error = lines[-1].removeprefix("Error: ") if lines else type(error).__name__
            return {"FINISHED"}
        try:
            actions = decode_plan(self.plan_json).actions
            if not actions:
                return {"CANCELLED"}
            apply_actions(context, actions)
        except ValueError as error:
            self.report({"ERROR"}, str(error))
            return {"CANCELLED"}
        return {"FINISHED"}


class AI_SCENE_ASSISTANT_OT_cancel_request(bpy.types.Operator):
    bl_idname = "ai_scene_assistant.cancel_request"
    bl_label = "Cancel Request"

    def execute(self, _context):
        _abort_request()
        _redraw()
        return {"FINISHED"}


class AI_SCENE_ASSISTANT_OT_new_chat(bpy.types.Operator):
    bl_idname = "ai_scene_assistant.new_chat"
    bl_label = "New Chat"

    @classmethod
    def poll(cls, context):
        return context.scene is not None and _pending is None

    def execute(self, context):
        current = _chat(context.scene.session_uid)
        _flush_history(current)
        if current.unsaved:
            self.report({"ERROR"}, _translate(current.history_error))
            return {"CANCELLED"}
        _chats[context.scene.session_uid] = _Chat(_scene_scope(context.scene))
        context.window_manager.ai_scene_assistant_prompt = ""
        return {"FINISHED"}


class AI_SCENE_ASSISTANT_OT_open_history(bpy.types.Operator):
    bl_idname = "ai_scene_assistant.open_history"
    bl_label = "Continue Conversation"
    thread_id: IntProperty(min=1, options={"HIDDEN", "SKIP_SAVE"})

    @classmethod
    def poll(cls, context):
        return context.scene is not None and _pending is None

    def execute(self, context):
        current = _chat(context.scene.session_uid)
        _flush_history(current)
        if current.unsaved:
            self.report({"ERROR"}, _translate(current.history_error))
            return {"CANCELLED"}
        try:
            thread_id, turns = _history_store().select(current.scope, self.thread_id)
        except (sqlite3.Error, OSError, ValueError):
            current.history_error = "Could not load the local chat history."
            self.report({"ERROR"}, _translate(current.history_error))
            return {"CANCELLED"}
        _chats[context.scene.session_uid] = _Chat(current.scope, thread_id=thread_id, turns=turns)
        return {"FINISHED"}


class AI_SCENE_ASSISTANT_OT_older_messages(bpy.types.Operator):
    bl_idname = "ai_scene_assistant.older_messages"
    bl_label = "Show Older Messages"

    def execute(self, context):
        _chat(context.scene.session_uid).visible_turns += _HISTORY_PAGE
        return {"FINISHED"}


class AI_SCENE_ASSISTANT_MT_history(bpy.types.Menu):
    bl_label = "Chat History"

    def draw(self, context):
        chat = _chat(context.scene.session_uid)
        try:
            threads = _history_store().list_threads(chat.scope)
        except (sqlite3.Error, OSError, ValueError):
            self.layout.label(text="Could not load the local chat history.", icon="ERROR")
            return
        if not threads:
            self.layout.label(text="No saved conversations for this scene.", icon="INFO")
        for thread_id, title in threads:
            icon = "CHECKMARK" if thread_id == chat.thread_id else "TIME"
            self.layout.operator(
                "ai_scene_assistant.open_history", text=title, icon=icon, translate=False,
            ).thread_id = thread_id


def _layout_width(context):
    scale = context.preferences.system.ui_scale or 1.0
    pixels = getattr(context.region, "width", 360) or 360
    return max(16, int((pixels - 54) / (8 * scale)))


def _text_lines(layout, text, width):
    for paragraph in text.splitlines():
        if not paragraph.strip():
            continue
        wide = sum(east_asian_width(char) in {"W", "F"} for char in paragraph)
        columns = max(8, width * len(paragraph) // (len(paragraph) + wide))
        for line in wrap(paragraph, width=columns, break_on_hyphens=False):
            layout.label(text=line, translate=False)


def _draw_error(layout, text, width):
    error = layout.box()
    error.alert = True
    _text_lines(error, text, width)


def _pending_label():
    if _pending.protocol == MAGPIE_CATALOG:
        return "Loading Magpie models…"
    return "Testing the model…" if _pending.prompt is None else "Waiting for the model…"


def _connection_fields(layout, preferences, width):
    fields = layout.column(align=True)
    fields.enabled = _pending is None
    fields.use_property_split = False
    fields.prop(preferences, "connection_source", expand=True)
    use_magpie = preferences.connection_source == "MAGPIE"
    if use_magpie:
        row = fields.row(align=True)
        selector = row.row(align=True)
        selector.enabled = bool(_magpie.models)
        selector.prop(preferences, "magpie_selection", text="")
        row.operator("ai_scene_assistant.refresh_magpie", text="", icon="FILE_REFRESH")
        if _magpie.error:
            _draw_error(layout, _magpie.error, width)
        elif _magpie.url:
            if _magpie.models:
                label = _translate("Magpie · {count} saved models").format(count=len(_magpie.models))
            else:
                label = _translate("Magpie has no saved scene models.")
            _text_lines(layout, label, width)
    else:
        fields.prop(preferences, "api_protocol", text="")
        fields.prop(preferences, "base_url")
        fields.prop(preferences, "model")
        fields.prop(preferences, "api_key")
        if preferences.api_protocol in {"ANTHROPIC", "GEMINI"}:
            fields.prop(preferences, "bearer_auth")

    if _pending is not None and _pending.prompt is None:
        layout.operator("ai_scene_assistant.cancel_request", icon="CANCEL")
        layout.label(text=_pending_label(), icon="TIME")
    else:
        test = layout.row()
        test.enabled = not use_magpie or _selected_magpie(preferences) is not None
        test.operator("ai_scene_assistant.test_model", icon="CHECKMARK")
    if _check is not None:
        if _check.error:
            _draw_error(layout, _check.error, width)
        else:
            label = _translate("Model test passed in {seconds} s").format(seconds=f"{_check.elapsed:.1f}")
            _text_lines(layout, label, width)


def _draw_turn(layout, request, plan, width):
    box = layout.box()
    box.label(text="You", icon="USER")
    _text_lines(box, request, width)
    box.label(text="Assistant", icon="OUTLINER_OB_LIGHT")
    _text_lines(box, plan.reply, width)


class AI_SCENE_ASSISTANT_PT_panel(bpy.types.Panel):
    bl_label = "AI Scene Assistant"
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = "AI"

    def draw(self, context):
        layout = self.layout
        manager = context.window_manager
        preferences = _preferences(context)
        chat = _chat(context.scene.session_uid)
        width = _layout_width(context)

        settings = layout.box()
        expanded = manager.ai_scene_assistant_show_settings
        header = settings.row(align=True)
        header.alignment = "LEFT"
        header.prop(
            manager, "ai_scene_assistant_show_settings", text="Connection",
            icon="TRIA_DOWN" if expanded else "TRIA_RIGHT", emboss=False,
        )
        if not expanded and _check is not None:
            header.label(text="", icon="ERROR" if _check.error else "CHECKMARK")
        if expanded:
            _connection_fields(settings, preferences, width)

        if preferences.connection_source == "MAGPIE":
            selected = _selected_magpie(preferences)
            decision_mode = selected is not None and selected["protocol"] == "SYSTEM_ONE"
        else:
            decision_mode = preferences.api_protocol == "SYSTEM_ONE"
        prompt = layout.column(align=True)
        prompt.enabled = _pending is None
        prompt.label(text="Scene condition" if decision_mode else "Scene instruction")
        prompt.prop(manager, "ai_scene_assistant_prompt", text="")

        row = layout.row(align=True)
        row.scale_y = 1.2
        if _pending is not None and (_pending.prompt is not None or not expanded):
            row.operator("ai_scene_assistant.cancel_request", icon="CANCEL")
            layout.label(text=_pending_label(), icon="TIME")
        else:
            row.operator(
                "ai_scene_assistant.send", text="Check Scene" if decision_mode else "Send Instruction", icon="PLAY",
            )
            row.operator("ai_scene_assistant.new_chat", text="", icon="ADD")
            row.menu("AI_SCENE_ASSISTANT_MT_history", text="", icon="TIME")

        if context.scene.camera is not None:
            layout.operator("render.render", text="Render Image", icon="RENDER_STILL")

        if chat.error:
            _draw_error(layout, chat.error, width)
        if chat.history_error:
            _draw_error(layout, _translate(chat.history_error), width)
        if chat.turns:
            _draw_turn(layout, *chat.turns[-1], width)
        if len(chat.turns) > 1:
            show_history = manager.ai_scene_assistant_show_history
            layout.prop(
                manager, "ai_scene_assistant_show_history", text="Earlier messages",
                icon="TRIA_DOWN" if show_history else "TRIA_RIGHT", emboss=False,
            )
            if show_history:
                for request, plan in reversed(chat.turns[-chat.visible_turns - 1:-1]):
                    _draw_turn(layout, request, plan, width)
                if len(chat.turns) - 1 > chat.visible_turns:
                    layout.operator("ai_scene_assistant.older_messages", icon="TIME")


class AI_SCENE_ASSISTANT_PT_mmd(bpy.types.Panel):
    bl_label = "MMD Tools"
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = "AI"
    bl_parent_id = "AI_SCENE_ASSISTANT_PT_panel"
    bl_options = {"DEFAULT_CLOSED"}

    def draw(self, context):
        if not mmd.available_operations():
            _text_lines(self.layout, _translate("Enable MMD Tools in Blender to use MMD actions."), _layout_width(context))
            return
        files = self.layout.column(align=True)
        files.enabled = _pending is None
        files.prop(context.window_manager, "ai_scene_assistant_mmd_model")
        files.prop(context.window_manager, "ai_scene_assistant_mmd_motion")


_CLASSES = (
    AI_SCENE_ASSISTANT_Preferences,
    AI_SCENE_ASSISTANT_OT_send,
    AI_SCENE_ASSISTANT_OT_test_model,
    AI_SCENE_ASSISTANT_OT_refresh_magpie,
    AI_SCENE_ASSISTANT_OT_apply_plan,
    AI_SCENE_ASSISTANT_OT_cancel_request,
    AI_SCENE_ASSISTANT_OT_new_chat,
    AI_SCENE_ASSISTANT_OT_open_history,
    AI_SCENE_ASSISTANT_OT_older_messages,
    AI_SCENE_ASSISTANT_MT_history,
    AI_SCENE_ASSISTANT_PT_panel,
    AI_SCENE_ASSISTANT_PT_mmd,
)


def register():
    bpy.app.translations.register(__package__, TRANSLATIONS)
    for cls in _CLASSES:
        bpy.utils.register_class(cls)
    bpy.types.WindowManager.ai_scene_assistant_prompt = StringProperty(
        name="Prompt", maxlen=MAX_PROMPT_LENGTH, options={"SKIP_SAVE"},
    )
    bpy.types.WindowManager.ai_scene_assistant_show_settings = BoolProperty(
        name="Connection", default=True, options={"SKIP_SAVE"},
    )
    bpy.types.WindowManager.ai_scene_assistant_show_history = BoolProperty(
        name="Earlier messages", default=False, options={"SKIP_SAVE"},
    )
    bpy.types.WindowManager.ai_scene_assistant_mmd_model = StringProperty(
        name="MMD Model (.pmx/.pmd)", subtype="FILE_PATH", options={"SKIP_SAVE"},
    )
    bpy.types.WindowManager.ai_scene_assistant_mmd_motion = StringProperty(
        name="MMD Motion (.vmd)", subtype="FILE_PATH", options={"SKIP_SAVE"},
    )
    bpy.app.handlers.load_pre.append(_load_pre)
    bpy.app.handlers.load_post.append(_load_post)
    bpy.app.handlers.save_post.append(_save_post)
    _schedule_magpie_catalog()


def unregister():
    global _magpie
    if bpy.app.timers.is_registered(_auto_magpie_catalog):
        bpy.app.timers.unregister(_auto_magpie_catalog)
    _load_pre(None)
    _base_url_changed(None, None)
    bpy.app.handlers.load_pre.remove(_load_pre)
    bpy.app.handlers.load_post.remove(_load_post)
    bpy.app.handlers.save_post.remove(_save_post)
    del bpy.types.WindowManager.ai_scene_assistant_show_settings
    del bpy.types.WindowManager.ai_scene_assistant_show_history
    del bpy.types.WindowManager.ai_scene_assistant_prompt
    del bpy.types.WindowManager.ai_scene_assistant_mmd_model
    del bpy.types.WindowManager.ai_scene_assistant_mmd_motion
    for cls in reversed(_CLASSES):
        bpy.utils.unregister_class(cls)
    bpy.app.translations.unregister(__package__)
    _magpie = _MagpieCatalog()
    _magpie_menu_strings.clear()
