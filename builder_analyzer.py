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

# АНАЛИЗАТОР ПРОЕКТА GODOT (бывшая секция 4 монолита): классы, модули,
# 3D/GUI-признаки, генерация custom.py.

# =====================================================================

import os
import re
from pathlib import Path

from builder_i18n import DEFAULT_LANG, translate
from version_map import MODULE_DEPENDENCIES, resolve_version_map

# =====================================================================
# 4. АНАЛИЗАТОР ПРОЕКТА GODOT
# =====================================================================
ASSET_MODULE_MAP = {
    ".png": ["png"],
    ".jpg": ["jpg"],
    ".jpeg": ["jpg"],
    ".webp": ["webp"],
    ".svg": ["svg"],
    ".svgz": ["svg"],
    ".ogg": ["ogg", "vorbis"],
    ".mp3": ["minimp3"],
    ".wav": [],
    ".ttf": ["freetype", "msdfgen"],
    ".otf": ["freetype", "msdfgen"],
    ".woff": ["freetype", "msdfgen"],
    ".woff2": ["freetype", "msdfgen"],
    ".json": ["jsonrpc"],
    ".xml": [],
    ".zip": ["zip"],
    ".ogv": ["theora"],
    # Импортеры текстур, добавленные по принципу «лучше лишний модуль,
    # чем сломанный экспорт»: без модуля импортер не найдется и ресурс
    # не соберется в PCK (файловая ошибка при экспорте).
    ".bmp": ["bmp"],
    ".tga": ["tga"],
    ".dds": ["dds"],
    ".hdr": ["hdr"],
    ".exr": ["tinyexr"],
    ".basis": ["basis_universal"],
    ".ktx": ["basis_universal"],
    ".fbx": ["ufbx"],
}

# Карта «модуль Godot → префиксы классов, которые он регистрирует».
# Симптом (обратная связь пользователя): AudioStreamMP3 использовался
# ТОЛЬКО в коде audio.gd (без .mp3-файла в проекте), детект по расширениям
# его не видел, модуль minimp3 отключался — и скрипт переставал парситься
# («Could not find type "AudioStreamMP3" in the current scope»), а autoload
# с этим скриптом падал при экспорте. Раньше в .gd сканировался только
# `extends X`; теперь (см. scan()) из ВСЕХ текстовых ресурсов проекта
# извлекаются ВСЕ идентификаторы-классы и сверяются с этой картой.
# Сопоставление намеренно ЩЕДРОЕ (по префиксу имени класса): ложное
# срабатывание лишь немного увеличит бинарник, а пропуск — ломает игру.
MODULE_CLASS_PREFIXES = {
    # Форматы аудио (классы стримов из одноименных модулей; сам аудио-сервер
    # в Godot 4 — core и не отключается).
    "minimp3": ("AudioStreamMP3",),
    "ogg": ("AudioStreamOggVorbis",),
    "vorbis": ("AudioStreamOggVorbis",),
    "wav": ("AudioStreamWAV",),
    # Видео (Theora), архивы, RPC-протокол.
    "theora": ("VideoStreamTheora", "VideoStreamPlayback"),
    "zip": ("ZIPPacker", "ZIPReader"),
    "jsonrpc": ("JSONRPC",),
    # Сеть: классы Multiplayer* из module_multiplayer.
    "multiplayer": ("MultiplayerAPI", "MultiplayerPeer", "MultiplayerSpawner",
                    "MultiplayerSynchronizer", "SceneMultiplayer",
                    "SceneReplicationConfig", "SceneRPCInterface"),
    "websocket": ("WebSocketPeer", "WebSocket"),
    "webrtc": ("WebRTCDataChannel", "WebRTCPeerConnection"),
    "upnp": ("UPNP", "UPnP", "UPnPDevice", "UPNPDevice"),
    # Шум: FastNoiseLite и семейство Noise* (module_noise).
    "noise": ("Noise", "FastNoiseLite", "NoiseTexture"),
    # Камеры (module_camera): ПОЛНЫЕ имена, а не префикс «Camera» —
    # Camera3D/Camera2D живут в core и не должны включать модуль.
    "camera": ("CameraFeed", "CameraServer", "CameraTexture"),
    # TLS/криптография (module_mbedtls регистрирует классы Crypto*/TLS*).
    "mbedtls": ("Crypto", "CryptoKey", "HMACContext", "X509Certificate",
                "TLS", "StreamPeerTLS", "PacketPeerTLS"),
    # XR: полный список вместо префикса «XR», чтобы не ловить случайные
    # идентификаторы. (В slim-сборке openxr = "no" — см. предупреждение.)
    "xr": ("XRInterface", "XRPose", "XRServer", "XRVRS", "XRHandTracker",
           "XRBodyTracker", "XRTracker", "XRPositionalTracker", "XRCamera3D",
           "XRControllerTracker", "XRAnchorTracker"),
    "webxr": ("WebXRInterface",),
}

# КАРТА РЕИМЕНОВАНИЙ МОДУЛЕЙ (корень бага «Could not find type AudioStreamMP3»).
#
# Симптом (обратная связь, сборка 4.7.2-stable): анализатор находил класс
# AudioStreamMP3, писал в custom.py `module_minimp3_enabled = "yes"`, SCons
# отрабатывал за 6 секунд (ничего не пересобирая), а класс в шаблоне
# ОТСУТСТВОВАЛ. Причина: начиная с Godot 4.6 каталог modules/minimp3
# переименован в modules/mp3. SCons молча игнорирует несуществующий ключ
# module_minimp3_enabled (он просто не является зарегистрированной опцией),
# а реальный модуль mp3 остается выключен из-за modules_enabled_by_default =
# "no" — итого класс не регистрируется, и autoload с audio.gd падает.
# Кроме того (сверено по тегам 4.0-4.8 репозитория): modules/navigation
# разделен на navigation_2d/navigation_3d начиная с 4.5, а каталогов
# modules/wav и modules/png нет ни в одной версии 4.x — AudioStreamWAV
# и PNG всегда поддерживались ядром движка (см. core_units в
# version_map.py).
#
# РЕШЕНИЕ: анализатор хранит ЛОГИЧЕСКИЕ имена. ОСНОВНОЙ источник данных о
# версиях — файл-маппинг version_map.py (GODOT_VERSION_MAP, сверенный с
# реальными тегами репозитория); этот словарь — ЗАПАСНОЙ фоллбэк для
# логических единиц, которых нет в module_dirs выбранной записи карты.
# Как и раньше, при генерации custom.py имена сопоставляются с ФАКТИЧЕСКИМ
# содержимым modules/ кэша исходников (см. resolve_modules): для каждой
# логической единицы берется первый существующий вариант имени. Это
# работает для ЛЮБОГО тега: старый источник имеет minimp3, новый — mp3.
MODULE_DIR_CANDIDATES = {
    # Аудио: minimp3 -> mp3 (с 4.6).
    "minimp3": ("mp3", "minimp3"),
    # WAV: каталога modules/wav нет ни в одной версии 4.x — поддержка в
    # ядре (имя оставлено на случай, если модуль когда-нибудь вернут).
    "wav": ("wav",),
    # PNG: каталога modules/png нет ни в одной версии 4.x — поддержка в ядре.
    "png": ("png",),
    # Навигация: единый модуль -> navigation_2d + navigation_3d (4.5+).
    # Старое имя оставлено последним вариантом: в Godot <= 4.4 оба новых
    # каталога отсутствуют, а единый modules/navigation включается как есть.
    "navigation": ("navigation_2d", "navigation_3d", "navigation"),
}

# Классы для ПОСТ-ПРОВЕРКИ собранного шаблона (см. collect_probe_classes).
# В отличие от ЩЕДРОГО префиксного сопоставления выше, здесь перечислены
# ТОЛЬКО реальные имена классов Godot 4: точное совпадение токена с одним
# из них добавляет класс в проверку. Префиксы вроде "TLS" или "WebSocket"
# сюда не попали намеренно — таких классов не существует, и проверка
# выдавала бы ложную тревогу на каждое упоминание слова в комментарии.
MODULE_PROBE_CLASSES = {
    "minimp3": ("AudioStreamMP3",),
    "ogg": ("AudioStreamOggVorbis",),
    "vorbis": ("AudioStreamOggVorbis",),
    "wav": ("AudioStreamWAV",),
    "zip": ("ZIPPacker", "ZIPReader"),
    "jsonrpc": ("JSONRPC",),
    "multiplayer": ("SceneMultiplayer", "MultiplayerSpawner",
                    "MultiplayerSynchronizer", "SceneReplicationConfig"),
    "websocket": ("WebSocketPeer",),
    "webrtc": ("WebRTCPeerConnection", "WebRTCDataChannel"),
    "upnp": ("UPnP", "UPnPDevice"),
    "noise": ("Noise", "FastNoiseLite"),
    "camera": ("CameraFeed", "CameraServer", "CameraTexture"),
    "mbedtls": ("Crypto", "CryptoKey", "HMACContext", "X509Certificate",
                "StreamPeerTLS", "PacketPeerTLS", "TLSOptions"),
    # theora включен: модуль существует во ВСЕХ проверенных тегах 4.x
    # (4.0-4.8, см. version_map.py), а его зависимости ogg+vorbis
    # анализатор добавляет сам (MODULE_DEPENDENCIES в version_map.py).
    # XR не включен: openxr в slim всегда "no" (по XR есть отдельное
    # предупреждение сканера) — эти классы отсутствуют в slim-шаблоне
    # независимо от конфига сборки.
    "theora": ("VideoStreamTheora",),
}

# Все реальные классы из MODULE_PROBE_CLASSES одной пачкой.
ALL_PROBE_CLASSES = {
    cls for classes in MODULE_PROBE_CLASSES.values() for cls in classes
}

# Префиксы, по которым из токенов проекта вычисляется XR-предупреждение
# (slim-сборка всегда openxr = "no"; для XR нужен полный шаблон).
XR_TOKEN_PREFIXES = ("XR", "WebXR")

# Файлы, из которых извлекаются идентификаторы классов: скрипты, сцены,
# ресурсы, конфиги и .import-файлы (в них тоже мелькают имена типов).
TOKEN_SCAN_EXTS = {".gd", ".tscn", ".tres", ".godot", ".import", ".cfg"}

# Базовый набор логических модулей 2D-slim. PNG и WAV сюда НЕ входят:
# каталогов modules/png и modules/wav нет ни в одной версии Godot 4.x —
# оба формата поддерживаются ядром движка (см. core_units в
# version_map.py), включать для них нечего. Логическая единица "png"
# добавляется из ASSET_MODULE_MAP при наличии .png-файлов (ради
# информационной строки в логе), "wav" — при использовании AudioStreamWAV
# в коде.
CORE_2D_MODULES = {
    "gdscript",
    "text_server_fb",
    "freetype",
    "svg",
    "webp",
    "regex",
    "godot_physics_2d",
    "glslang",
}

# =====================================================================
# ДЕТЕКТ НЕОБХОДИМОСТИ text_server_adv (HarfBuzz)
# =====================================================================
# text_server_fb (Fallback) не поддерживает OpenType-шейпинг: кернинг по
# таблицам GPOS/legacy-kern теряется («слипшиеся» буквы в дизайнерских
# шрифтах вроде Kelly Slab), а письменности типа арабской вязи или тайского
# отображаются неверно. text_server_adv (HarfBuzz+ICU) это умеет, но
# добавляет к бинарнику заметный объем. Детект без сторонних библиотек:
#
# 1. Шрифты (.ttf/.otf/.woff/.woff2): каталог таблиц sfnt в заголовке
#    файла содержит 4-байтовые теги таблиц. Наличие GPOS (позиционирование
#    глифов / кернинг) или kern (legacy-кернинг TrueType) означает, что
#    Fallback исказит межбуквенные интервалы — нужен Advanced. (GSUB —
#    лигатуры — фиксируется, но НЕ триггерит: потеря лигатуры «fi»
#    косметична, а GSUB есть почти в каждом современном шрифте — триггер
#    по нему сделал бы Fallback бесполезным.)
# 2. Тексты проекта (.gd/.csv/.po/.tscn/...): кодовые точки письменностей,
#    требующих шейпинга/BiDi (арабский, иврит, деванагари, тайский, CJK,
#    хангыль и др.), ZWJ и комбинируемые диакритики.
# 3. project.godot: internationalization/rendering/text_driver="Advanced".
# 4. Скрипты: прямая работа с TextServer API.
FONT_EXTS = {".ttf", ".otf", ".woff", ".woff2"}

# Файлы, текст которых проверяется на «сложные» письменности (надмножество
# TOKEN_SCAN_EXTS: к сценариям/сценам добавляются локализация и данные).
SCRIPT_TEXT_EXTS = TOKEN_SCAN_EXTS | {".csv", ".po", ".pot", ".txt", ".json"}

# Лимит размера файла для скана письменностей (скорость скана больших
# текстовых данных; .gd/.tscn/.tres — вне лимита, там ищутся классы).
SCRIPT_SCAN_FILE_LIMIT = 2 * 1024 * 1024

# Диапазоны Unicode, требующие сложного шейпинга/BiDi. Имя — для
# человекочитаемой причины в логе.
COMPLEX_SCRIPT_RANGES = (
    (0x0300, 0x036F, "Combining marks"),
    (0x0590, 0x05FF, "Hebrew"),
    (0x0600, 0x06FF, "Arabic"),
    (0x0750, 0x077F, "Arabic Supplement"),
    (0x08A0, 0x08FF, "Arabic Extended-A"),
    (0x0900, 0x097F, "Devanagari"),
    (0x0980, 0x09FF, "Bengali"),
    (0x0A00, 0x0A7F, "Gurmukhi"),
    (0x0A80, 0x0AFF, "Gujarati"),
    (0x0B00, 0x0B7F, "Oriya"),
    (0x0B80, 0x0BFF, "Tamil"),
    (0x0C00, 0x0C7F, "Telugu"),
    (0x0C80, 0x0CFF, "Kannada"),
    (0x0D00, 0x0D7F, "Malayalam"),
    (0x0D80, 0x0DFF, "Sinhala"),
    (0x0E00, 0x0E7F, "Thai"),
    (0x0E80, 0x0EFF, "Lao"),
    (0x1000, 0x109F, "Myanmar"),
    (0x1100, 0x11FF, "Hangul Jamo"),
    (0x1780, 0x17FF, "Khmer"),
    (0x3040, 0x30FF, "Kana"),
    (0x3400, 0x4DBF, "CJK Ext-A"),
    (0x4E00, 0x9FFF, "CJK"),
    (0xAC00, 0xD7AF, "Hangul"),
    (0xF900, 0xFAFF, "CJK Compatibility"),
    (0x20000, 0x2FA1F, "CJK Ext-B"),
)
ZWJ_CODEPOINT = 0x200D


def _build_complex_script_re():
    parts = [f"{chr(lo)}-{chr(hi)}" for lo, hi, _ in COMPLEX_SCRIPT_RANGES]
    parts.append(chr(ZWJ_CODEPOINT))
    return re.compile("[" + "".join(parts) + "]")


COMPLEX_SCRIPT_RE = _build_complex_script_re()


def _script_name(ch: str) -> str:
    cp = ord(ch[0])
    if cp == ZWJ_CODEPOINT:
        return "ZWJ (emoji)"
    for lo, hi, name in COMPLEX_SCRIPT_RANGES:
        if lo <= cp <= hi:
            return name
    return "Unicode"


# Типографические таблицы sfnt, по которым ищем необходимость HarfBuzz.
SFNT_TYPO_TAGS = (b"GPOS", b"GSUB", b"kern")


def _sfnt_typo_tables(path) -> set:
    """Множество типографических таблиц шрифта (GPOS/GSUB/kern).

    Разбирает каталог таблиц sfnt (ttf/otf/ttc/woff) без сторонних
    библиотек: 4-байтовые теги таблиц лежат в первых сотнях байтов файла.
    WOFF2 хранит каталог в сжатом виде — для него (и для нестандартных
    заголовков) выполняется побайтовый поиск сигнатур по файлу.
    """
    data = Path(path).read_bytes()[:65536]
    tags = set()

    def _collect_byte_scan():
        for t in SFNT_TYPO_TAGS:
            if t in data:
                tags.add(t.decode("ascii"))

    try:
        sig = data[:4]
        if sig in (b"\x00\x01\x00\x00", b"OTTO", b"true"):
            num = int.from_bytes(data[4:6], "big")
            for i in range(min(num, 100)):
                off = 12 + i * 16
                if off + 4 > len(data):
                    break
                tags.add(data[off:off + 4].decode("latin-1", "ignore"))
        elif sig == b"ttcf":
            # Коллекция шрифтов: разбираем первый шрифт.
            if int.from_bytes(data[8:12], "big") >= 1:
                fo = int.from_bytes(data[12:16], "big")
                if fo + 6 <= len(data):
                    num = int.from_bytes(data[fo + 4:fo + 6], "big")
                    for i in range(min(num, 100)):
                        off = fo + 12 + i * 16
                        if off + 4 <= len(data):
                            tags.add(data[off:off + 4].decode("latin-1", "ignore"))
        elif sig == b"wOFF":
            num = int.from_bytes(data[12:14], "big")
            for i in range(min(num, 200)):
                off = 44 + i * 20
                if off + 4 <= len(data):
                    tags.add(data[off:off + 4].decode("latin-1", "ignore"))
        else:
            # WOFF2 и неизвестные форматы: побайтовый поиск сигнатур.
            _collect_byte_scan()
    except Exception:
        # Битый/нестандартный заголовок — последний шанс: поиск по байтам.
        _collect_byte_scan()

    return {t for t in tags if t in ("GPOS", "GSUB", "kern")}


class ProjectAnalyzer:
    def __init__(self, project_dir: Path, lang: str = DEFAULT_LANG,
                 godot_tag: str = ""):
        self.project_dir = project_dir
        # Язык сообщений анализатора: наследуется от GUI или воркера.
        self.lang = lang
        # Тег исходников Godot (например "4.7.2-stable"): по нему выбирается
        # запись карты версий (version_map.GODOT_VERSION_MAP) при резолвинге
        # имен модулей — в том числе в dry-run, до скачивания исходников.
        self.godot_tag = godot_tag
        # Ключ карты, примененный при последнем resolve_modules (для сводки).
        self.version_map_key = None
        self.used_classes = set()
        # Все идентификаторы-классы, найденные в текстовых ресурсах
        # (скрипты, сцены, ресурсы, конфиги) — для сопоставления с модулями.
        self.used_tokens = set()
        # Глобальные классы САМОГО проекта (объявления `class_name X` в .gd):
        # ClassDB о них не знает, поэтому при сборе списка для проверки
        # шаблона они исключаются, иначе каждая проверка была бы ложной
        # тревогой («MyPlayer» не зарегистрирован в движке — и не должен).
        self.user_class_names = set()
        self.enabled_modules = set(CORE_2D_MODULES)
        # Откуда взялся каждый логический модуль: "class" — из кода/сцен
        # (MODULE_CLASS_PREFIXES, критично для работы игры), "asset" — из
        # файлов ресурсов (отсутствие модуля ломает только импорт ресурса).
        # Используется resolve_modules, чтобы пропажа модуля из-за
        # переименования/слияния в core звучала как ошибка для классов
        # и как заметка — для ресурсов.
        self.module_sources = {}
        self.uses_3d = False
        self.uses_nav_2d = False
        self.uses_advanced_gui = False
        self.uses_xr = False
        self.renderer = "gl_compatibility"
        # --- Детект текстового сервера (text_server_adv / text_server_fb) ---
        # Режим выбора: "auto" (по шрифтам/письменностям/настройкам),
        # "fb" или "adv" (принудительно, выбор в GUI).
        self.text_server_mode = "auto"
        # Итоговый выбор ("fb"/"adv") и причины — для лога и сводки сборки.
        self.text_server_final = None
        self.text_server_reasons = []
        # Найденные шрифты проекта, «сложные» письменности и прямая работа
        # с TextServer API — триггеры Advanced.
        self.font_files = []
        self.script_hits = set()
        self.uses_textserver_api = False
        # Значение internationalization/rendering/text_driver из project.godot
        # (пусто — настройка не задана, движок выбирает сам).
        self.text_driver_setting = ""

    def scan(self, log_fn=print):
        log_fn(translate(self.lang, "log_scan_start", path=str(self.project_dir)))
        self._parse_project_godot()
        class_pattern = re.compile(r'type="([A-Za-z0-9_]+)"')
        extends_pattern = re.compile(r'extends\s+([A-Za-z0-9_]+)')
        # Глобальные классы проекта: `class_name X` (в т.ч. однострочное
        # `class_name X extends Y`). Нужны, чтобы не путать собственные
        # классы пользователя с классами движка при проверке шаблона.
        classname_pattern = re.compile(r'^\s*class_name\s+([A-Za-z0-9_]+)', re.MULTILINE)
        # Любой «классоподобный» идентификатор: с большой буквы, целиком
        # по границам слова. Сюда попадают и ложные токены — не страшно:
        # они используются только для ЩЕДРОГО сопоставления с модулями.
        token_pattern = re.compile(r'\b[A-Z][A-Za-z0-9_]*\b')
        advanced_gui_nodes = {
            "GraphEdit", "GraphNode", "Tree", "CodeEdit", "TextEdit",
            "ColorPicker", "ColorPickerButton", "FileDialog", "RichTextLabel",
        }

        for root, dirs, files in os.walk(self.project_dir):
            dirs[:] = [d for d in dirs if d != ".godot"]
            for file in files:
                fpath = Path(root) / file
                ext = fpath.suffix.lower()
                if ext in ASSET_MODULE_MAP:
                    for mod in ASSET_MODULE_MAP[ext]:
                        self.enabled_modules.add(mod)
                        self.module_sources.setdefault(mod, "asset")
                if ext in FONT_EXTS:
                    self.font_files.append(fpath)
                if ext in SCRIPT_TEXT_EXTS:
                    # Крупные текстовые данные (> 2 МБ: выгрузки, глоссарии)
                    # не несут новой информации о письменностях — пропуск ради
                    # скорости скана. Для .gd/.tscn/.tres и т.п.
                    # (TOKEN_SCAN_EXTS) лимит НЕ применяется — там ищутся
                    # классы.
                    if ext not in TOKEN_SCAN_EXTS:
                        try:
                            if fpath.stat().st_size > SCRIPT_SCAN_FILE_LIMIT:
                                continue
                        except OSError:
                            continue
                    try:
                        content = fpath.read_text(encoding="utf-8", errors="ignore")
                        self.used_tokens.update(token_pattern.findall(content))
                        if ext in {".tscn", ".tres"}:
                            self.used_classes.update(class_pattern.findall(content))
                        elif ext == ".gd":
                            self.used_classes.update(extends_pattern.findall(content))
                            self.user_class_names.update(classname_pattern.findall(content))
                            # Прямая работа с TextServer API — однозначный
                            # триггер text_server_adv (см. _decide_text_server).
                            if "TextServer" in content or "string_get_word_breaks" in content:
                                self.uses_textserver_api = True
                        # Письменности, требующие шейпинга/BiDi (HarfBuzz).
                        m = COMPLEX_SCRIPT_RE.search(content)
                        if m:
                            self.script_hits.add(_script_name(m.group(0)))
                    except Exception:
                        pass

        for cls in self.used_classes:
            if cls.endswith("3D") or cls in {"MeshInstance3D", "Camera3D", "WorldEnvironment", "DirectionalLight3D"}:
                self.uses_3d = True
            if cls in advanced_gui_nodes:
                self.uses_advanced_gui = True

        # Любой класс Navigation* (2D или 3D) требует module_navigation:
        # например NavigationRegion3D/NavigationMesh из .tres или кода.
        if any(c.startswith("Navigation") for c in self.used_classes | self.used_tokens):
            self.enabled_modules.add("navigation")
            self.module_sources.setdefault("navigation", "class")
            if any("2D" in c for c in self.used_classes if c.startswith("Navigation")):
                self.uses_nav_2d = True

        # Модули по использованным классам (префиксное сопоставление).
        # ИСПРАВЛЕНИЕ AudioStreamMP3: раньше классы из .gd-кода вообще не
        # участвовали в детекте (только `extends`), из-за чего модуль
        # формата аудио молча отключался при загрузке звука из кода.
        for mod, prefixes in MODULE_CLASS_PREFIXES.items():
            if any(tok.startswith(p) for tok in self.used_tokens for p in prefixes):
                self.enabled_modules.add(mod)
                self.module_sources[mod] = "class"

        # 3D-физика: раньше подключался только godot_physics_2d (в ядре 2D),
        # и 3D-проект получал шаблон без тел/коллизий. Сейчас — симметрично.
        if self.uses_3d:
            self.enabled_modules.add("godot_physics_3d")

        # Зависимости модулей (vorbis -> ogg, theora -> ogg + vorbis —
        # сверено с config.py самих модулей Godot): включенный модуль без
        # зависимости Godot молча не соберет (can_build), и классы снова
        # пропадут из шаблона.
        self._expand_module_dependencies(log_fn)

        # Текстовый сервер: авто-детект по шрифтам/письменностям/настройкам
        # проекта (GPOS/kern в шрифте -> HarfBuzz обязателен) либо
        # принудительный выбор в GUI.
        self._decide_text_server(log_fn)

        # XR в slim-сборке не поддерживается (openxr = "no"): предупреждаем,
        # чтобы разработчик не искал причину «пустого» XR в своем коде.
        xr_hits = sorted({
            tok for tok in self.used_tokens if tok.startswith(XR_TOKEN_PREFIXES)
        })
        if xr_hits:
            self.uses_xr = True
            log_fn(translate(
                self.lang, "log_scan_xr_warn", classes=", ".join(xr_hits[:6])
            ))

        log_fn(translate(
            self.lang, "log_scan_summary",
            classes=len(self.used_classes),
            uses_3d=self.uses_3d,
            nav2d=self.uses_nav_2d,
            adv_gui=self.uses_advanced_gui,
        ))
        log_fn(translate(self.lang, "log_scan_modules", modules=", ".join(sorted(self.enabled_modules))))

    def _parse_project_godot(self):
        pg = self.project_dir / "project.godot"
        if not pg.exists():
            return
        text = pg.read_text(encoding="utf-8", errors="ignore")
        m = re.search(r'rendering_method(?:\.mobile)?="([^"]+)"', text)
        if m:
            self.renderer = m.group(1)
        # Явный выбор текстового драйвера в настройках проекта: "Advanced"
        # требует HarfBuzz (text_server_adv), "Fallback" наоборот разрешает
        # сэкономить. Пусто — настройка не задана, движок выбирает сам.
        # В project.godot ключ пишется ВНУТРИ секции [internationalization]
        # коротким именем "rendering/text_driver", поэтому допускаем обе
        # формы: короткую (в секции) и полный путь на одной строке.
        m = re.search(r'^internationalization/rendering/text_driver\s*=\s*"([^"]*)"', text, re.MULTILINE)
        if not m:
            m = re.search(r'^rendering/text_driver\s*=\s*"([^"]*)"', text, re.MULTILINE)
        if m:
            self.text_driver_setting = m.group(1)

    def collect_probe_classes(self) -> set:
        """Классы, которые ДОЛЖНЫ быть в собранном шаблоне (точный список).

        Ответ на запрос «собери все возможные конфигурации, чтоб ошибки
        типа 'Could not find type AudioStreamMP3' не было»: после сборки
        воркер запускает шаблон headless и проверяет через ClassDB каждый
        класс из этого списка. Список собирается ТОЛЬКО из надежных
        источников нативных классов:

        1. type="X" из .tscn/.tres — загрузчик откажется грузить сцену,
           если X не зарегистрирован;
        2. extends X из .gd минус глобальные классы самого проекта
           (class_name) минус классы редактора (Editor*) — они есть только
           в редакторном бинарнике и в шаблон не входят легально;
        3. точные имена классов из MODULE_PROBE_CLASSES, найденные в любом
           тексте проекта (код, .import, конфиги) — это классы модулей,
           решение о которых принимает анализатор;
        4. Navigation*-классы из любого текста (за них отвечает
           module_navigation); фильтр отсекает слово «Navigation» само по
           себе — такое имя класса не существует, и комментарий в коде
           не должен превращаться в ложную тревогу проверки.
        """
        probe = set(self.used_classes)
        probe -= self.user_class_names
        probe -= {c for c in probe if c.startswith("Editor")}
        # Токены, совпавшие с реальными именами классов модулей: например,
        # AudioStreamMP3 из audio.gd или из type="..." в .import-файлах.
        probe |= self.used_tokens & ALL_PROBE_CLASSES
        probe |= {
            t for t in self.used_tokens
            if t.startswith("Navigation")
            and (t.endswith(("2D", "3D")) or "Mesh" in t or "Polygon" in t)
        }
        return probe

    def resolve_modules(self, src_dir=None, log_fn=None):
        """Сопоставляет логические модули с ФАКТИЧЕСКИМИ каталогами исходников.

        Возвращает отсортированный список имен каталогов modules/, которые
        нужно включить в custom.py. Именно эти имена понимает SCons —
        несуществующее имя (как module_minimp3_enabled для Godot 4.6+)
        он бы молча проигнорировал.

        Порядок решения по каждой логической единице:
          1) карта версий (version_map.GODOT_VERSION_MAP по тегу
             self.godot_tag): модуль переименован (minimp3->mp3),
             разделен (navigation->2d/3d) или обслуживается ядром
             (core_units: wav/png);
          2) живые исходники (src_dir): фактический список modules/ —
             главный арбитр, карта лишь подсказывает имена;
          3) если каталога нет, но класс(ы) единицы документированы в
             doc/classes ядра и НЕ в modules/*/doc_classes — поддержка
             встроена в ядро этой версии, модуль не нужен (информационная
             строка вместо предупреждения — ложная тревога про
             AudioStreamWAV исчезла);
          4) иначе — предупреждение о пропаже (для единиц из классов) или
             заметка (для единиц из ресурсов).

        src_dir — корень кэша исходников (уже на выбранном теге). Если
        источников еще нет (dry-run до первой сборки) — используется
        ТОЛЬКО карта версий: она знает, как звались каталоги в конкретной
        версии, поэтому превью custom.py совпадает с тем, что получится
        при сборке (раньше dry-run всегда брал новейшее имя каталога и
        для старых тегов ошибался).

        log_fn — функция вывода в лог (сигнал GUI или print): сообщения
        о карте версий, переименованиях/выпадении модулей попадают в
        интерфейс.
        """
        modules_root = Path(src_dir) / "modules" if src_dir else None
        available = set()
        if modules_root and modules_root.is_dir():
            available = {
                d for d in os.listdir(modules_root)
                if (modules_root / d).is_dir()
            }

        # Запись карты версий под тег (см. version_map.resolve_version_map).
        vkey, ventry, vnote = resolve_version_map(self.godot_tag)
        self.version_map_key = vkey
        if log_fn:
            log_fn(translate(self.lang, "log_version_map",
                             tag=self.godot_tag or "?", vkey=vkey))
            if vnote == "newer":
                log_fn(translate(self.lang, "log_version_map_newer", vkey=vkey))
            elif vnote == "older":
                log_fn(translate(self.lang, "log_version_map_older", vkey=vkey))
            elif vnote == "unknown":
                log_fn(translate(self.lang, "log_version_map_unknown", vkey=vkey))

        core_units = set(ventry.get("core_units", ()))
        version_dirs = ventry.get("module_dirs", {})

        resolved = []
        for mod in sorted(self.enabled_modules):
            # Кандидаты имени каталога: сначала карта версии, потом
            # запасной словарь, потом само логическое имя.
            vdirs = version_dirs.get(mod)
            if vdirs is None:
                candidates = MODULE_DIR_CANDIDATES.get(mod, (mod,))
            elif isinstance(vdirs, str):
                candidates = (vdirs,)
            else:
                candidates = tuple(vdirs)

            if available:
                hits = [c for c in candidates if c in available]
                if hits:
                    for name in hits:
                        if name != mod and log_fn:
                            log_fn(translate(
                                self.lang, "log_module_renamed", old=mod, new=name,
                            ))
                        resolved.append(name)
                    continue
                # Каталога нет: поддержка в ядре или реальная пропажа?
                if mod in core_units or self._core_provides_module(mod, src_dir):
                    self._log_module_core(mod, log_fn)
                    continue
                self._warn_module_absent(mod, log_fn)
                continue

            # Источников еще нет (dry-run): верим карте версий.
            if mod in core_units:
                self._log_module_core(mod, log_fn)
                continue
            name = candidates[0]
            if name != mod and log_fn:
                log_fn(translate(
                    self.lang, "log_module_renamed", old=mod, new=name,
                ))
            resolved.append(name)
        return sorted(set(resolved))

    def _log_module_core(self, mod: str, log_fn):
        """Информационная строка: поддержка единицы встроена в ядро версии."""
        if not log_fn:
            return
        classes = sorted(
            cls for m, cls_list in MODULE_PROBE_CLASSES.items()
            if m == mod for cls in cls_list
        )
        if classes:
            log_fn(translate(
                self.lang, "log_module_core_class",
                name=mod, classes=", ".join(classes[:4]),
            ))
        else:
            log_fn(translate(self.lang, "log_module_core", name=mod))

    def _core_provides_module(self, mod: str, src_dir) -> bool:
        """Живая проверка: класс(ы) логического модуля дает ЯДРО этой версии?

        Классы модулей документируются в modules/<имя>/doc_classes/*.xml,
        классы ядра — в doc/classes/*.xml. Если XML класса есть в корневом
        doc/classes и НЕ встречается ни в одном modules/*/doc_classes —
        класс предоставляется ядром, отдельный модуль не нужен. Это
        самовосстанавливающаяся проверка для тегов, которых нет в карте
        версий (новые/кастомные сборки).
        """
        classes = MODULE_PROBE_CLASSES.get(mod, ())
        if not classes or not src_dir:
            return False
        src_dir = Path(src_dir)
        core_doc = src_dir / "doc" / "classes"
        modules_root = src_dir / "modules"
        if not core_doc.is_dir():
            return False
        for cls in classes:
            if not (core_doc / f"{cls}.xml").is_file():
                continue
            provided_by_module = False
            if modules_root.is_dir():
                for d in os.listdir(modules_root):
                    if (modules_root / d / "doc_classes" / f"{cls}.xml").is_file():
                        provided_by_module = True
                        break
            if not provided_by_module:
                return True
        return False

    def _warn_module_absent(self, mod: str, log_fn):
        """Предупреждение: модуля нет ни в карте, ни в ядре этой версии."""
        if not log_fn:
            return
        classes = sorted(
            cls for m, cls_list in MODULE_PROBE_CLASSES.items()
            if m == mod for cls in cls_list
        )
        classes_txt = ", ".join(classes[:4]) if classes else ""
        if self.module_sources.get(mod) == "class" and classes_txt:
            log_fn(translate(
                self.lang, "log_module_absent_class",
                name=mod, classes=classes_txt,
            ))
        else:
            log_fn(translate(self.lang, "log_module_absent", name=mod))

    def _expand_module_dependencies(self, log_fn):
        """Добавляет зависимости включенных модулей (version_map.MODULE_DEPENDENCIES).

        Сверено с config.py самих модулей Godot: vorbis требует ogg,
        theora — ogg и vorbis. Без зависимости Godot молча пропустит
        зависимый модуль при сборке (can_build) — классы пропадут.
        """
        changed = True
        while changed:
            changed = False
            for mod, deps in MODULE_DEPENDENCIES.items():
                if mod not in self.enabled_modules:
                    continue
                for dep in deps:
                    if dep in self.enabled_modules:
                        continue
                    self.enabled_modules.add(dep)
                    self.module_sources.setdefault(dep, "dep")
                    if log_fn:
                        log_fn(translate(
                            self.lang, "log_module_deps", name=mod, deps=dep,
                        ))
                    changed = True

    def _decide_text_server(self, log_fn):
        """Выбор text_server_adv / text_server_fb (см. блок ДЕТЕКТ выше).

        Сначала собираются причины для Advanced: настройка проекта
        text_driver, таблицы GPOS/kern в шрифтах, «сложные» письменности
        в текстах, работа с TextServer API. Затем применяется режим:
        auto — по причинам; fb/adv — принудительно (с предупреждением,
        если принудительный Fallback противоречит найденным причинам).
        """
        reasons = []
        driver = (self.text_driver_setting or "").strip().lower()
        if driver == "advanced":
            reasons.append(translate(self.lang, "log_ts_reason_setting"))
        # 1. Шрифты: GPOS/kern в каталоге таблиц (проверяем до 32 шрифтов).
        for fpath in self.font_files[:32]:
            try:
                tables = _sfnt_typo_tables(fpath)
            except Exception:
                continue
            hits = sorted(tables & {"GPOS", "kern"})
            if hits:
                reasons.append(translate(
                    self.lang, "log_ts_reason_font",
                    name=fpath.name, tables="+".join(hits),
                ))
                break
        # 2. «Сложные» письменности в текстах проекта.
        if self.script_hits:
            reasons.append(translate(
                self.lang, "log_ts_reason_script",
                script=sorted(self.script_hits)[0],
            ))
        # 3. Прямая работа с TextServer API в скриптах.
        if self.uses_textserver_api:
            reasons.append(translate(self.lang, "log_ts_reason_api"))

        want_adv = bool(reasons)
        if self.text_server_mode == "adv":
            chosen = "adv"
        elif self.text_server_mode == "fb":
            chosen = "fb"
            if want_adv and log_fn:
                log_fn(translate(
                    self.lang, "log_textserver_forced_fb_warn",
                    reasons="; ".join(reasons[:2]),
                ))
        elif driver == "fallback":
            # Проект ЯВНО просит Fallback — уважаем выбор даже в auto.
            chosen = "fb"
            if want_adv and log_fn:
                log_fn(translate(
                    self.lang, "log_textserver_forced_fb_warn",
                    reasons="; ".join(reasons[:2]),
                ))
        else:
            chosen = "adv" if want_adv else "fb"

        self.enabled_modules.discard("text_server_fb")
        self.enabled_modules.discard("text_server_adv")
        self.enabled_modules.add(
            "text_server_adv" if chosen == "adv" else "text_server_fb"
        )
        self.text_server_final = chosen
        self.text_server_reasons = reasons
        if not log_fn:
            return
        if chosen == "adv":
            why = "; ".join(reasons[:2]) or translate(self.lang, "log_ts_reason_manual")
            log_fn(translate(self.lang, "log_textserver_adv_on", reasons=why))
        elif not want_adv:
            log_fn(translate(self.lang, "log_textserver_fb_ok"))

    def generate_custom_py(self, output_path: Path, build_mode: str = "release",
                           src_dir=None, log_fn=None):
        # Режим сборки (переключатель Прод/Дев в GUI): release дает
        # target=template_release (минимальный размер), debug —
        # target=template_debug (поддержка отладчика редактора Godot).
        # Именно target выбирает, какой бинарник произведет SCons; флаг
        # экспорта (--export-release/--export-debug) задает builder_workers.
        # ВАЖНО: builder_workers ДУБЛИРУЕТ target явным аргументом командной
        # строки (target=...), потому что platform/web/detect.py (get_flags)
        # форсирует template_debug для web-платформы, а SConstruct применяет
        # платформенные флаги ко всем опциям, кроме явно переданных в
        # ARGUMENTS. Строка ниже остается: без дубликата ломались
        # linuxbsd/windows, плюс dry-run fingerprint (SHA256 custom.py)
        # должен учитывать режим.
        target = "template_debug" if build_mode == "debug" else "template_release"
        lines = [
            translate(self.lang, "log_custom_py_header"),
            f'target = "{target}"',
            'debug_symbols = "no"',
            'optimize = "size"',
            'lto = "auto"',
            'accesskit = "no"',
            'd3d12 = "no"',
            'angle = "no"',
            'winrt = "no"',
            f'disable_3d = "{"no" if self.uses_3d else "yes"}"',
            f'disable_advanced_gui = "{"no" if self.uses_advanced_gui else "yes"}"',
            'deprecated = "no"',
            'openxr = "no"',
            'modules_enabled_by_default = "no"',
        ]
        if self.renderer == "gl_compatibility" and not self.uses_3d:
            lines.append('vulkan = "no"')
        # Имена модулей резолвятся по ФАКТИЧЕСКОМУ содержимому modules/
        # исходников (см. resolve_modules): minimp3 -> mp3 для 4.5+,
        # navigation -> navigation_2d/3d и т.д. Несуществующие имена SCons
        # молча игнорирует — это и было причиной "Could not find type ...".
        self.resolved_modules = self.resolve_modules(src_dir, log_fn)
        for mod in self.resolved_modules:
            lines.append(f'module_{mod}_enabled = "yes"')
        output_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
