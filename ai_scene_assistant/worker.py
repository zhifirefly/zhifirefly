# SPDX-License-Identifier: GPL-3.0-or-later

import json
import os
import shutil
import subprocess
import sys
import tempfile
from dataclasses import asdict
from pathlib import Path
from time import monotonic

import bpy

from .api import APIError, KEY_ENV


def _python_executable():
    version = f"{sys.version_info.major}.{sys.version_info.minor}"
    bin_dir = Path(bpy.utils.resource_path("LOCAL")) / "python" / "bin"
    names = ("python.exe", f"python{version}.exe") if os.name == "nt" else (f"python{version}", "python3")
    for name in names:
        candidate = bin_dir / name
        if candidate.is_file():
            return str(candidate)
    for name in (*names, "python3", "python"):
        candidate = shutil.which(name)
        if candidate and Path(candidate).resolve().parent.name.lower() != "windowsapps":
            return candidate
    raise APIError("A Python 3 executable is required. Use a Blender distribution with bundled Python or add Python 3 to PATH.")


class ModelRequest:
    def __init__(self, call, key):
        if any(not 33 <= ord(char) <= 126 for char in key):
            raise APIError("The API key contains unsupported characters")
        command = [_python_executable(), "-I", "-B", str(Path(__file__).with_name("api.py"))]
        environment = {**os.environ, KEY_ENV: key}
        flags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
        self.output = tempfile.TemporaryFile()
        try:
            with tempfile.TemporaryFile() as input_file:
                input_file.write(json.dumps(asdict(call), ensure_ascii=False).encode("utf-8"))
                input_file.seek(0)
                self.process = subprocess.Popen(
                    command, stdin=input_file, stdout=self.output, stderr=subprocess.DEVNULL,
                    env=environment, creationflags=flags,
                )
        except (OSError, ValueError):
            self.output.close()
            raise
        self.deadline = monotonic() + 75

    def result_if_ready(self):
        status = self.process.poll()
        if status is None:
            if monotonic() >= self.deadline:
                raise APIError("The model request timed out. Try again with a shorter prompt.")
            return None
        if status != 0:
            raise APIError("The model request process failed. Check Blender's Python installation.")
        self.output.seek(0)
        try:
            result = json.load(self.output)
        except (ValueError, OSError) as error:
            raise APIError("The model request process returned an unreadable response") from error
        if "error" in result:
            error = result["error"]
            raise APIError(error["message"], status=error["status"], detail=error["detail"])
        return result["result"]

    def close(self):
        try:
            if self.process.poll() is None:
                self.process.kill()
                self.process.wait(timeout=0.2)
        except (ProcessLookupError, subprocess.TimeoutExpired):
            pass
        finally:
            self.output.close()
