#!/usr/bin/env python3
# Copyright 2026 lgXenos(aka RomanSh) Godot Slim 2D Builder Contributors
# SPDX-License-Identifier: Apache-2.0
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.


# =====================================================================

# ПАРСЕР EXPORT_PRESETS.CFG (бывшая секция 5 монолита): пресеты,
# маппинг платформ на SCons, определение тега по бинарнику Godot.

# =====================================================================

import re
import subprocess
from pathlib import Path

# =====================================================================
# 5. ПАРСЕР EXPORT_PRESETS.CFG
# =====================================================================
def parse_export_presets(project_dir: Path):
    cfg_path = project_dir / "export_presets.cfg"
    if not cfg_path.exists():
        return []
    text = cfg_path.read_text(encoding="utf-8", errors="ignore")
    presets = []
    current = None
    in_options = False

    for raw_line in text.splitlines():
        line = raw_line.strip()
        if line.startswith("[preset.") and not line.endswith(".options]"):
            if current:
                presets.append(current)
            idx = line.replace("[preset.", "").replace("]", "")
            current = {"index": idx, "name": f"Preset {idx}", "platform": "", "export_path": ""}
            in_options = False
        elif line.startswith("[preset.") and line.endswith(".options]"):
            in_options = True
        elif current and not in_options and "=" in line:
            k, v = line.split("=", 1)
            k = k.strip()
            v = v.strip().strip('"')
            if k == "name":
                current["name"] = v
            elif k == "platform":
                current["platform"] = v
            elif k == "export_path":
                current["export_path"] = v
        elif current and in_options and "=" in line:
            k, v = line.split("=", 1)
            k = k.strip()
            v = v.strip().strip('"')
            # Вариант web-сборки: экспортёр Web ищет шаблон по
            # variant/thread_support пресета (web_release.zip —
            # threads=yes / web_nothreads_release.zip — threads=no).
            # Значение по умолчанию в редакторе Godot — false (nothreads),
            # поэтому SCons для web собираем ровно этот вариант: иначе
            # экспортированная игра с threads-шаблоном падает в браузере
            # без COOP/COEP заголовков.
            if k == "variant/thread_support":
                current["thread_support"] = v.lower() in ("true", "1", "yes")
            elif k == "variant/extensions_support":
                current["extensions_support"] = v.lower() in ("true", "1", "yes")

    if current:
        presets.append(current)
    return presets


def map_godot_platform_to_scons(godot_platform: str):
    p = godot_platform.lower()
    if "linux" in p:
        return "linuxbsd"
    if "windows" in p:
        return "windows"
    if "web" in p or "html" in p:
        return "web"
    if "mac" in p:
        return "macos"
    if "android" in p:
        return "android"
    return None


def detect_godot_git_tag(godot_bin: str) -> str:
    if not godot_bin or not Path(godot_bin).exists():
        return ""
    try:
        out = subprocess.check_output([godot_bin, "--version"], text=True, timeout=5).strip()
        m = re.match(r"^(\d+\.\d+(?:\.\d+)?)\.(stable|dev\d*|beta\d*|rc\d*)", out)
        if m:
            ver, stage = m.group(1), m.group(2)
            if stage == "dev":
                return "master"
            return f"{ver}-{stage}"
    except Exception:
        pass
    return ""
