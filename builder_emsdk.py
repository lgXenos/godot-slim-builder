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

# EMSDK (EMSCRIPTEN SDK) MANAGER: установка, активация и подключение
# окружения для платформы web.

# =====================================================================
# ЗАЧЕМ: платформа Godot "web" компилируется только тулчейном Emscripten
# (emcc/em++/clang+wasm-ld). Без emsdk SCons честно говорит:
#   ERROR: Invalid target platform "web".
# потому что проверка доступности emcc в tools/web.py проваливается —
# и список доступных платформ не содержит web.
#
# Официальная документация Godot (Compiling for the Web) для текущих
# веток 4.x требует Emscripten 6.0.12+ и Python 3.10+. emsdk в версии
# "latest" ставит именно такой (или более новый) Emscripten, поэтому
# версия по умолчанию — "latest"; при желании её можно закрепить в
# builder_config.json ключом "emsdk_version" (например "6.0.12").
#
# Куда ставится: godot_source_cache/emsdk — ВНУТРИ кэш-папки приложения.
# Так решено по итогам обсуждения: у builder'а одно место для всего,
# что он скачивает, и не надо плодить папки в новых местах. Цена —
# «Удалить весь кэш» сносит и тулчейн (~1 ГБ) вместе с исходниками,
# но это штатно: при следующей web-сборке аудит заметит отсутствие
# emsdk и предложит «Установить emsdk сейчас» (сборка стартует сама).
# Режим «Только объектные файлы» emsdk не трогает (см. builder_window).
#
# Подключение окружения при сборке (POSIX): emsdk_env.sh раскладывает в
# PATH emcc и node и выставляет EM_CONFIG/EM_CACHE и т.п. Мы не парсим
# его текст (хрупко), а запускаем subprocess `bash -c '. emsdk_env.sh;
# env -0'` и забираем ГОТОВЫЙ словарь переменных окружения NUL-разделенным
# выводом. Этот словарь сливается с чистым env сборки — SCons получает
# emsdk-пути без шелл-оберток вокруг команды.
#
# Docker-режим эму не нужен: Docker применяется ТОЛЬКО к linuxbsd
# (см. use_docker_here в builder_workers.py), а web всегда собирается
# нативно на хосте — достаточно emsdk на хосте.

import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

from builder_config import CACHE_DIR, EMSDK_DIR
from builder_i18n import translate

EMSDK_REPO = "https://github.com/emscripten-core/emsdk.git"
DEFAULT_EMSDK_VERSION = "latest"

# Минимальный Emscripten по документации Godot 4.x (Compiling for the
# Web): 6.0.12. Если найденная версия младше — аудит даст ПРЕДУПРЕЖДЕНИЕ
# (не блокирует сборку: пользователь мог сознательно закрепить версию).
MIN_EMSCRIPTEN_VERSION = (6, 0, 12)


class EmsdkManager:
    """Установка/проверка emsdk и подключение его окружения к SCons.

    Все методы синхронные: вызываются из фоновых потоков (PreflightWorker,
    EmsdkWorker) или из BuildWorker.run(), но НЕ из GUI-потока — emcc
    --version занимает долю секунды, а install — десятки минут.
    """

    def __init__(self, version: str = DEFAULT_EMSDK_VERSION, log_fn=None):
        self.version = (version or DEFAULT_EMSDK_VERSION).strip() or DEFAULT_EMSDK_VERSION
        self.log_fn = log_fn

    def _log(self, msg: str):
        if self.log_fn:
            self.log_fn(msg)

    # --- Проверки состояния ------------------------------------------------

    @staticmethod
    def emcc_path() -> Path:
        """Путь к emcc после установки тулчейна (макет emsdk 'upstream')."""
        name = "emcc.bat" if os.name == "nt" else "emcc"
        return EMSDK_DIR / "upstream" / "emscripten" / name

    @staticmethod
    def is_installed() -> bool:
        """True, если emsdk склонирован И тулчейн (emcc) установлен."""
        return (EMSDK_DIR / "emsdk.py").exists() and EmsdkManager.emcc_path().exists()

    def detected_version(self) -> str:
        """'6.0.12' из `emcc --version` или '' (запустить не удалось)."""
        emcc = self.emcc_path()
        if not emcc.exists():
            return ""
        try:
            out = subprocess.run(
                [str(emcc), "--version"],
                cwd=str(EMSDK_DIR), capture_output=True, text=True,
                errors="replace", timeout=60,
            ).stdout or ""
        except (OSError, subprocess.TimeoutExpired):
            return ""
        m = re.search(r"(\d+(?:\.\d+){2})", out)
        return m.group(1) if m else ""

    @staticmethod
    def version_tuple(ver: str):
        try:
            return tuple(int(p) for p in ver.split("."))
        except (ValueError, AttributeError):
            return None

    def is_version_outdated(self, ver: str) -> bool:
        """True, если версию удалось распарсить и она младше требуемой."""
        vt = self.version_tuple(ver)
        return vt is not None and vt < MIN_EMSCRIPTEN_VERSION

    # --- Установка ----------------------------------------------------------

    def install(self, lang: str) -> bool:
        """Клонирует emsdk, запускает install/activate, проверяет результат.

        Вывод emsdk стримится в log_fn (поток уже фоновый). Возвращает
        True, если после установки emcc найден и отвечает на --version.
        """
        self._log(translate(lang, "log_emsdk_installing",
                            version=self.version, path=str(EMSDK_DIR)))
        try:
            EMSDK_DIR.mkdir(parents=True, exist_ok=True)
        except OSError as e:
            self._log(translate(lang, "log_emsdk_failed_reason", reason=str(e)))
            return False

        # 1) Клон репозитория (один раз; повторная установка поверх —
        #    просто обновит тулчейн той же командой install).
        if not (EMSDK_DIR / ".git").exists():
            self._log(translate(lang, "log_emsdk_clone"))
            rc = self._stream_run(
                ["git", "-c", "advice.detachedHead=false",
                 "clone", "--depth", "1", EMSDK_REPO, str(EMSDK_DIR)],
                # CACHE_DIR к этому моменту существует: выше mkdir(parents=True)
                # создал EMSDK_DIR вместе со всеми родителями.
                cwd=CACHE_DIR, lang=lang,
            )
            if rc != 0:
                self._log(translate(lang, "log_emsdk_failed", code=rc))
                return False

        # 2) Скачивание тулчейна и активация (emsdk.py гоняем питоном
        #    builder'а — она гарантированно >= 3.10, emsdk.py этого хватает).
        env = os.environ.copy()
        env["LC_ALL"] = "C.UTF-8"
        for step, message_key in (("install", "log_emsdk_install"),
                                  ("activate", "log_emsdk_activate")):
            self._log(translate(lang, message_key, version=self.version))
            rc = self._stream_run(
                [sys.executable, str(EMSDK_DIR / "emsdk.py"), step, self.version],
                cwd=str(EMSDK_DIR), lang=lang, env=env,
            )
            if rc != 0:
                self._log(translate(lang, "log_emsdk_failed", code=rc))
                return False

        # 3) Верификация: emcc появился и отвечает.
        ver = self.detected_version()
        if not ver:
            self._log(translate(lang, "log_emsdk_failed_no_emcc"))
            return False
        self._log(translate(lang, "log_emsdk_done", version=ver))
        if self.is_version_outdated(ver):
            req = ".".join(str(p) for p in MIN_EMSCRIPTEN_VERSION)
            self._log(translate(lang, "log_emsdk_outdated",
                                found=ver, required=req))
        return True

    def _stream_run(self, cmd: list, cwd, lang: str, env: dict = None) -> int:
        try:
            proc = subprocess.Popen(
                cmd, cwd=str(cwd), stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT, text=True, bufsize=1,
                errors="replace", env=env,
            )
        except OSError as e:
            self._log(translate(lang, "log_emsdk_failed_reason", reason=str(e)))
            return 127
        assert proc.stdout is not None
        for line in proc.stdout:
            clean = line.rstrip()
            if clean:
                self._log(clean)
        proc.wait()
        return proc.returncode

    # --- Подключение окружения к сборке --------------------------------------

    def build_env(self, base_env: dict):
        """Словарь окружения с emsdk-путями (POSIX) или None при неудаче.

        Запускает `bash -c '. emsdk_env.sh; env -0'` и парсит NUL-разделенный
        вывод в dict: так мы забираем ровно то, что emsdk разложил в
        окружение (PATH с emcc/node, EM_CONFIG, EM_CACHE...), не угадывая
        формат emsdk_env.sh. Поверх base_env — LC_ALL/NO_COLOR и прочие
        настройки сборки сохраняются.
        """
        if os.name == "nt":
            # На Windows окружение подключается оберткой cmd (см.
            # wrap_command_windows): emsdk_env.bat выставляет переменные
            # прямо в той же cmd-сессии, где стартует SCons.
            return base_env
        cmd = [
            "bash", "-c",
            '. "$1/emsdk_env.sh" >/dev/null 2>&1; env -0',
            "bash", str(EMSDK_DIR),
        ]
        try:
            out = subprocess.run(
                cmd, env=base_env, capture_output=True, timeout=60
            ).stdout or b""
        except (OSError, subprocess.TimeoutExpired):
            return None
        merged = dict(base_env)
        got_emcc = False
        for chunk in out.split(b"\0"):
            try:
                pair = chunk.decode("utf-8", errors="replace")
            except Exception:
                continue
            if "=" not in pair:
                continue
            key, val = pair.split("=", 1)
            if key == "_":  # служебная переменная bash
                continue
            merged[key] = val
            if key == "PATH" and ("emscripten" in val or "emsdk" in val):
                got_emcc = True
        return merged if got_emcc else None

    def wrap_command_windows(self, cmd: list) -> list:
        """Обертка scons-команды для Windows: emsdk_env.bat + команда."""
        bat = EMSDK_DIR / "emsdk_env.bat"
        inner = subprocess.list2cmdline(cmd)
        return ["cmd", "/d", "/s", "/c", f'call "{bat}" >NUL && {inner}']
