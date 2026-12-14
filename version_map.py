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

# КАРТА ВЕРСИЙ GODOT (файл-маппинг «тег -> настройки модулей»).
#
# ЗАЧЕМ: имена каталогов в modules/ меняются между минорными версиями
# Godot, а SCons молча игнорирует несуществующие ключи
# module_<имя>_enabled. Из-за этого slim-сборка может «успешно» пройти,
# но без нужного модуля (история бага «Could not find type
# AudioStreamMP3»: modules/minimp3 переименован в modules/mp3).
#
# Как пользоваться:
#   - для нового минорного релиза Godot достаточно добавить запись в
#     GODOT_VERSION_MAP — резолвер (resolve_version_map) и
#     ProjectAnalyzer.resolve_modules подхватят её сами;
#   - данные сверены с фактическим содержимым каталога modules/ тегов
#     4.0 / 4.2 / 4.3 / 4.4.1 / 4.5 / 4.6.3 / 4.7.2 / 4.8 репозитория
#     godotengine/godot (поле "verified" у каждой записи);
#   - карта — это ПРИОРИТЕТ для dry-run (когда исходники еще не скачаны)
#     и подсказка о переименованиях; при реальной сборке фактический
#     состав modules/ кэша источников все равно проверяется напрямую,
#     поэтому ошибка в карте не ломает сборку, а лишь меняет текст лога.
#
# Проверенные границы версий:
#   Godot 4.6+: modules/minimp3 переименован в modules/mp3
#               (в 4.5 еще minimp3, в 4.6.3 уже mp3);
#   Godot 4.5+: единый modules/navigation разделен на navigation_2d и
#               navigation_3d (в 4.4.1 еще navigation);
#   WAV (AudioStreamWAV) и PNG: каталогов modules/wav и modules/png нет
#               НИ В ОДНОЙ проверенной версии Godot 4.x — оба формата
#               поддерживаются ядром движка, отдельный модуль им не
#               нужен (класс AudioStreamWAV документирован в
#               doc/classes/, а не в modules/*/doc_classes/);
#   modules/ogg + modules/vorbis: два самостоятельных модуля; vorbis
#               зависит от ogg (module_add_dependencies в config.py);
#   modules/theora: есть во всех проверенных 4.x, зависит от ogg и
#               vorbis (тоже module_add_dependencies).

import re

# =====================================================================
# 1. КАРТА «МИНОРНАЯ ВЕРСИЯ -> СОСТОЯНИЕ МОДУЛЕЙ»
# =====================================================================
# Формат записи:
#   "module_dirs"  — логическое имя анализатора -> фактическое имя
#                    каталога modules/ в ЭТОЙ версии (строка или кортеж,
#                    если логический модуль разделен на несколько
#                    каталогов). Логические единицы, которых здесь нет,
#                    резолвятся по своему имени как есть.
#   "core_units"   — логические единицы, которые в этой версии
#                    обслуживаются ЯДРОМ движка: каталога modules/ нет,
#                    включать ничего не нужно, ключ в custom.py не
#                    пишется. Наличие классов/формата в ядре дополнительно
#                    проверяется по живым исходникам (doc/classes).
#   "verified"     — тег, по которому данные сверены фактически.
GODOT_VERSION_MAP = {
    "4.8": {
        "module_dirs": {
            "minimp3": "mp3",
            "navigation": ("navigation_2d", "navigation_3d"),
        },
        "core_units": ("wav", "png"),
        "verified": "4.8-stable",
    },
    "4.7": {
        "module_dirs": {
            "minimp3": "mp3",
            "navigation": ("navigation_2d", "navigation_3d"),
        },
        "core_units": ("wav", "png"),
        "verified": "4.7.2-stable",
    },
    "4.6": {
        "module_dirs": {
            "minimp3": "mp3",
            "navigation": ("navigation_2d", "navigation_3d"),
        },
        "core_units": ("wav", "png"),
        "verified": "4.6.3-stable",
    },
    "4.5": {
        "module_dirs": {
            # minimp3 переименован в mp3 только с 4.6: в 4.5 каталог еще
            # называется по-старому.
            "minimp3": "minimp3",
            # Навигация разделена на 2D и 3D начиная с 4.5.
            "navigation": ("navigation_2d", "navigation_3d"),
        },
        "core_units": ("wav", "png"),
        "verified": "4.5-stable",
    },
    "4.4": {
        "module_dirs": {
            "minimp3": "minimp3",
            "navigation": "navigation",
        },
        "core_units": ("wav", "png"),
        "verified": "4.4.1-stable",
    },
    "4.3": {
        "module_dirs": {
            "minimp3": "minimp3",
            "navigation": "navigation",
        },
        "core_units": ("wav", "png"),
        "verified": "4.3-stable",
    },
    "4.2": {
        "module_dirs": {
            "minimp3": "minimp3",
            "navigation": "navigation",
        },
        "core_units": ("wav", "png"),
        "verified": "4.2-stable",
    },
}

# Порядок версий от старых к новым (для резолвера).
_KNOWN_KEYS = sorted(
    GODOT_VERSION_MAP.keys(),
    key=lambda k: tuple(int(p) for p in k.split(".")),
)


def parse_version(tag: str):
    """'4.7.2-stable' -> (4, 7); 'master'/'custom' -> None.

    Берется первая пара «мажор.минор» в строке тега: 4.7.2-stable,
    4.7-stable, v4.6.1 и даже 'godot-4.5.x-custom' разбираются корректно.
    """
    m = re.search(r"(\d+)\.(\d+)", str(tag or ""))
    if not m:
        return None
    return (int(m.group(1)), int(m.group(2)))


def _key_tuple(key: str):
    return tuple(int(p) for p in key.split("."))


def resolve_version_map(tag: str):
    """Сопоставляет тег Godot с записью карты версий.

    Возвращает (ключ, запись, примечание):
      key    — ключ GODOT_VERSION_MAP (максимально близкая известная
               минорная версия, не превосходящая тег);
      entry  — сама запись карты;
      note   — "" (точное или младшее совпадение), "newer" (тег новее
               самой свежей известной версии), "older" (тег старее самой
               старой известной), "unknown" (тег без номера версии,
               например master).

    Примеры: '4.7.2-stable' -> '4.7'; '4.5.1-stable' -> '4.5';
    '4.1-stable' -> '4.2' (note="older"); '4.9-dev' -> '4.8'
    (note="newer"); 'master' -> '4.8' (note="unknown").

    Для тегов вне карты фактический состав modules/ все равно
    проверяется по живым исходникам (см. resolve_modules в
    builder_analyzer.py), поэтому фоллбэк безопасен.
    """
    v = parse_version(tag)
    newest = _KNOWN_KEYS[-1]
    oldest = _KNOWN_KEYS[0]
    if v is None:
        return newest, GODOT_VERSION_MAP[newest], "unknown"
    # Точнее тега известной версии нет, а сам тег младше всех известных —
    # берем самую старую карту и предупреждаем.
    if v < _key_tuple(oldest):
        return oldest, GODOT_VERSION_MAP[oldest], "older"
    # Самая старая известная карта, не превосходящая тег.
    chosen = None
    for key in _KNOWN_KEYS:
        if _key_tuple(key) <= v:
            chosen = key
    if chosen is None:  # недостижимо из-за проверки older, но пусть будет
        chosen = oldest
    note = ""
    if v > _key_tuple(newest):
        note = "newer"
    return chosen, GODOT_VERSION_MAP[chosen], note


# =====================================================================
# 2. ЗАВИСИМОСТИ МЕЖДУ МОДУЛЯМИ
# =====================================================================
# Сверено с config.py самих модулей (module_add_dependencies):
#   modules/vorbis/config.py:  env.module_add_dependencies("vorbis", ["ogg"])
#   modules/theora/config.py:  env.module_add_dependencies("theora", ["ogg", "vorbis"])
# Если включить зависимый модуль без его зависимости, Godot-сборка
# молча пропустит зависимый модуль (can_build) — и классы снова
# «Could not find type ...». Анализатор автоматически добавляет
# перечисленные зависимости к уже включенным модулям.
MODULE_DEPENDENCIES = {
    "vorbis": ("ogg",),
    "theora": ("ogg", "vorbis"),
}
