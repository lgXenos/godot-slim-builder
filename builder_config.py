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

# КОНФИГУРАЦИЯ И ПУТИ (бывшая секция 1 монолита, до перевода словаря).

# =====================================================================

import json
from pathlib import Path

# =====================================================================
# 1. КОНФИГ И ЛОКАЛИЗАЦИЯ (RU / EN: UI + СООБЩЕНИЯ ЛОГА)
# =====================================================================
# Локализация вынесена ВВЕРХ (раньше была секция 2): bootstrap-сообщения
# из секции 2 печатаются ДО импорта PySide6, и им уже нужен переводчик.
SCRIPT_DIR = Path(__file__).resolve().parent
VENV_DIR = SCRIPT_DIR / ".venv"
CONFIG_FILE = SCRIPT_DIR / "builder_config.json"
CACHE_DIR = SCRIPT_DIR / "godot_source_cache"

# Emscripten SDK (платформа web) живет ВНУТРИ кэш-папки приложения:
# одно место для всего, что скачивает и создает билдер, — никаких
# отдельных папок рядом с кодом. «Удалить весь кэш» сносит и emsdk
# вместе с исходниками; это штатно — при следующей web-сборке аудит
# сам обнаружит отсутствие тулчейна и предложит «Установить emsdk
# сейчас» (после установки сборка стартует автоматически).
EMSDK_DIR = CACHE_DIR / "emsdk"

# Язык по умолчанию — английский (п.4 ТЗ).
DEFAULT_LANG = "en"

# Имя Docker-образа для сборки Linux-шаблонов со старым GLIBC.
# ДОЛЖНО совпадать с image: в docker-compose.yml (п.1–2 ТЗ Docker).
# ubuntu:20.04 несет GLIBC 2.31 — бинарник запускается и на 22.04 (2.35),
# и на 24.04 (2.38), и на более старых дистрибутивах.
DOCKER_IMAGE = "godot-slim-builder:20.04"


def _read_ui_lang_early() -> str:
    """Читает ui_lang из builder_config.json до импорта PySide6.

    Нужен только для bootstrap-сообщений (venv/pip), которые печатаются
    в консоль ещё до старта GUI. Ошибки чтения конфига не критичны.
    """
    try:
        data = json.loads(CONFIG_FILE.read_text(encoding="utf-8"))
        lang = data.get("ui_lang", DEFAULT_LANG)
        return lang if lang in ("ru", "en") else DEFAULT_LANG
    except Exception:
        return DEFAULT_LANG


UI_LANG = _read_ui_lang_early()
