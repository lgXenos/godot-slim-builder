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

import os
import re
import sys
import json
import html
import time
import signal
import shutil
import subprocess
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

# Язык по умолчанию — английский (п.4 ТЗ).
DEFAULT_LANG = "en"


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

# Единый словарь строк: и для элементов интерфейса (GUI), и для сообщений
# лога (ProjectAnalyzer / BuildWorker), и для bootstrap-вывода.
# Логовые ключи сгруппированы префиксами: bs_* — bootstrap, log_* — лог,
# stat_* — строки итоговой статистики сборки.
TRANSLATIONS = {
    "ru": {
        # --- Общие / каркас окна ---
        "window_title": "Godot Slim 2D Builder",
        "grp_paths": "1. Настройки проекта и движка",
        "lbl_project_dir": "Папка проекта Godot:",
        "ph_project_dir": "Путь к папке с project.godot",
        "btn_browse": "Обзор...",
        "lbl_godot_bin": "Исполняемый файл Godot:",
        "ph_godot_bin": "Путь к редактору Godot 4",
        "lbl_git_tag": "Тег исходников (Git):",
        # п.5 ТЗ: подсказки максимально короткие, чтобы инпут тега не сжимался.
        "lbl_git_hint": "(например: 4.7-stable или master)",
        "lbl_cpu_threads": "Потоки CPU:",
        "lbl_cpu_hint": " / {total}",
        "grp_presets": "2. Пресеты сборки (из export_presets.cfg)",
        "btn_refresh_presets": "Обновить список пресетов",
        "btn_open_builds": "Открыть папку билдов",
        "btn_clean_cache": "Очистить кэш сборки",
        # Единица размера для суффикса кнопки очистки кэша (п.6 ТЗ).
        "unit_mb": "МБ",
        "chk_upx": "Сжать бинарник через UPX (если установлен и .pck вынесен отдельно)",
        "btn_analyze": "Только проверить проект (Dry Run)",
        "btn_stop": "Остановить сборку",
        "btn_build": "Собрать шаблоны и экспортировать выбранное",
        "status_ready": "Готов к работе",
        "status_running": "Выполняется сборка...",
        "status_stopping": "Остановка процессов...",
        "status_done": "Завершено",
        "status_error": "Ошибка",
        "grp_log": "Лог выполнения",
        "btn_clear_log": "Очистить лог",
        "time_prefix": "Время: ",
        # --- Диалоги ---
        "dlg_select_project": "Выберите папку с project.godot",
        "dlg_select_godot": "Выберите исполняемый файл редактора Godot",
        "msg_no_project_godot": "В выбранной папке не найден project.godot",
        "msg_no_export_presets": "Файл export_presets.cfg не найден или пуст. Настройте пресеты в редакторе Godot.",
        "preset_unsupported": "[Не поддерживается]",
        "preset_no_path": "путь не задан",
        "err_title": "Ошибка",
        "warn_title": "Внимание",
        "info_title": "Информация",
        "err_invalid_project": "Укажите корректную папку проекта Godot.",
        "warn_no_presets": "Отметьте хотя бы один пресет для сборки.",
        "cache_empty": "Папка кэша исходников пока пуста.",
        "cache_dlg_title": "Очистка кэша сборки",
        "cache_dlg_text": "Выберите режим очистки кэша (текущий размер: {size:.1f} МБ):\n\n• «Только объектные файлы» — удалит .o и .a (сохранит скачанный Git-репозиторий).\n• «Удалить весь кэш» — полностью удалит папку godot_source_cache.",
        # Вариант диалога, когда фоновый подсчет размера еще не успел выполниться.
        "cache_dlg_text_nosize": "Выберите режим очистки кэша:\n\n• «Только объектные файлы» — удалит .o и .a (сохранит скачанный Git-репозиторий).\n• «Удалить весь кэш» — полностью удалит папку godot_source_cache.",
        "cache_btn_obj": "Только объектные файлы",
        "cache_btn_all": "Удалить весь кэш",
        "cache_btn_cancel": "Отмена",
        "builds_not_found": "Папка с билдами ещё не создана. Сначала выполните сборку.",
        "tray_done_title": "Godot Slim Builder — Готово",
        "tray_done_msg": "Сборка завершена за {elapsed}!",
        "tray_err_title": "Godot Slim Builder — Ошибка",
        "tray_err_msg": "Сборка завершилась с ошибкой. Проверьте лог.",
        # --- Bootstrap (до старта GUI) ---
        "bs_check_venv": "[Bootstrap] Проверка виртуального окружения...",
        "bs_create_venv": "[Bootstrap] Создание .venv...",
        "bs_install_deps": "[Bootstrap] Установка/проверка SCons и PySide6 внутри .venv...",
        "bs_restart": "[Bootstrap] Перезапуск внутри .venv...\n",
        # --- Анализатор проекта ---
        "log_scan_start": "[Анализ] Сканирование проекта: {path}",
        "log_scan_summary": "[Анализ] Классов: {classes} | 3D: {uses_3d} | Навигация 2D: {nav2d} | Сложный GUI: {adv_gui}",
        "log_scan_modules": "[Анализ] Модули: {modules}",
        "log_custom_py_header": "# Автоматически сгенерировано Godot Slim Builder",
        # --- Сборка: git ---
        "log_git_clone": "[Git] Клонирование исходников Godot ({tag})...",
        "log_git_cache": "[Git] Используется кэш исходников: {path}",
        "log_git_failed": "[Ошибка] Git clone завершился с кодом {code}",
        # п.1 ТЗ: явное переключение на тег с подтверждением в логе.
        "log_git_checkout": "[Git] Переключение исходников на тег {tag}...",
        "log_git_checkout_ok": "[Git] Исходники на теге {tag} (коммит {commit})",
        "log_git_checkout_failed": "[Ошибка] Не удалось переключить исходники на тег {tag} (код {code}). Попробуйте очистить кэш и повторить сборку.",
        # --- Сборка: MinGW ---
        "log_mingw_missing": "[Пропуск] Для сборки под Windows из-под Linux установите пакет 'mingw-w64'. Например: sudo apt install mingw-w64",
        "log_mingw_threads": "[Ошибка] MinGW использует потоки win32 вместо posix. Выполните в терминале:\n  sudo update-alternatives --config x86_64-w64-mingw32-gcc\n  sudo update-alternatives --config x86_64-w64-mingw32-g++",
        # --- Сборка: SCons ---
        "log_preset_header": "\n=== [{idx}/{total}] Сборка пресета: {name} ({plat}) ===",
        "log_scons_run": "[SCons] Запуск ({jobs} потоков): {cmd}",
        "log_scons_note": "[SCons] Компиляция и линковка... (первая сборка займёт 5–15 мин)",
        "log_scons_failed": "[Ошибка] SCons завершился с кодом {code}",
        "log_template_missing": "[Ошибка] Не найден шаблон godot.{plat}.template_release* в {dir}",
        "log_template_ready": "[SCons] Шаблон готов: {name} ({mb} МБ)",
        # --- Экспорт и UPX ---
        "log_export_skipped": "[Пропуск экспорта] Укажите бинарник Godot и export_path в пресете для авто-упаковки.",
        "log_export_run": "[Godot Export] Упаковка игры в {path}...",
        "log_export_ok": "[Успех] Игра собрана! Размер бинарника: {mb} МБ",
        "log_upx_ext_skip": "[UPX] Пропуск: формат файла '{ext}' не поддерживается UPX.",
        "log_upx_missing": "[UPX] Утилита 'upx' не найдена в системе. Установите пакет upx-ucl / upx (например: sudo apt install upx-ucl).",
        "log_upx_pck_skip": "[UPX] Пропуск: файл .pck не найден рядом (вероятно, включен Embed PCK — UPX повредит такой файл).",
        "log_upx_run": "[UPX] Сжатие файла {name} (около 15–20 сек)...",
        "log_upx_done": "[UPX] Готово! Новый размер бинарника: {mb} МБ",
        "log_upx_error": "[UPX] Ошибка при сжатии: {err}",
        # --- Отмена и финал сборки ---
        "log_cancel_requested": "[Отмена] Запрошена остановка сборки... Завершение активного процесса...",
        "log_cancel_stopping": "[Отмена] Остановка дочерних процессов сборки...",
        "log_cancel_done": "\n=== Сборка прервана пользователем (прошло {elapsed}) ===",
        "log_all_done": "\n=== Все задачи завершены за {elapsed}! ===",
        "log_critical": "[Критическая ошибка] {err}",
        # --- Итоговая статистика (строки формируются в BuildWorker) ---
        "log_stats_header": "--- Итоговая статистика сборки ---",
        "stat_upx": "{name}: {raw} МБ -> {final} МБ после UPX (-{pct}%)",
        "stat_plain": "{name}: {final} МБ",
        "stat_template_only": "{name}: шаблон {mb} МБ (без упаковки)",
        # --- Сообщения GUI в лог ---
        "log_autodetect": "[Автоопределение] Версия Godot: {ver}",
        "log_cache_obj": "[Кэш] Удалено объектных файлов SCons: {count}. Освобождено до {mb} МБ.",
        "log_cache_all": "[Кэш] Папка {path} полностью удалена (освобождено {mb} МБ).",
        "log_preview_saved": "[Готово] Предпросмотр конфига сохранен в: {path}",
    },
    "en": {
        # --- Common / window frame ---
        "window_title": "Godot Slim 2D Builder",
        "grp_paths": "1. Project & Engine Settings",
        "lbl_project_dir": "Godot Project Folder:",
        "ph_project_dir": "Path to folder containing project.godot",
        "btn_browse": "Browse...",
        "lbl_godot_bin": "Godot Executable:",
        "ph_godot_bin": "Path to Godot 4 editor binary",
        "lbl_git_tag": "Source Tag (Git):",
        # Issue 5: hints kept as short as possible so the tag input keeps its width.
        "lbl_git_hint": "(e.g., 4.7-stable or master)",
        "lbl_cpu_threads": "CPU Threads:",
        "lbl_cpu_hint": " / {total}",
        "grp_presets": "2. Export Presets (from export_presets.cfg)",
        "btn_refresh_presets": "Refresh Presets",
        "btn_open_builds": "Open Builds Folder",
        "btn_clean_cache": "Clean Build Cache",
        # Size unit for the clean-cache button suffix (issue 6).
        "unit_mb": "MB",
        "chk_upx": "Compress binary with UPX (if installed and .pck is external)",
        "btn_analyze": "Analyze Project Only (Dry Run)",
        "btn_stop": "Stop Build",
        "btn_build": "Build Templates & Export Selected",
        "status_ready": "Ready",
        "status_running": "Building...",
        "status_stopping": "Stopping processes...",
        "status_done": "Completed",
        "status_error": "Error",
        "grp_log": "Execution Log",
        "btn_clear_log": "Clear Log",
        "time_prefix": "Time: ",
        # --- Dialogs ---
        "dlg_select_project": "Select folder containing project.godot",
        "dlg_select_godot": "Select Godot editor executable",
        "msg_no_project_godot": "project.godot was not found in the selected folder",
        "msg_no_export_presets": "export_presets.cfg not found or empty. Configure presets in Godot Editor.",
        "preset_unsupported": "[Unsupported]",
        "preset_no_path": "no export path",
        "err_title": "Error",
        "warn_title": "Warning",
        "info_title": "Information",
        "err_invalid_project": "Please specify a valid Godot project folder.",
        "warn_no_presets": "Please check at least one preset to build.",
        "cache_empty": "The source cache directory is currently empty.",
        "cache_dlg_title": "Clean Build Cache",
        "cache_dlg_text": "Select cache cleanup mode (current size: {size:.1f} MB):\n\n• 'Object Files Only' — deletes .o and .a files (keeps cloned Git sources).\n• 'Delete Entire Cache' — removes the entire godot_source_cache folder.",
        # Variant shown when the background size scan has not finished yet.
        "cache_dlg_text_nosize": "Select cache cleanup mode:\n\n• 'Object Files Only' — deletes .o and .a files (keeps cloned Git sources).\n• 'Delete Entire Cache' — removes the entire godot_source_cache folder.",
        "cache_btn_obj": "Object Files Only",
        "cache_btn_all": "Delete Entire Cache",
        "cache_btn_cancel": "Cancel",
        "builds_not_found": "Builds folder has not been created yet. Run a build first.",
        "tray_done_title": "Godot Slim Builder — Done",
        "tray_done_msg": "Build completed in {elapsed}!",
        "tray_err_title": "Godot Slim Builder — Error",
        "tray_err_msg": "Build finished with errors. Check the execution log.",
        # --- Bootstrap (before GUI starts) ---
        "bs_check_venv": "[Bootstrap] Checking virtual environment...",
        "bs_create_venv": "[Bootstrap] Creating .venv...",
        "bs_install_deps": "[Bootstrap] Installing/checking SCons and PySide6 inside .venv...",
        "bs_restart": "[Bootstrap] Restarting inside .venv...\n",
        # --- Project analyzer ---
        "log_scan_start": "[Analysis] Scanning project: {path}",
        "log_scan_summary": "[Analysis] Classes: {classes} | 3D: {uses_3d} | Nav 2D: {nav2d} | Advanced GUI: {adv_gui}",
        "log_scan_modules": "[Analysis] Modules: {modules}",
        "log_custom_py_header": "# Auto-generated by Godot Slim Builder",
        # --- Build: git ---
        "log_git_clone": "[Git] Cloning Godot sources ({tag})...",
        "log_git_cache": "[Git] Using cached sources: {path}",
        "log_git_failed": "[Error] Git clone exited with code {code}",
        # Issue 1: explicit tag switch with a visible confirmation in the log.
        "log_git_checkout": "[Git] Switching sources to tag {tag}...",
        "log_git_checkout_ok": "[Git] Sources at tag {tag} (commit {commit})",
        "log_git_checkout_failed": "[Error] Failed to switch sources to tag {tag} (exit code {code}). Try cleaning the build cache and retry.",
        # --- Build: MinGW ---
        "log_mingw_missing": "[Skip] To build for Windows from Linux, install the 'mingw-w64' package. E.g.: sudo apt install mingw-w64",
        "log_mingw_threads": "[Error] MinGW uses win32 threads instead of posix. Run in a terminal:\n  sudo update-alternatives --config x86_64-w64-mingw32-gcc\n  sudo update-alternatives --config x86_64-w64-mingw32-g++",
        # --- Build: SCons ---
        "log_preset_header": "\n=== [{idx}/{total}] Building preset: {name} ({plat}) ===",
        "log_scons_run": "[SCons] Running ({jobs} threads): {cmd}",
        "log_scons_note": "[SCons] Compiling and linking... (the first build takes 5–15 min)",
        "log_scons_failed": "[Error] SCons exited with code {code}",
        "log_template_missing": "[Error] Template godot.{plat}.template_release* not found in {dir}",
        "log_template_ready": "[SCons] Template ready: {name} ({mb} MB)",
        # --- Export and UPX ---
        "log_export_skipped": "[Skip export] Specify the Godot binary and export_path in the preset for auto-packaging.",
        "log_export_run": "[Godot Export] Packing the game to {path}...",
        "log_export_ok": "[Success] Game built! Binary size: {mb} MB",
        "log_upx_ext_skip": "[UPX] Skipping: file format '{ext}' is not supported by UPX.",
        "log_upx_missing": "[UPX] The 'upx' utility was not found on the system. Install the upx-ucl / upx package (e.g.: sudo apt install upx-ucl).",
        "log_upx_pck_skip": "[UPX] Skipping: no .pck file found next to the binary (Embed PCK is likely enabled — UPX would corrupt such a file).",
        "log_upx_run": "[UPX] Compressing {name} (about 15–20 sec)...",
        "log_upx_done": "[UPX] Done! New binary size: {mb} MB",
        "log_upx_error": "[UPX] Compression failed: {err}",
        # --- Cancel and build finalization ---
        "log_cancel_requested": "[Cancel] Build stop requested... Terminating the active process...",
        "log_cancel_stopping": "[Cancel] Stopping child build processes...",
        "log_cancel_done": "\n=== Build interrupted by user (elapsed {elapsed}) ===",
        "log_all_done": "\n=== All tasks completed in {elapsed}! ===",
        "log_critical": "[Critical error] {err}",
        # --- Build summary (strings are composed in BuildWorker) ---
        "log_stats_header": "--- Build summary ---",
        "stat_upx": "{name}: {raw} MB -> {final} MB after UPX (-{pct}%)",
        "stat_plain": "{name}: {final} MB",
        "stat_template_only": "{name}: template {mb} MB (no export)",
        # --- GUI messages into the log ---
        "log_autodetect": "[Autodetect] Godot version: {ver}",
        "log_cache_obj": "[Cache] Deleted {count} SCons object files. Freed up to {mb} MB.",
        "log_cache_all": "[Cache] Folder {path} fully removed (freed {mb} MB).",
        "log_preview_saved": "[Done] Config preview saved to: {path}",
    },
}


def translate(lang: str, key: str, **kwargs) -> str:
    """Возвращает локализованную строку по ключу.

    Fallback-цепочка: запрошенный язык -> английский -> сам ключ.
    Подстановка параметров защищена: при ошибке формата вернётся сырой текст.
    """
    text = TRANSLATIONS.get(lang, TRANSLATIONS[DEFAULT_LANG]).get(key, key)
    if kwargs:
        try:
            return text.format(**kwargs)
        except (KeyError, IndexError, ValueError):
            return text
    return text


# =====================================================================
# 2. АВТО-РАЗВЕРТЫВАНИЕ VENV И ЗАВИСИМОСТЕЙ
# =====================================================================
def ensure_venv():
    is_win = os.name == "nt"
    venv_python = VENV_DIR / ("Scripts/python.exe" if is_win else "bin/python")
    if os.path.abspath(sys.executable) != os.path.abspath(venv_python):
        print(translate(UI_LANG, "bs_check_venv"))
        if not venv_python.exists():
            print(translate(UI_LANG, "bs_create_venv"))
            subprocess.check_call([sys.executable, "-m", "venv", str(VENV_DIR)])
        print(translate(UI_LANG, "bs_install_deps"))
        subprocess.check_call([
            str(venv_python), "-m", "pip", "install", "--quiet", "--upgrade", "pip", "scons", "PySide6"
        ])
        print(translate(UI_LANG, "bs_restart"))
        os.execv(str(venv_python), [str(venv_python), __file__] + sys.argv[1:])


ensure_venv()

from PySide6.QtCore import Qt, QThread, Signal, QTimer, QUrl
from PySide6.QtGui import QFont, QTextCursor, QDesktopServices
from PySide6.QtWidgets import (
    QApplication, QMainWindow, QWidget, QVBoxLayout, QHBoxLayout, QGridLayout,
    QGroupBox, QLabel, QLineEdit, QPushButton, QCheckBox, QTextEdit,
    QFileDialog, QMessageBox, QProgressBar, QSpinBox, QSystemTrayIcon, QStyle,
    QComboBox
)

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
# 4. АНАЛИЗАТОР ПРОЕКТА GODOT
# =====================================================================
ASSET_MODULE_MAP = {
    ".png": ["png"],
    ".jpg": ["jpg"],
    ".jpeg": ["jpg"],
    ".webp": ["webp"],
    ".svg": ["svg"],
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
}

CORE_2D_MODULES = {
    "gdscript",
    "text_server_fb",
    "freetype",
    "svg",
    "png",
    "webp",
    "regex",
    "godot_physics_2d",
    "glslang",
}


class ProjectAnalyzer:
    def __init__(self, project_dir: Path, lang: str = DEFAULT_LANG):
        self.project_dir = project_dir
        # Язык сообщений анализатора: наследуется от GUI или воркера.
        self.lang = lang
        self.used_classes = set()
        self.enabled_modules = set(CORE_2D_MODULES)
        self.uses_3d = False
        self.uses_nav_2d = False
        self.uses_advanced_gui = False
        self.renderer = "gl_compatibility"

    def scan(self, log_fn=print):
        log_fn(translate(self.lang, "log_scan_start", path=str(self.project_dir)))
        self._parse_project_godot()
        class_pattern = re.compile(r'type="([A-Za-z0-9_]+)"')
        extends_pattern = re.compile(r'extends\s+([A-Za-z0-9_]+)')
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
                if ext in {".tscn", ".tres", ".gd"}:
                    try:
                        content = fpath.read_text(encoding="utf-8", errors="ignore")
                        if ext in {".tscn", ".tres"}:
                            self.used_classes.update(class_pattern.findall(content))
                        elif ext == ".gd":
                            self.used_classes.update(extends_pattern.findall(content))
                    except Exception:
                        pass

        for cls in self.used_classes:
            if cls.endswith("3D") or cls in {"MeshInstance3D", "Camera3D", "WorldEnvironment", "DirectionalLight3D"}:
                self.uses_3d = True
            if "Navigation" in cls and "2D" in cls:
                self.uses_nav_2d = True
            if cls in advanced_gui_nodes:
                self.uses_advanced_gui = True

        if self.uses_nav_2d:
            self.enabled_modules.add("navigation")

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

    def generate_custom_py(self, output_path: Path):
        lines = [
            translate(self.lang, "log_custom_py_header"),
            'target = "template_release"',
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
        for mod in sorted(self.enabled_modules):
            lines.append(f'module_{mod}_enabled = "yes"')
        output_path.write_text("\n".join(lines) + "\n", encoding="utf-8")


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


# =====================================================================
# 6. ПОТОК СБОРКИ (QTHREAD) С ПОДДЕРЖКОЙ ОСТАНОВКИ И ПРОГРЕССА
# =====================================================================
class BuildWorker(QThread):
    log_signal = Signal(str)
    progress_signal = Signal(int)
    finished_signal = Signal(bool, float, list)

    def __init__(self, project_dir: Path, godot_bin: str, tag: str, selected_presets: list,
                 use_upx: bool, jobs: int, lang: str = DEFAULT_LANG):
        super().__init__()
        self.project_dir = project_dir
        self.godot_bin = godot_bin
        self.tag = tag
        self.selected_presets = selected_presets
        self.use_upx = use_upx
        self.jobs = jobs
        # Язык сообщений лога фиксируется на момент запуска сборки: смена
        # языка в GUI во время сборки на уже идущий лог не влияет.
        self.lang = lang
        self._cancel_requested = False
        self._active_proc = None
        # Готовые (уже локализованные) строки итоговой статистики.
        self.stats = []

    def request_cancel(self):
        self._cancel_requested = True
        # Восстановлено из базовой версии: явное сообщение в лог при отмене.
        self.log_signal.emit(translate(self.lang, "log_cancel_requested"))
        if self._active_proc and self._active_proc.poll() is None:
            try:
                if os.name != "nt":
                    os.killpg(os.getpgid(self._active_proc.pid), signal.SIGTERM)
                else:
                    self._active_proc.terminate()
            except Exception:
                try:
                    self._active_proc.kill()
                except Exception:
                    pass

    def _run_subprocess_streamed(self, cmd: list, cwd: Path, env: dict, parse_progress: bool = False,
                                 prog_start: int = 0, prog_end: int = 100) -> int:
        popen_kwargs = {
            "cwd": str(cwd),
            "stdout": subprocess.PIPE,
            "stderr": subprocess.STDOUT,
            "text": True,
            "bufsize": 1,
            "env": env,
        }
        if os.name != "nt":
            popen_kwargs["start_new_session"] = True

        self._active_proc = subprocess.Popen(cmd, **popen_kwargs)
        assert self._active_proc.stdout is not None

        for raw_line in self._active_proc.stdout:
            if self._cancel_requested:
                break
            clean_line = strip_ansi(raw_line).rstrip()
            if not clean_line:
                continue

            if parse_progress:
                m = SCONS_PROGRESS_RE.search(clean_line)
                if m:
                    pct_str = m.group(1) or m.group(2)
                    if pct_str:
                        pct = int(pct_str)
                        mapped = prog_start + int((prog_end - prog_start) * (pct / 100.0))
                        self.progress_signal.emit(min(prog_end, max(prog_start, mapped)))

            if not clean_line.startswith("Compiling "):
                self.log_signal.emit(clean_line)

        self._active_proc.wait()
        rc = self._active_proc.returncode
        self._active_proc = None
        return rc

    def run(self):
        start_time = time.time()
        success = True
        try:
            self.progress_signal.emit(2)
            analyzer = ProjectAnalyzer(self.project_dir, lang=self.lang)
            analyzer.scan(self.log_signal.emit)
            self.progress_signal.emit(8)

            if self._cancel_requested:
                self._handle_cancel(start_time)
                return

            clean_env = os.environ.copy()
            clean_env["NO_COLOR"] = "1"
            clean_env["TERM"] = "dumb"
            # П.3 ТЗ (продолжение): дочерним процессам принудительно задаем
            # локаль "C.UTF-8" — иначе git выводит сообщения на языке системы
            # (у русского пользователя лог оставался наполовину русским:
            # «Клонирование в...», «Примечание: переключение...»). Теперь вывод
            # git/scons всегда английский, независимо от системной локали.
            clean_env["LC_ALL"] = "C.UTF-8"
            clean_env["LANG"] = "C.UTF-8"

            src_dir = CACHE_DIR / f"godot-{self.tag}"
            if not src_dir.exists():
                CACHE_DIR.mkdir(parents=True, exist_ok=True)
                self.log_signal.emit(translate(self.lang, "log_git_clone", tag=self.tag))
                # ВАЖНО (исправление): флаг --progress убран, как было в базовой
                # версии. Без TTY git с --progress всё равно печатает прогресс,
                # но \r-обновления склеивались в гигантские строки лога.
                # advice.detachedHead=false убирает 10-строчный «трактат» про
                # отсоединённый HEAD, который git печатает при переключении
                # на тег — раньше именно он засорял лог после клонирования.
                rc = self._run_subprocess_streamed(
                    [
                        "git", "-c", "advice.detachedHead=false",
                        "clone", "--depth", "1", "--branch", self.tag,
                        "https://github.com/godotengine/godot.git", str(src_dir),
                    ],
                    cwd=SCRIPT_DIR,
                    env=clean_env,
                )
                if self._cancel_requested:
                    self._handle_cancel(start_time)
                    return
                if rc != 0:
                    raise RuntimeError(translate(self.lang, "log_git_failed", code=rc))
            else:
                self.log_signal.emit(translate(self.lang, "log_git_cache", path=str(src_dir)))

            # П.1 ТЗ: ЯВНОЕ переключение исходников на выбранный тег.
            # Раньше тег учитывался только во время clone (--branch), поэтому
            # «переключения» как отдельного шага не существовало: при повторной
            # сборке из кэша молча использовалось то состояние исходников,
            # в котором кэш остался с прошлого раза. Теперь checkout выполняется
            # ВСЕГДА:
            #   - для свежего клона — как подтверждение в логе;
            #   - для кэша — как гарантия, что собирается именно выбранный тег.
            # -f сбрасывает случайные локальные правки: сборка детерминирована.
            # Каталог кэша поименован с тегом (godot-<tag>), поэтому нужный
            # тег в репозитории есть; если checkout всё же сорвался (например,
            # кэш остался от прерванного клонирования) — сборка останавливается
            # с понятной ошибкой вместо сборки «непонятно чего».
            self.log_signal.emit(translate(self.lang, "log_git_checkout", tag=self.tag))
            checkout_rc = self._run_subprocess_streamed(
                ["git", "-c", "advice.detachedHead=false", "checkout", "-f", self.tag],
                cwd=src_dir,
                env=clean_env,
            )
            if self._cancel_requested:
                self._handle_cancel(start_time)
                return
            if checkout_rc != 0:
                raise RuntimeError(translate(
                    self.lang, "log_git_checkout_failed", tag=self.tag, code=checkout_rc
                ))
            # Верификация (п.1 ТЗ): печатаем фактический коммит, чтобы в логе
            # было видно, на что именно переключились (короткий SHA тега).
            try:
                commit = subprocess.check_output(
                    ["git", "rev-parse", "--short", "HEAD"],
                    cwd=str(src_dir), text=True, timeout=10, env=clean_env,
                ).strip()
            except Exception:
                commit = ""
            if commit:
                self.log_signal.emit(translate(
                    self.lang, "log_git_checkout_ok", tag=self.tag, commit=commit
                ))

            self.progress_signal.emit(15)
            total_presets = len(self.selected_presets)
            venv_python = VENV_DIR / ("Scripts/python.exe" if os.name == "nt" else "bin/python")

            for idx, preset in enumerate(self.selected_presets):
                if self._cancel_requested:
                    self._handle_cancel(start_time)
                    return

                base_prog = 15 + int((80 / total_presets) * idx)
                end_prog = 15 + int((80 / total_presets) * (idx + 1))

                scons_plat = map_godot_platform_to_scons(preset["platform"])
                if scons_plat == "windows" and os.name != "nt":
                    mingw_gpp = shutil.which("x86_64-w64-mingw32-g++")
                    if not mingw_gpp:
                        self.log_signal.emit(translate(self.lang, "log_mingw_missing"))
                        continue
                    ver_out = subprocess.check_output([mingw_gpp, "-v"], stderr=subprocess.STDOUT, text=True)
                    if "Thread model: posix" not in ver_out:
                        self.log_signal.emit(translate(self.lang, "log_mingw_threads"))
                        success = False
                        continue

                self.log_signal.emit(translate(
                    self.lang, "log_preset_header",
                    idx=idx + 1, total=total_presets,
                    name=preset["name"], plat=scons_plat,
                ))
                custom_py = src_dir / "custom.py"
                analyzer.generate_custom_py(custom_py)

                cmd = [str(venv_python), "-m", "SCons", f"platform={scons_plat}", f"-j{self.jobs}"]
                if scons_plat == "windows":
                    cmd.extend(["d3d12=no", "angle=no", "winrt=no"])

                self.log_signal.emit(translate(self.lang, "log_scons_run", jobs=self.jobs, cmd=" ".join(cmd)))
                self.log_signal.emit(translate(self.lang, "log_scons_note"))

                rc = self._run_subprocess_streamed(
                    cmd, cwd=src_dir, env=clean_env,
                    parse_progress=True, prog_start=base_prog, prog_end=end_prog - 5
                )

                if self._cancel_requested:
                    self._handle_cancel(start_time)
                    return

                if rc != 0:
                    self.log_signal.emit(translate(self.lang, "log_scons_failed", code=rc))
                    success = False
                    continue

                bin_dir = src_dir / "bin"
                built_files = sorted(
                    [
                        f for f in bin_dir.glob(f"godot.{scons_plat}.template_release*")
                        if ".console." not in f.name
                    ],
                    key=os.path.getmtime,
                    reverse=True,
                )
                if not built_files:
                    self.log_signal.emit(translate(
                        self.lang, "log_template_missing", plat=scons_plat, dir=str(bin_dir)
                    ))
                    success = False
                    continue

                template_path = built_files[0].resolve()
                tpl_size_mb = template_path.stat().st_size / (1024 * 1024)
                self.log_signal.emit(translate(
                    self.lang, "log_template_ready",
                    name=template_path.name, mb=f"{tpl_size_mb:.1f}",
                ))
                self.progress_signal.emit(end_prog - 3)

                if self.godot_bin and Path(self.godot_bin).exists() and preset["export_path"]:
                    stat_entry = self._export_with_custom_template(preset, template_path, tpl_size_mb)
                    if stat_entry:
                        self.stats.append(stat_entry)
                else:
                    self.log_signal.emit(translate(self.lang, "log_export_skipped"))
                    # Восстановлено из базовой версии: пресет без экспорта тоже
                    # попадает в итоговую статистику (только размер шаблона).
                    self.stats.append(translate(
                        self.lang, "stat_template_only",
                        name=preset["name"], mb=f"{tpl_size_mb:.1f}",
                    ))

                self.progress_signal.emit(end_prog)

            self.progress_signal.emit(100)
            elapsed = time.time() - start_time
            self.log_signal.emit(translate(self.lang, "log_all_done", elapsed=format_duration(elapsed)))
            self.finished_signal.emit(success, elapsed, self.stats)

        except Exception as e:
            elapsed = time.time() - start_time
            self.log_signal.emit(translate(self.lang, "log_critical", err=e))
            self.finished_signal.emit(False, elapsed, self.stats)

    def _handle_cancel(self, start_time: float):
        elapsed = time.time() - start_time
        self.progress_signal.emit(0)
        self.log_signal.emit(translate(self.lang, "log_cancel_done", elapsed=format_duration(elapsed)))
        self.finished_signal.emit(False, elapsed, self.stats)

    def _export_with_custom_template(self, preset: dict, template_path: Path, tpl_size_mb: float) -> str:
        cfg_file = self.project_dir / "export_presets.cfg"
        backup_text = cfg_file.read_text(encoding="utf-8")

        try:
            section_header = f"[preset.{preset['index']}.options]"
            lines = backup_text.splitlines()
            new_lines = []
            in_target_section = False
            replaced = False

            for line in lines:
                stripped = line.strip()
                if stripped.startswith("["):
                    if in_target_section and not replaced:
                        new_lines.append(f'custom_template/release="{template_path.as_posix()}"')
                        replaced = True
                    in_target_section = (stripped == section_header)

                if in_target_section and stripped.startswith("custom_template/release="):
                    new_lines.append(f'custom_template/release="{template_path.as_posix()}"')
                    replaced = True
                else:
                    new_lines.append(line)

            if in_target_section and not replaced:
                new_lines.append(f'custom_template/release="{template_path.as_posix()}"')

            cfg_file.write_text("\n".join(new_lines) + "\n", encoding="utf-8")

            raw_path = preset["export_path"].strip()
            if raw_path.startswith("res://"):
                raw_path = raw_path[6:]

            export_out = Path(raw_path).expanduser()
            if not export_out.is_absolute():
                export_out = (self.project_dir / export_out).resolve()
            export_out.parent.mkdir(parents=True, exist_ok=True)

            self.log_signal.emit(translate(self.lang, "log_export_run", path=str(export_out)))
            subprocess.check_call([
                self.godot_bin, "--headless", "--path", str(self.project_dir),
                "--export-release", preset["name"], str(export_out),
            ])
            before_mb = export_out.stat().st_size / (1024 * 1024)
            self.log_signal.emit(translate(self.lang, "log_export_ok", mb=f"{before_mb:.1f}"))

            if self.use_upx:
                after_mb = self._compress_with_upx(export_out)
                if after_mb is not None:
                    saved_pct = ((1.0 - (after_mb / before_mb)) * 100) if before_mb > 0 else 0.0
                    return translate(
                        self.lang, "stat_upx",
                        name=preset["name"], raw=f"{before_mb:.1f}",
                        final=f"{after_mb:.1f}", pct=f"{saved_pct:.0f}",
                    )

            return translate(self.lang, "stat_plain", name=preset["name"], final=f"{before_mb:.1f}")
        finally:
            cfg_file.write_text(backup_text, encoding="utf-8")

    def _compress_with_upx(self, exe_path: Path):
        if exe_path.suffix.lower() not in {".exe", ".x86_64", ".x86_32", ""}:
            self.log_signal.emit(translate(self.lang, "log_upx_ext_skip", ext=exe_path.suffix or "<none>"))
            return None
        upx_bin = shutil.which("upx")
        if not upx_bin:
            self.log_signal.emit(translate(self.lang, "log_upx_missing"))
            return None

        pck_path = exe_path.with_suffix(".pck")
        if not pck_path.exists():
            self.log_signal.emit(translate(self.lang, "log_upx_pck_skip"))
            return None

        self.log_signal.emit(translate(self.lang, "log_upx_run", name=exe_path.name))
        try:
            subprocess.check_call([upx_bin, "-8", str(exe_path)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            new_size_mb = exe_path.stat().st_size / (1024 * 1024)
            self.log_signal.emit(translate(self.lang, "log_upx_done", mb=f"{new_size_mb:.1f}"))
            return new_size_mb
        except subprocess.CalledProcessError as e:
            self.log_signal.emit(translate(self.lang, "log_upx_error", err=e))
            return None


# =====================================================================
# 6.5. ФОНОВЫЙ ПОДСЧЕТ РАЗМЕРА КЭША (п.6 ТЗ)
# =====================================================================
class CacheSizeWorker(QThread):
    """Считает размер каталога кэша в отдельном потоке.

    os.walk по дереву исходников Godot (десятки тысяч файлов) занимает
    секунды — подсчет выполняется СТРОГО асинхронно, чтобы не вешать
    GUI-поток (п.6 ТЗ). Запускается при старте приложения, по завершении
    сборки (в т.ч. после «Стоп») и после очистки кэша.
    """

    size_ready = Signal(float)  # размер кэша в МБ

    def __init__(self, path: Path):
        super().__init__()
        self._path = path

    def run(self):
        self.size_ready.emit(get_dir_size_mb(self._path))


# =====================================================================
# 7. ГРАФИЧЕСКИЙ ИНТЕРФЕЙС (PYSIDE6)
# =====================================================================
# Стили кнопки остановки (п.3 ТЗ). Пока сборка не идет — кнопка отключена
# и ПРИГЛУШЕНА (серо-графитовая #616161), чтобы не притягивать взгляд.
# Во время сборки — ярко-красная #b71c1c, как в базовой версии.
STOP_STYLE_IDLE = (
    "background-color: #616161; color: #c9c9c9; font-weight: bold; padding: 6px 14px;"
)
STOP_STYLE_RUNNING = (
    "background-color: #b71c1c; color: white; font-weight: bold; padding: 6px 14px;"
)


class SlimBuilderWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.resize(840, 720)

        self.config = self._load_config()
        # Язык по умолчанию — английский (п.4 ТЗ).
        self.lang = self.config.get("ui_lang", DEFAULT_LANG)
        if self.lang not in TRANSLATIONS:
            self.lang = DEFAULT_LANG

        self.presets = []
        self.preset_checks = {}
        self.worker = None
        # Фоновый подсчет размера кэша (п.6 ТЗ): ссылка на активный воркер и
        # последний известный размер (None — еще не измерялся).
        self._cache_size_worker = None
        self._cache_size_mb = None
        self.build_start_ts = 0.0
        self.current_status_key = "status_ready"

        self.elapsed_timer = QTimer(self)
        self.elapsed_timer.setInterval(1000)
        self.elapsed_timer.timeout.connect(self._update_timer_label)

        self._setup_tray()
        self._build_ui()
        # Глобальная QSS-тема из предыдущей итерации УДАЛЕНА (п.1 и п.2 ТЗ):
        #   1) тёмные рамки #3c3c3c / #555555 на светлых нативных окнах выглядели
        #      «отрезающе-черными» — возвращаем сероватые линии базовой версии;
        #   2) любая QSS-стилизация QSpinBox ломает отрисовку up/down-стрелок
        #      (оставались пустые квадратики) — нативный спинбокс рисует их сам.
        # Кастомная раскраска осталась только там, где она была в базовой
        # версии: тёмный лог и красная кнопка остановки (инлайн-стили).
        self._retranslate_ui()

        if self.godot_bin_edit.text().strip():
            detected = detect_godot_git_tag(self.godot_bin_edit.text().strip())
            if detected and detected != self.tag_edit.text().strip():
                self.tag_edit.setText(detected)
                self._save_config()

        if self.config.get("project_dir"):
            self.load_project_presets()

        # п.6 ТЗ: первый фоновый подсчет размера кэша — при запуске скрипта.
        self._start_cache_size_scan()

    def t(self, key: str, **kwargs) -> str:
        """Локализация строки для текущего языка интерфейса."""
        return translate(self.lang, key, **kwargs)

    def _setup_tray(self):
        self.tray_icon = QSystemTrayIcon(self)
        icon = self.style().standardIcon(QStyle.StandardPixmap.SP_ComputerIcon)
        self.tray_icon.setIcon(icon)
        self.setWindowIcon(icon)
        if QSystemTrayIcon.isSystemTrayAvailable():
            self.tray_icon.show()

    def _load_config(self):
        # Логика базовой версии: на слабых машинах (<=2 ядер) не отнимаем
        # ядро у сборки, на остальных оставляем одно ядру системе.
        cpu_total = os.cpu_count() or 4
        default_jobs = max(1, cpu_total - 1) if cpu_total > 2 else max(1, cpu_total)
        if CONFIG_FILE.exists():
            try:
                data = json.loads(CONFIG_FILE.read_text(encoding="utf-8"))
                data.setdefault("cpu_jobs", default_jobs)
                data.setdefault("ui_lang", DEFAULT_LANG)
                return data
            except Exception:
                pass
        return {
            "project_dir": "",
            "godot_bin": shutil.which("godot") or shutil.which("godot4") or "",
            "godot_tag": "4.4-stable",
            "selected_presets": [],
            "use_upx": False,
            "cpu_jobs": default_jobs,
            "ui_lang": DEFAULT_LANG,
        }

    def _save_config(self):
        self.config["project_dir"] = self.project_edit.text().strip()
        self.config["godot_bin"] = self.godot_bin_edit.text().strip()
        self.config["godot_tag"] = self.tag_edit.text().strip()
        self.config["selected_presets"] = [
            name for name, cb in self.preset_checks.items() if cb.isChecked()
        ]
        self.config["use_upx"] = self.use_upx_check.isChecked()
        self.config["cpu_jobs"] = self.jobs_spin.value()
        self.config["ui_lang"] = self.lang
        CONFIG_FILE.write_text(json.dumps(self.config, indent=2, ensure_ascii=False), encoding="utf-8")

    def _build_ui(self):
        central = QWidget()
        self.setCentralWidget(central)
        main_layout = QVBoxLayout(central)
        main_layout.setContentsMargins(12, 10, 12, 12)
        main_layout.setSpacing(10)

        # Верхняя панель с выбором языка.
        # Подпись «Язык / Lang» намеренно НЕ переводится (п.4 ТЗ): двуязычная
        # строка сразу понятна и русскоязычной, и англоязычной аудитории.
        top_bar = QHBoxLayout()
        top_bar.addStretch()
        self.lbl_lang = QLabel("Язык / Lang")
        self.lang_combo = QComboBox()
        self.lang_combo.addItem("Русский", "ru")
        self.lang_combo.addItem("English", "en")
        self.lang_combo.setCurrentIndex(0 if self.lang == "ru" else 1)
        self.lang_combo.currentIndexChanged.connect(self._on_language_changed)
        top_bar.addWidget(self.lbl_lang)
        top_bar.addWidget(self.lang_combo)
        main_layout.addLayout(top_bar)

        # Блок 1: Пути, версия и потоки CPU
        self.grp_paths = QGroupBox()
        grid = QGridLayout(self.grp_paths)
        grid.setSpacing(8)

        self.lbl_project_dir = QLabel()
        grid.addWidget(self.lbl_project_dir, 0, 0)
        self.project_edit = QLineEdit(self.config.get("project_dir", ""))
        self.project_edit.editingFinished.connect(self._save_config)
        grid.addWidget(self.project_edit, 0, 1)
        self.btn_browse_proj = QPushButton()
        self.btn_browse_proj.clicked.connect(self._browse_project)
        grid.addWidget(self.btn_browse_proj, 0, 2)

        self.lbl_godot_bin = QLabel()
        grid.addWidget(self.lbl_godot_bin, 1, 0)
        self.godot_bin_edit = QLineEdit(self.config.get("godot_bin", ""))
        self.godot_bin_edit.editingFinished.connect(self._save_config)
        grid.addWidget(self.godot_bin_edit, 1, 1)
        self.btn_browse_godot = QPushButton()
        self.btn_browse_godot.clicked.connect(self._browse_godot)
        grid.addWidget(self.btn_browse_godot, 1, 2)

        self.lbl_git_tag = QLabel()
        grid.addWidget(self.lbl_git_tag, 2, 0)
        tag_cpu_row = QHBoxLayout()
        self.tag_edit = QLineEdit(self.config.get("godot_tag", "4.4-stable"))
        self.tag_edit.setMaximumWidth(170)
        # п.5 ТЗ: инпут тега больше не должен «схлопываться» до пары символов,
        # если остальные элементы строки шире — минимальная ширина страхует.
        self.tag_edit.setMinimumWidth(150)
        self.tag_edit.editingFinished.connect(self._save_config)
        tag_cpu_row.addWidget(self.tag_edit)

        self.lbl_git_hint = QLabel()
        # Серый цвет подсказок — из базовой версии (#666666), без «жирного» тёмного.
        self.lbl_git_hint.setStyleSheet("color: #666666;")
        tag_cpu_row.addWidget(self.lbl_git_hint)
        tag_cpu_row.addStretch()

        # QSpinBox оставлен БЕЗ QSS (п.2 ТЗ): нативный виджет гарантирует
        # видимые стрелки up/down у счётчика ядер.
        max_cpus = os.cpu_count() or 4
        self.lbl_cpu_threads = QLabel()
        tag_cpu_row.addWidget(self.lbl_cpu_threads)
        self.jobs_spin = QSpinBox()
        self.jobs_spin.setRange(1, max_cpus)
        self.jobs_spin.setValue(min(max_cpus, max(1, self.config.get("cpu_jobs", max_cpus - 1))))
        self.jobs_spin.valueChanged.connect(self._save_config)
        tag_cpu_row.addWidget(self.jobs_spin)
        self.lbl_cpu_hint = QLabel()
        self.lbl_cpu_hint.setStyleSheet("color: #666666;")
        tag_cpu_row.addWidget(self.lbl_cpu_hint)

        grid.addLayout(tag_cpu_row, 2, 1, 1, 2)
        main_layout.addWidget(self.grp_paths)

        # Блок 2: Пресеты сборки
        self.grp_presets = QGroupBox()
        presets_main_layout = QVBoxLayout(self.grp_presets)
        self.presets_container = QVBoxLayout()
        self.presets_container.setSpacing(4)
        presets_main_layout.addLayout(self.presets_container)

        presets_btn_row = QHBoxLayout()
        self.btn_refresh_presets = QPushButton()
        self.btn_refresh_presets.clicked.connect(self.load_project_presets)
        presets_btn_row.addWidget(self.btn_refresh_presets)

        self.btn_open_builds = QPushButton()
        self.btn_open_builds.clicked.connect(self._open_builds_folder)
        presets_btn_row.addWidget(self.btn_open_builds)

        presets_btn_row.addStretch()

        self.btn_clean_cache = QPushButton()
        self.btn_clean_cache.clicked.connect(self._clean_cache_dialog)
        presets_btn_row.addWidget(self.btn_clean_cache)

        presets_main_layout.addLayout(presets_btn_row)
        main_layout.addWidget(self.grp_presets)

        # Блок 3: Опции и кнопки управления
        actions_layout = QVBoxLayout()
        self.use_upx_check = QCheckBox()
        self.use_upx_check.setChecked(self.config.get("use_upx", False))
        self.use_upx_check.toggled.connect(self._save_config)
        actions_layout.addWidget(self.use_upx_check)

        buttons_row = QHBoxLayout()
        self.btn_analyze = QPushButton()
        self.btn_analyze.clicked.connect(self._run_analyze_only)
        buttons_row.addWidget(self.btn_analyze)

        buttons_row.addStretch()

        # Кнопка остановки (п.3 ТЗ): изначально отключена и приглушена
        # (серо-графитовая), чтобы не отвлекать до старта сборки. Ярко-красной
        # (#b71c1c, как в базовой версии) становится только когда сборка
        # реально идет — см. _set_stop_running().
        self.btn_stop = QPushButton()
        self.btn_stop.setEnabled(False)
        self.btn_stop.setStyleSheet(STOP_STYLE_IDLE)
        self.btn_stop.clicked.connect(self._stop_build)
        buttons_row.addWidget(self.btn_stop)

        # Главная кнопка — просто жирная, без заливки (как в базовой версии).
        self.btn_build = QPushButton()
        self.btn_build.setStyleSheet("font-weight: bold; padding: 6px 14px;")
        self.btn_build.clicked.connect(self._start_build)
        buttons_row.addWidget(self.btn_build)

        actions_layout.addLayout(buttons_row)
        main_layout.addLayout(actions_layout)

        # Блок 4: Прогресс-бар и таймер
        progress_row = QHBoxLayout()
        self.progress_bar = QProgressBar()
        self.progress_bar.setRange(0, 100)
        self.progress_bar.setValue(0)
        self.progress_bar.setTextVisible(True)
        progress_row.addWidget(self.progress_bar, stretch=1)

        self.status_label = QLabel()
        self.status_label.setMinimumWidth(140)
        self.status_label.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        progress_row.addWidget(self.status_label)

        self.timer_label = QLabel()
        self.timer_label.setMinimumWidth(110)
        self.timer_label.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        progress_row.addWidget(self.timer_label)

        main_layout.addLayout(progress_row)

        # Блок 5: Лог выполнения
        self.grp_log = QGroupBox()
        log_layout = QVBoxLayout(self.grp_log)

        log_header = QHBoxLayout()
        log_header.addStretch()
        self.btn_clear_log = QPushButton()
        self.btn_clear_log.setMaximumHeight(24)
        self.btn_clear_log.clicked.connect(lambda: self.log_text.clear())
        log_header.addWidget(self.btn_clear_log)
        log_layout.addLayout(log_header)

        self.log_text = QTextEdit()
        self.log_text.setReadOnly(True)
        font = QFont("Monospace", 9)
        font.setStyleHint(QFont.StyleHint.TypeWriter)
        self.log_text.setFont(font)
        # Тёмная «консоль» лога — палитра базовой версии: серый текст
        # #d4d4d4 на фоне #1e1e1e, без скруглений и глобальной темы.
        self.log_text.setStyleSheet(
            "QTextEdit { background-color: #1e1e1e; color: #d4d4d4; border: 1px solid #3c3c3c; }"
        )
        log_layout.addWidget(self.log_text)
        main_layout.addWidget(self.grp_log, stretch=1)

    def _on_language_changed(self):
        self.lang = self.lang_combo.currentData()
        self._save_config()
        self._retranslate_ui()
        if self.config.get("project_dir"):
            self.load_project_presets()

    def _retranslate_ui(self):
        # ВАЖНО: self.lbl_lang здесь НЕ обновляется — строка «Язык / Lang»
        # фиксированная и от языка не зависит (п.4 ТЗ).
        max_cpus = os.cpu_count() or 4
        self.setWindowTitle(self.t("window_title"))
        self.grp_paths.setTitle(self.t("grp_paths"))
        self.lbl_project_dir.setText(self.t("lbl_project_dir"))
        self.project_edit.setPlaceholderText(self.t("ph_project_dir"))
        self.btn_browse_proj.setText(self.t("btn_browse"))
        self.lbl_godot_bin.setText(self.t("lbl_godot_bin"))
        self.godot_bin_edit.setPlaceholderText(self.t("ph_godot_bin"))
        self.btn_browse_godot.setText(self.t("btn_browse"))
        self.lbl_git_tag.setText(self.t("lbl_git_tag"))
        self.lbl_git_hint.setText(self.t("lbl_git_hint"))
        self.lbl_cpu_threads.setText(self.t("lbl_cpu_threads"))
        self.lbl_cpu_hint.setText(self.t("lbl_cpu_hint", total=max_cpus))
        self.grp_presets.setTitle(self.t("grp_presets"))
        self.btn_refresh_presets.setText(self.t("btn_refresh_presets"))
        self.btn_open_builds.setText(self.t("btn_open_builds"))
        self.btn_clean_cache.setText(self._clean_cache_btn_text())
        self.use_upx_check.setText(self.t("chk_upx"))
        self.btn_analyze.setText(self.t("btn_analyze"))
        self.btn_stop.setText(self.t("btn_stop"))
        self.btn_build.setText(self.t("btn_build"))
        self.grp_log.setTitle(self.t("grp_log"))
        self.btn_clear_log.setText(self.t("btn_clear_log"))
        self._set_status(self.current_status_key)
        # Пока сборка не идёт, таймер показывается с локализованным префиксом.
        if self.build_start_ts <= 0:
            self.timer_label.setText(self.t("time_prefix") + "00:00")

    def _set_status(self, key: str):
        self.current_status_key = key
        self.status_label.setText(self.t(key))

    def _set_stop_running(self, running: bool):
        """Красит кнопку Stop по состоянию сборки (п.3 ТЗ).

        running=True — ярко-красная (сборка идет), running=False —
        приглушенная серо-графитовая (в покое не привлекает внимание).
        """
        self.btn_stop.setStyleSheet(STOP_STYLE_RUNNING if running else STOP_STYLE_IDLE)

    # --- Фоновый подсчет размера кэша (п.6 ТЗ) ----------------------------
    def _clean_cache_btn_text(self) -> str:
        """Текст кнопки очистки кэша с последним известным размером."""
        base = self.t("btn_clean_cache")
        if self._cache_size_mb is None:
            return base
        # Кавычки внутри f-string одинарные, т.к. двойные заняты внешним вызовом.
        return f"{base} ({self._cache_size_mb:.0f} {self.t('unit_mb')})"

    def _start_cache_size_scan(self):
        """Запускает подсчет размера каталога кэша в фоновом потоке.

        Точки вызова: запуск приложения, завершение сборки (в т.ч. после
        «Стоп»), очистка кэша. Повторные запуски при идущем подсчете
        игнорируются — пересчитывать параллельно бессмысленно.
        """
        if self._cache_size_worker is not None and self._cache_size_worker.isRunning():
            return  # предыдущий подсчет ещё идет — новый не нужен
        worker = CacheSizeWorker(CACHE_DIR)
        worker.size_ready.connect(self._on_cache_size_ready)
        worker.finished.connect(self._on_cache_scan_finished)
        self._cache_size_worker = worker
        worker.start()

    def _on_cache_size_ready(self, mb: float):
        self._cache_size_mb = mb
        self.btn_clean_cache.setText(self._clean_cache_btn_text())

    def _on_cache_scan_finished(self):
        # Освобождаем ссылку на завершившийся поток (сборщик мусора уберет его).
        self._cache_size_worker = None

    def _colorize_log_line(self, clean_msg: str) -> str:
        """Раскраска строки лога — палитра базовой версии.

        Ключевые слова покрывают оба языка (RU/EN), поэтому раскраска
        работает независимо от выбранного языка интерфейса.
        """
        escaped = html.escape(clean_msg)
        lower = clean_msg.lower()
        probe = clean_msg.lstrip()  # префикс проверяем без ведущих \n/\s

        if any(k in clean_msg for k in (
                "[Ошибка]", "[Критическая ошибка]", "[Error]", "[Critical error]",
                "Error", "FAILED", "error:", "scons: ***")):
            color = "#f44747"  # Красный
        elif any(k in clean_msg for k in (
                "[Успех]", "[Готово]", "[Success]", "[Done]", "scons: done")):
            color = "#4ec9b0"  # Бирюзово-зеленый
        elif any(k in clean_msg for k in (
                "[Пропуск", "[Отмена]", "[Внимание]", "[Skip", "[Cancel",
                "Пропуск", "Skipping", "warning:", "Warning:")):
            color = "#dcdcaa"  # Желтый
        elif probe.startswith("["):
            color = "#569cd6"  # Голубой: теги [Git], [SCons], [UPX], [Кэш]...
        elif probe.startswith("===") or probe.startswith("•"):
            color = "#ce9178"  # Акцентный оранжевый: заголовки и пункты статистики
        elif "linking" in lower or "generating" in lower:
            color = "#9cdcfe"  # Светло-голубой
        else:
            color = "#d4d4d4"  # Базовый светло-серый

        return f'<span style="color:{color}; white-space:pre-wrap;">{escaped}</span>'

    def append_log(self, msg: str):
        clean_msg = strip_ansi(msg)
        html_line = self._colorize_log_line(clean_msg)
        # Вставка через insertHtml (как в базовой версии) — сохраняет
        # цвета строк и корректно показывает пустые строки-разделители.
        self.log_text.moveCursor(QTextCursor.MoveOperation.End)
        self.log_text.insertHtml(html_line + "<br>")
        self.log_text.moveCursor(QTextCursor.MoveOperation.End)

    def _update_timer_label(self):
        if self.build_start_ts > 0:
            self.timer_label.setText(
                self.t("time_prefix") + format_duration(time.time() - self.build_start_ts)
            )

    def _browse_project(self):
        d = QFileDialog.getExistingDirectory(self, self.t("dlg_select_project"))
        if d:
            self.project_edit.setText(d)
            self.load_project_presets()
            self._save_config()

    def _browse_godot(self):
        f, _ = QFileDialog.getOpenFileName(self, self.t("dlg_select_godot"))
        if f:
            self.godot_bin_edit.setText(f)
            detected = detect_godot_git_tag(f)
            if detected:
                self.tag_edit.setText(detected)
                self.append_log(self.t("log_autodetect", ver=detected))
            self._save_config()

    def load_project_presets(self):
        while self.presets_container.count():
            item = self.presets_container.takeAt(0)
            if item.widget():
                item.widget().deleteLater()
        self.preset_checks.clear()

        pdir = Path(self.project_edit.text().strip())
        if not (pdir / "project.godot").exists():
            self.presets_container.addWidget(QLabel(self.t("msg_no_project_godot")))
            return

        self.presets = parse_export_presets(pdir)
        if not self.presets:
            self.presets_container.addWidget(QLabel(self.t("msg_no_export_presets")))
            return

        saved_selected = set(self.config.get("selected_presets", []))
        for p in self.presets:
            scons_plat = map_godot_platform_to_scons(p["platform"])
            status = f"[SCons: {scons_plat}]" if scons_plat else self.t("preset_unsupported")
            label = f"{p['name']} ({p['platform']}) {status}  ->  {p['export_path'] or self.t('preset_no_path')}"
            cb = QCheckBox(label)
            cb.setChecked(p["name"] in saved_selected)
            cb.toggled.connect(self._save_config)
            if not scons_plat:
                cb.setEnabled(False)
            self.preset_checks[p["name"]] = cb
            self.presets_container.addWidget(cb)

    def _open_builds_folder(self):
        pdir = Path(self.project_edit.text().strip())
        target_dir = pdir
        for p in self.presets:
            raw_path = p.get("export_path", "").strip()
            if raw_path:
                if raw_path.startswith("res://"):
                    raw_path = raw_path[6:]
                candidate = Path(raw_path).expanduser()
                if not candidate.is_absolute():
                    candidate = (pdir / candidate).resolve()
                if candidate.parent.exists():
                    target_dir = candidate.parent
                    break
        if target_dir.exists():
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(target_dir)))
        else:
            QMessageBox.information(self, self.t("info_title"), self.t("builds_not_found"))

    def _clean_cache_dialog(self):
        if not CACHE_DIR.exists():
            QMessageBox.information(self, self.t("info_title"), self.t("cache_empty"))
            return

        msg_box = QMessageBox(self)
        msg_box.setWindowTitle(self.t("cache_dlg_title"))
        if self._cache_size_mb is not None:
            # Размер уже подсчитан фоновым воркером — показываем сразу.
            msg_box.setText(self.t("cache_dlg_text", size=self._cache_size_mb))
        else:
            # Фоновый подсчет еще не успел завершиться (обычно в первые секунды
            # после старта). Синхронный подсчет здесь ЗАПРЕЩЕН — он вешает
            # GUI (п.6 ТЗ), поэтому показываем диалог без цифры.
            msg_box.setText(self.t("cache_dlg_text_nosize"))
        btn_obj = msg_box.addButton(self.t("cache_btn_obj"), QMessageBox.ButtonRole.ActionRole)
        btn_all = msg_box.addButton(self.t("cache_btn_all"), QMessageBox.ButtonRole.DestructiveRole)
        msg_box.addButton(self.t("cache_btn_cancel"), QMessageBox.ButtonRole.RejectRole)
        msg_box.exec()

        clicked = msg_box.clickedButton()
        if clicked == btn_obj:
            removed = 0
            freed_bytes = 0
            # Расширенный набор промежуточных файлов (как в базовой версии).
            # Размер берется ДО unlink — освобожденный объем известен сразу,
            # без второго (блокирующего) обхода каталога.
            for root, _, files in os.walk(CACHE_DIR):
                for f in files:
                    if f.endswith((".o", ".os", ".obj", ".a", ".lib", ".bc", ".dblite")):
                        fp = Path(root) / f
                        try:
                            freed_bytes += fp.stat().st_size
                            fp.unlink()
                            removed += 1
                        except OSError:
                            pass
            freed_mb = freed_bytes / (1024 * 1024)
            self.append_log(self.t("log_cache_obj", count=removed, mb=f"{freed_mb:.1f}"))
            # п.6 ТЗ: размер изменился — перезапускаем фоновый подсчет.
            self._start_cache_size_scan()
        elif clicked == btn_all:
            shutil.rmtree(CACHE_DIR, ignore_errors=True)
            # Освобождено всё содержимое; если фоновый подсчет еще не успел
            # выполниться, точный объем неизвестен — в лог попадает 0.0.
            freed_mb = self._cache_size_mb if self._cache_size_mb is not None else 0.0
            self.append_log(self.t("log_cache_all", path=str(CACHE_DIR), mb=f"{freed_mb:.1f}"))
            # Папка удалена — актуальный размер кэша теперь 0, без нового скана.
            self._cache_size_mb = 0.0
            self.btn_clean_cache.setText(self._clean_cache_btn_text())

    def _run_analyze_only(self):
        pdir = Path(self.project_edit.text().strip())
        if not (pdir / "project.godot").exists():
            QMessageBox.critical(self, self.t("err_title"), self.t("err_invalid_project"))
            return
        self._save_config()
        analyzer = ProjectAnalyzer(pdir, lang=self.lang)
        analyzer.scan(self.append_log)
        preview_file = SCRIPT_DIR / "preview_custom.py"
        analyzer.generate_custom_py(preview_file)
        self.append_log(self.t("log_preview_saved", path=str(preview_file)) + "\n")

    def _start_build(self):
        self._save_config()
        pdir = Path(self.project_edit.text().strip())
        if not (pdir / "project.godot").exists():
            QMessageBox.critical(self, self.t("err_title"), self.t("err_invalid_project"))
            return

        selected = [
            p for p in self.presets
            if self.preset_checks.get(p["name"]) and self.preset_checks[p["name"]].isChecked()
        ]
        if not selected:
            QMessageBox.warning(self, self.t("warn_title"), self.t("warn_no_presets"))
            return

        # п.4 ТЗ: лог обнуляется при каждом запуске сборки — прошлый прогон
        # не несет пользы для нового, а свежий лог читать с чистого листа
        # удобнее. (Кнопка «Очистить лог» при этом тоже сохранена.)
        self.log_text.clear()

        self.btn_build.setEnabled(False)
        self.btn_analyze.setEnabled(False)
        self.btn_clean_cache.setEnabled(False)
        # Язык лога фиксируется на момент запуска сборки — блокируем
        # переключение, чтобы сообщения GUI и воркера не смешивались.
        self.lang_combo.setEnabled(False)
        self.btn_stop.setEnabled(True)
        self._set_stop_running(True)  # п.3 ТЗ: ярко-красная только во время сборки
        self.progress_bar.setValue(0)
        self._set_status("status_running")

        self.build_start_ts = time.time()
        self.timer_label.setText(self.t("time_prefix") + "00:00")
        self.elapsed_timer.start()

        self.worker = BuildWorker(
            project_dir=pdir,
            godot_bin=self.godot_bin_edit.text().strip(),
            tag=self.tag_edit.text().strip(),
            selected_presets=selected,
            use_upx=self.use_upx_check.isChecked(),
            jobs=self.jobs_spin.value(),
            lang=self.lang,
        )
        self.worker.log_signal.connect(self.append_log)
        self.worker.progress_signal.connect(self.progress_bar.setValue)
        self.worker.finished_signal.connect(self._on_build_finished)
        self.worker.start()

    def _stop_build(self):
        if self.worker and self.worker.isRunning():
            self.btn_stop.setEnabled(False)
            self._set_stop_running(False)  # повторное нажатие бессмысленно — приглушаем
            self._set_status("status_stopping")
            self.append_log(self.t("log_cancel_stopping"))
            self.worker.request_cancel()

    def _on_build_finished(self, success: bool, elapsed: float, stats: list):
        self.elapsed_timer.stop()
        self.btn_build.setEnabled(True)
        self.btn_analyze.setEnabled(True)
        self.btn_clean_cache.setEnabled(True)
        self.lang_combo.setEnabled(True)
        self.btn_stop.setEnabled(False)
        self._set_stop_running(False)  # п.3 ТЗ: снова приглушенная после сборки
        self._set_status("status_done" if success else "status_error")

        # Итоговый прогресс: 100% при успехе, сброс при ошибке (как в базовой версии).
        self.progress_bar.setValue(100 if success else 0)

        # п.6 ТЗ: кэш изменился за время сборки/остановки — перезапускаем
        # фоновый подсчет, чтобы кнопка очистки показывала актуальный размер.
        self._start_cache_size_scan()

        # Строки статистики приходят уже локализованными из BuildWorker.
        if stats:
            self.append_log(self.t("log_stats_header"))
            for entry in stats:
                self.append_log(f"  • {entry}")

        QApplication.beep()
        if self.tray_icon.isVisible():
            if success:
                self.tray_icon.showMessage(
                    self.t("tray_done_title"),
                    self.t("tray_done_msg", elapsed=format_duration(elapsed)),
                    QSystemTrayIcon.MessageIcon.Information,
                    5000,
                )
            else:
                self.tray_icon.showMessage(
                    self.t("tray_err_title"),
                    self.t("tray_err_msg"),
                    QSystemTrayIcon.MessageIcon.Warning,
                    5000,
                )

        self.worker = None


if __name__ == "__main__":
    app = QApplication(sys.argv)
    window = SlimBuilderWindow()
    window.show()
    sys.exit(app.exec())
