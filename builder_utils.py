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

# УТИЛИТЫ: чистка ANSI, форматирование времени, размер каталога,
# отпечаток конфигурации сборки (бывшая секция 3 монолита). Не зависит
# от Qt и остальных модулей.

# =====================================================================

import hashlib
import json
import os
import re
import time
from pathlib import Path

# =====================================================================
# 3. УТИЛИТЫ ОЧИСТКИ И ФОРМАТИРОВАНИЯ ЛОГОВ
# =====================================================================
# ВАЖНО (исправление): прежняя регулярка `r"(?:\x1B|\033|\x9B|\[)[0-?]*[ -/]*[@-~]"`
# содержала альтернативу «голой» квадратной скобки и на деле съедала первые
# символы тегов лога: "[SCons]" превращался в "ons]", "[Git]" — в "it]",
# "[UPX]" — в "PX]". Ниже — канонический разбор ANSI-последовательностей:
#   ESC [ ... финальный байт @-~   (CSI, например "\x1b[31m")
#   ESC + одиночный байт @-~ или \ (остальные ESC-коды)
# Обычный текст в квадратных скобках больше не трогается.
ANSI_ESCAPE_RE = re.compile(r"\x1B(?:\[[0-?]*[ -/]*[@-~]|[@-Z\\-_])")
SCONS_PROGRESS_RE = re.compile(r"\[\s*(\d+)%\]|Progress:\s*(\d+)%")


def strip_ansi(text: str) -> str:
    return ANSI_ESCAPE_RE.sub("", text)


def format_duration(seconds: float) -> str:
    mins, secs = divmod(int(seconds), 60)
    hours, mins = divmod(mins, 60)
    if hours > 0:
        return f"{hours:02d}:{mins:02d}:{secs:02d}"
    return f"{mins:02d}:{secs:02d}"


def get_dir_size_mb(path: Path) -> float:
    if not path.exists():
        return 0.0
    total = 0
    for root, _, files in os.walk(path):
        for f in files:
            try:
                total += (Path(root) / f).stat().st_size
            except OSError:
                pass
    return total / (1024 * 1024)


# =====================================================================
# 3.1. ОТПЕЧАТОК КОНФИГУРАЦИИ СБОРКИ (исправление «та же ошибка после
# обновления пресета»)
# =====================================================================
# Симптом (обратная связь): пользователь обновил пресет, драй-ран показал
# правильный custom.py (с module_minimp3_enabled = "yes"), но экспортированная
# игра все равно падала с "Could not find type AudioStreamMP3". Причина:
# custom.py — это ТОЛЬКО конфиг; он превращается в классы внутри бинарника
# только после успешного «Собрать». Пока сборка не запущена, в bin/ лежит
# шаблон, собранный из СТАРОГО custom.py (без нужного модуля), и все
# экспорты продолжают пользоваться им. Теперь каждая сборка пишет в bin/
# отпечаток (SHA256) того custom.py, из которого собран бинарник, а драй-ран
# сравнивает текущий пресет с этим отпечатком и ЯВНО говорит:
# «шаблон собран из другой конфигурации — запустите „Собрать"».

# Файл состояния рядом с собранным шаблоном (в src_dir/bin/).
BUILD_STATE_FILE = ".slim_build_state.json"

# Маркер пробного скрипта проверки классов (см. BuildWorker.
# _verify_template_classes в builder_workers.py): строка вида
# "SLIM_PROBE_RESULT checked=38 missing=AudioStreamMP3,AudioStreamWAV".
PROBE_RESULT_RE = re.compile(r"SLIM_PROBE_RESULT\s+checked=(\d+)\s+missing=(.*)")


def custom_config_sha(config_text: str) -> str:
    """SHA256 текста custom.py — отпечаток конфигурации сборки."""
    return hashlib.sha256(config_text.encode("utf-8")).hexdigest()


def read_build_state(src_dir: Path) -> dict | None:
    """Читает состояние последней успешной сборки из кэша исходников.

    Возвращает dict (sha256/built_at/tag/target/docker) или None, если
    шаблон для этого каталога еще не собирали (или файл поврежден).
    """
    state_file = src_dir / "bin" / BUILD_STATE_FILE
    try:
        return json.loads(state_file.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def write_build_state(src_dir: Path, payload: dict) -> None:
    """Сохраняет отпечаток только что собранного шаблона в его bin/.

    Ошибки записи не критичны (файл служит только для диагностики):
    например, недоступная файловая система не должна ронять сборку,
    которая уже успешно завершилась.
    """
    try:
        (src_dir / "bin").mkdir(parents=True, exist_ok=True)
        state_file = src_dir / "bin" / BUILD_STATE_FILE
        payload = dict(payload)
        payload["written_at"] = time.strftime("%Y-%m-%d %H:%M:%S")
        state_file.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    except OSError:
        pass
