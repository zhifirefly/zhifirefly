# SPDX-License-Identifier: GPL-3.0-or-later

import importlib.util
import json
import sys
from pathlib import Path

import bpy


def _transcript(turns):
    return json.dumps([(prompt, plan.reply, plan.actions) for prompt, plan in turns], sort_keys=True)


def main():
    for addon in bpy.context.preferences.addons:
        if addon.module.rsplit(".", 1)[-1] != "ai_scene_assistant":
            continue
        loaded = sys.modules.get(addon.module)
        if loaded is not None and hasattr(loaded, "_chats"):
            break
    else:
        print("AI Scene Assistant is not enabled in this Blender session.")
        return
    if hasattr(loaded, "_history_store"):
        print("This version of AI Scene Assistant already saves its conversations.")
        return

    source = Path(__file__).resolve().parents[1] / "ai_scene_assistant" / "history.py"
    spec = importlib.util.spec_from_file_location(f"{addon.module}._history_recovery", source)
    history = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(history)
    store = history.HistoryStore(Path(bpy.utils.user_resource("CONFIG")) / "ai_scene_assistant" / "history.sqlite3")
    restored = 0
    for scene in bpy.data.scenes:
        chat = loaded._chats.get(scene.session_uid)
        if chat is None or not chat.turns:
            continue
        scope = history.scene_scope(bpy.data.filepath, scene.name)
        _, latest = store.load(scope)
        if _transcript(latest) != _transcript(chat.turns):
            store.append(scope, None, chat.turns)
            restored += len(chat.turns)
    print(f"Saved {restored} previously unsaved turns from the open Blender session.")


if __name__ == "__main__":
    main()
