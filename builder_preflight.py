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

# ПРЕДПОЛЕТНЫЙ АУДИТ ВНЕШНИХ ЗАВИСИМОСТЕЙ (запускается сразу после
# кнопки «Собрать», ДО git/scons/docker).

# =====================================================================
# ЗАЧЕМ: раньше проверки были раскиданы по коду и срабатывали только
# «по ходу дела» (mingw — в цикле пресетов, Docker — при первом
# linuxbsd-пресете, emsdk — вообще нигде: SCons падал с
# `Invalid target platform "web"`). Теперь ПОЛНЫЙ набор зависимостей
# вычисляется из ВЫБРАННЫХ пресетов и проверяется ДО начала сборки:
#   - не прошел -> сборка НЕ запускается (пользователь видит точный
#     список «что и как починить»);
#   - все на месте -> сборка стартует без сюрпризов посередине.
#
# Принцип: аудируем только то, что нужно ВЫБРАННОМУ набору пресетов.
# Ни одного linux-пресета — docker-проверки не запускаются; нет web —
# emsdk не требуется; включен docker для Linux — компилятор хоста не
# проверяется, зато проверяются docker CLI/демон/образ.
#
# Модуль НЕ зависит от Qt: запускается из PreflightWorker (QThread),
# но проверяется в песочнице и без GUI.

import os
import shutil
import subprocess
from pathlib import Path

from builder_config import CACHE_DIR, DOCKER_IMAGE, SCRIPT_DIR, VENV_DIR
from builder_i18n import translate
from builder_emsdk import EmsdkManager, EMSDK_DIR
from builder_presets import map_godot_platform_to_scons

# Свободное место: меньше 8 ГБ — сборка, скорее всего, умрет посередине
# (клон ~1.5 ГБ + объектники до ~10 ГБ) — блокируем; меньше 15 ГБ —
# предупреждаем, но не мешаем.
DISK_FAIL_GB = 8
DISK_WARN_GB = 15

LEVEL_OK = "ok"
LEVEL_WARN = "warn"
LEVEL_FAIL = "fail"


class CheckItem:
    """Результат одной проверки аудита.

    name_key/hint_key — ключи builder_i18n; hint_args — аргументы
    подстановки ({path}, {version} и т.п.).
    """

    def __init__(self, name_key: str, level: str, hint_key: str = None, **hint_args):
        self.name_key = name_key
        self.level = level
        self.hint_key = hint_key
        self.hint_args = hint_args


class AuditResult:
    def __init__(self):
        self.common: list = []      # общие проверки (git, диск, scons, upx)
        self.groups: list = []      # (заголовок, [CheckItem]) по платформам
        self.fatal: list = []       # все FAIL из всех групп
        self.warns: list = []
        self.lines: list = []       # готовые к логу локализованные строки

    @property
    def ok(self) -> bool:
        return not self.fatal


class PreflightAudit:
    def __init__(self, lang: str, presets: list, use_docker: bool,
                 use_upx: bool, tag: str, emsdk_version: str = None):
        self.lang = lang
        self.presets = presets
        self.use_docker = use_docker
        self.use_upx = use_upx
        self.tag = tag or ""
        self.emsdk_version = emsdk_version

    # --- Утилиты запуска проверочных команд ---------------------------------

    @staticmethod
    def _which(name: str) -> str:
        return shutil.which(name) or ""

    @staticmethod
    def _run_ok(cmd: list, timeout: int = 30, check: str = "") -> bool:
        """True, если команда завершилась с кодом 0 (check — подстрока вывода)."""
        try:
            proc = subprocess.run(
                cmd, capture_output=True, text=True, errors="replace",
                timeout=timeout,
            )
        except (OSError, subprocess.TimeoutExpired):
            return False
        if proc.returncode != 0:
            return False
        if check:
            return check in (proc.stdout or "") + (proc.stderr or "")
        return True

    # --- Формирование отчета -------------------------------------------------

    def _fmt_check(self, item: CheckItem) -> list:
        """Локализованные строки лога для одной проверки."""
        name = translate(self.lang, item.name_key, **item.hint_args)
        if item.level == LEVEL_OK:
            return [translate(self.lang, "log_audit_item_ok", name=name)]
        level_key = "log_audit_item_warn" if item.level == LEVEL_WARN else "log_audit_item_fail"
        lines = [translate(self.lang, level_key, name=name)]
        if item.hint_key:
            hint = translate(self.lang, item.hint_key, **item.hint_args)
            for part in hint.split("\n"):
                lines.append(translate(self.lang, "log_audit_detail", detail=part))
        return lines

    def _collect_platforms(self) -> dict:
        """scons-платформа -> список имен выбранных пресетов (порядок сохранен)."""
        groups = {}
        for preset in self.presets:
            plat = map_godot_platform_to_scons(preset.get("platform", ""))
            if not plat:
                continue
            groups.setdefault(plat, []).append(preset.get("name", "?"))
        return groups

    # --- Основной проход ------------------------------------------------------

    def run(self) -> AuditResult:
        res = AuditResult()
        platforms = self._collect_platforms()

        # --- 1. Общие проверки (нужны любому набору пресетов) --------------
        if self._which("git"):
            res.common.append(CheckItem("audit_name_git", LEVEL_OK))
        else:
            res.common.append(CheckItem(
                "audit_name_git", LEVEL_FAIL, "audit_hint_git"))

        # SCons нужен только там, где сборка идет НАТИВНО (не в docker):
        # docker-образ содержит свой SCons (RUN-самопроверка Dockerfile).
        needs_native_scons = any(
            plat in ("linuxbsd", "windows", "web")
            and not (plat == "linuxbsd" and self.use_docker)
            for plat in platforms
        )
        if needs_native_scons:
            res.common.append(self._check_native_scons())

        # Свободное место (кэш исходников и объектники растут до ~10 ГБ).
        res.common.append(self._check_disk())

        if self.use_upx:
            if self._which("upx"):
                res.common.append(CheckItem("audit_name_upx", LEVEL_OK))
            else:
                res.common.append(CheckItem(
                    "audit_name_upx", LEVEL_WARN, "audit_hint_upx"))

        # --- 2. Проверки по платформам выбранных пресетов -------------------
        for plat, preset_names in platforms.items():
            items = []
            if plat == "linuxbsd":
                items = self._check_linuxbsd()
            elif plat == "windows":
                items = self._check_windows()
            elif plat == "web":
                items = self._check_web()
            elif plat == "macos":
                items = [CheckItem("audit_name_macos", LEVEL_FAIL, "audit_hint_macos")]
            elif plat == "android":
                items = [CheckItem("audit_name_android", LEVEL_FAIL, "audit_hint_android")]
            title = translate(
                self.lang, "log_audit_platform_group",
                plat=plat, presets=", ".join(preset_names),
            )
            res.groups.append((title, items))

        # --- 3. Сводка -------------------------------------------------------
        for group_title, items in res.groups:
            for item in items:
                if item.level == LEVEL_FAIL:
                    res.fatal.append(item)
                elif item.level == LEVEL_WARN:
                    res.warns.append(item)
        for item in res.common:
            if item.level == LEVEL_FAIL:
                res.fatal.append(item)
            elif item.level == LEVEL_WARN:
                res.warns.append(item)

        # --- 4. Готовые строки лога ------------------------------------------
        res.lines.append(translate(
            self.lang, "log_audit_header", count=len(self.presets)))
        res.lines.append(translate(self.lang, "log_audit_common"))
        for item in res.common:
            res.lines.extend(self._fmt_check(item))
        for group_title, items in res.groups:
            res.lines.append(group_title)
            for item in items:
                res.lines.extend(self._fmt_check(item))
        if res.ok:
            line = translate(self.lang, "log_audit_total_ok")
            if res.warns:
                line += translate(self.lang, "log_audit_warn_suffix",
                                  count=len(res.warns))
            res.lines.append(line)
        else:
            res.lines.append(translate(
                self.lang, "log_audit_total_fail", count=len(res.fatal)))
        return res

    # --- Отдельные проверки ----------------------------------------------------

    def _check_native_scons(self) -> CheckItem:
        is_win = os.name == "nt"
        venv_python = VENV_DIR / ("Scripts/python.exe" if is_win else "bin/python")
        if not venv_python.exists():
            return CheckItem("audit_name_scons", LEVEL_FAIL,
                             "audit_hint_scons", path=str(venv_python))
        if self._run_ok([str(venv_python), "-m", "SCons", "--version"], timeout=60):
            return CheckItem("audit_name_scons", LEVEL_OK)
        return CheckItem("audit_name_scons", LEVEL_FAIL,
                         "audit_hint_scons", path=str(venv_python))

    def _check_disk(self) -> CheckItem:
        try:
            free_gb = shutil.disk_usage(str(SCRIPT_DIR)).free / (1024 ** 3)
        except OSError:
            return CheckItem("audit_name_disk", LEVEL_OK)
        free_int = int(free_gb)
        if free_gb < DISK_FAIL_GB:
            return CheckItem("audit_name_disk", LEVEL_FAIL,
                             "audit_hint_disk_fail", free=free_int)
        if free_gb < DISK_WARN_GB:
            return CheckItem("audit_name_disk", LEVEL_WARN,
                             "audit_hint_disk_warn", free=free_int)
        return CheckItem("audit_name_disk", LEVEL_OK, "audit_hint_disk_ok",
                         free=free_int)

    def _check_linuxbsd(self) -> list:
        """Linux-цель: docker-трио при включенной галочке, иначе gcc хоста."""
        if self.use_docker:
            return self._check_docker()
        if os.name == "nt":
            # Кросс-компиляция linuxbsd из-под Windows не поддерживается:
            # единственный путь — Docker (контейнер собирает Linux-бинарник).
            return [CheckItem("audit_name_linux", LEVEL_FAIL, "audit_hint_linux_win")]
        items = []
        ok_gcc = self._which("gcc") and self._which("g++")
        if ok_gcc:
            items.append(CheckItem("audit_name_gcc", LEVEL_OK))
        else:
            items.append(CheckItem("audit_name_gcc", LEVEL_FAIL, "audit_hint_gcc"))
        return items

    def _check_windows(self) -> list:
        """Windows-цель собирается всегда нативно (docker касается только Linux)."""
        if os.name == "nt":
            # На Windows-хосте тулчейн (MSVC или MinGW) не провеяем автоматически.
            return [CheckItem("audit_name_windows_toolchain", LEVEL_OK,
                              "audit_hint_windows_toolchain")]
        mingw = self._which("x86_64-w64-mingw32-g++")
        if not mingw:
            return [CheckItem("audit_name_mingw", LEVEL_FAIL, "audit_hint_mingw")]
        try:
            out = subprocess.check_output(
                [mingw, "-v"], stderr=subprocess.STDOUT, text=True, timeout=60
            )
        except (OSError, subprocess.TimeoutExpired, subprocess.CalledProcessError):
            return [CheckItem("audit_name_mingw", LEVEL_OK)]
        if "Thread model: posix" not in out:
            return [CheckItem("audit_name_mingw_threads", LEVEL_FAIL,
                              "audit_hint_mingw_threads")]
        return [CheckItem("audit_name_mingw", LEVEL_OK)]

    def _check_web(self) -> list:
        """Web-цель: emsdk обязателен на хосте (docker для web не применяется)."""
        mgr = EmsdkManager(version=self.emsdk_version)
        if not mgr.is_installed():
            return [CheckItem("audit_name_emsdk", LEVEL_FAIL, "audit_hint_emsdk",
                              path=str(EMSDK_DIR), version=mgr.version)]
        ver = mgr.detected_version()
        if not ver:
            # emcc есть, но не отвечает (битая установка/антивирус) —
            # честно блокируем: SCons упал бы с той же ошибкой позже.
            return [CheckItem("audit_name_emsdk", LEVEL_FAIL,
                              "audit_hint_emsdk_broken", path=str(EMSDK_DIR))]
        if mgr.is_version_outdated(ver):
            req = ".".join(str(p) for p in EmsdkManager.MIN_EMSCRIPTEN_VERSION)
            return [CheckItem("audit_name_emsdk", LEVEL_WARN,
                              "audit_hint_emsdk_old", found=ver, required=req,
                              path=str(EMSDK_DIR))]
        return [CheckItem("audit_name_emsdk", LEVEL_OK, "audit_hint_emsdk_ok",
                          version=ver)]

    def _check_docker(self) -> list:
        """Docker-цель linuxbsd: CLI, демон, Dockerfile, образ."""
        items = []
        if not self._which("docker"):
            return [CheckItem("audit_name_docker", LEVEL_FAIL, "audit_hint_docker")]
        items.append(CheckItem("audit_name_docker", LEVEL_OK))
        if self._run_ok(["docker", "info"], timeout=30):
            items.append(CheckItem("audit_name_docker_daemon", LEVEL_OK))
        else:
            items.append(CheckItem("audit_name_docker_daemon", LEVEL_FAIL,
                                   "audit_hint_docker_daemon"))
            return items  # демон мертв — образ дальше проверять бессмысленно
        dockerfile = SCRIPT_DIR / "Dockerfile"
        if dockerfile.exists():
            items.append(CheckItem("audit_name_dockerfile", LEVEL_OK))
        else:
            items.append(CheckItem("audit_name_dockerfile", LEVEL_FAIL,
                                   "audit_hint_dockerfile", path=str(dockerfile)))
        # Отсутствие образа — НЕ провал: builder сам построит его при сборке.
        try:
            probe = subprocess.run(
                ["docker", "image", "inspect", DOCKER_IMAGE],
                capture_output=True, timeout=30,
            )
            missing = probe.returncode != 0
        except (OSError, subprocess.TimeoutExpired):
            missing = False  # не смогли спросить — не пугаем ложной тревогой
        if missing:
            items.append(CheckItem("audit_name_docker_image", LEVEL_WARN,
                                   "audit_hint_docker_image", image=DOCKER_IMAGE))
        else:
            items.append(CheckItem("audit_name_docker_image", LEVEL_OK,
                                   "audit_hint_docker_image_ok", image=DOCKER_IMAGE))
        return items
