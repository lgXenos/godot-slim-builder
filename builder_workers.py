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

# ФОНОВЫЕ ПОТОКИ (бывшая секция 6 и 6.5 монолита): BuildWorker
# (анализ, git, scons/докер, экспорт, UPX) и CacheSizeWorker (размер кэша).

# =====================================================================

import os
import re
import shutil
import signal
import subprocess
import tempfile
import time
from pathlib import Path

from PySide6.QtCore import QThread, Signal

from builder_config import CACHE_DIR, DOCKER_IMAGE, SCRIPT_DIR, VENV_DIR
from builder_i18n import DEFAULT_LANG, translate
from builder_utils import (
    PROBE_RESULT_RE,
    SCONS_PROGRESS_RE,
    custom_config_sha,
    format_duration,
    get_dir_size_mb,
    read_build_state,
    strip_ansi,
    write_build_state,
)
from builder_analyzer import ProjectAnalyzer
from builder_presets import map_godot_platform_to_scons
from builder_emsdk import DEFAULT_EMSDK_VERSION, EMSDK_DIR, EmsdkManager
from builder_preflight import PreflightAudit

# =====================================================================
# ПАКЕТИРОВАНИЕ ЛОГА (исправление «замершего интерфейса»)
# =====================================================================
# Симптом (обратная связь от пользователя): во время docker build образа
# (фаза apt-get — сотни строк вывода в секунду) окно падало в «Не отвечает»:
# log_signal посылался на КАЖДУЮ строку, а GUI-поток обрабатывал её как
# strip_ansi + регэксп-раскраска + два moveCursor + insertHtml + перерисовка.
# На «шумных» фазах очередь событий Qt не успевала разгребаться, интерфейс
# переставал отвечать на ввод (окно «python3 не отвечает»), один тред был
# занят на 100%. Теперь воркер копит строки и отдаёт их ПОРЦИЯМИ —
# не чаще ~8 раз в секунду (или досрочно, если накопилось > 100 строк):
# одна insertHtml на порцию вместо тысячи в секунду. GUI остаётся живым,
# а содержимое лога не теряется ни одной строки.
LOG_FLUSH_INTERVAL = 0.12  # секунды между порциями лога
LOG_FLUSH_MAX_LINES = 100  # досрочный сброс порции при таком числе строк

# Пробный GDScript пост-проверки шаблона (см. _verify_template_classes).
#
# ВАЖНО (исправление «no SLIM_PROBE_RESULT output»): раньше проба
# запускалась через `--script` (standalone-скрипт extends SceneTree).
# В release-шаблоне (target=template_release, tools=no) этот режим
# недоступен: бинарник стартовал, но скрипт молча не выполнялся, и проверка
# ВСЕГДА пропускалась — тот самый симптом из лога пользователя («шаблон не
# удалось проверить локально»). Теперь проба оформлена как МИНИ-ПРОЕКТ с
# главной сценой: запуск обычной игры — базовый механизм ЛЮБОГО шаблона,
# включая release.
#
# Скрипт корневого узла сцены через ClassDB.class_exists проверяет каждое
# имя из probe_classes.txt и печатает маркер SLIM_PROBE_RESULT: так ловится
# РОВНО та ситуация, из-за которой экспортированная игра падала с
# "Could not find type ..." (autoload audio.gd не смог найти
# AudioStreamMP3) — но на этапе сборки, а не после экспорта у пользователя.
PROBE_GDSCRIPT = '''extends Node
func _ready() -> void:
\tvar txt := ""
\tvar f := FileAccess.open("res://probe_classes.txt", FileAccess.READ)
\tif f != null:
\t\ttxt = f.get_as_text()
\tvar missing: PackedStringArray = []
\tvar checked := 0
\tfor cls in txt.split("\\n"):
\t\tvar cls_name := cls.strip_edges()
\t\tif cls_name.is_empty():
\t\t\tcontinue
\t\tchecked += 1
\t\tif not ClassDB.class_exists(cls_name):
\t\t\tmissing.append(cls_name)
\tprint("SLIM_PROBE_RESULT checked=%d missing=%s" % [checked, ",".join(missing)])
\tget_tree().quit(0 if missing.is_empty() else 2)
'''

# Главная сцена пробы: без нее release-шаблон откажется запускать проект
# (а без запуска не будет и проверки). Экст-ресурс загружается по пути —
# uid для одноразовой пробы не нужен.
PROBE_TSCN = (
    '[gd_scene load_steps=2 format=3]\n'
    '\n'
    '[ext_resource type="Script" path="res://probe.gd" id="1"]\n'
    '\n'
    '[node name="Probe" type="Node"]\n'
    'script = ExtResource("1")\n'
)

# Минимальный project.godot для пробы: с явной главной сценой (res:// —
# откуда читается список классов). config_version=5 — текущий формат
# Godot 4.x.
PROBE_PROJECT_GODOT = (
    "config_version=5\n"
    "\n"
    "[application]\n"
    'config/name="slim_probe"\n'
    'run/main_scene="res://probe.tscn"\n'
)

# =====================================================================
# 6. ПОТОК СБОРКИ (QTHREAD) С ПОДДЕРЖКОЙ ОСТАНОВКИ И ПРОГРЕССА
# =====================================================================
class BuildWorker(QThread):
    log_signal = Signal(str)
    progress_signal = Signal(int)
    finished_signal = Signal(bool, float, list)

    def __init__(self, project_dir: Path, godot_bin: str, tag: str, selected_presets: list,
                 use_upx: bool, jobs: int, lang: str = DEFAULT_LANG,
                 use_docker: bool = False,
                 build_mode: str = "release",
                 text_server_mode: str = "auto",
                 emsdk_version: str = None,
                 prev_build_docker=None, prev_build_mode=None):
        super().__init__()
        self.project_dir = project_dir
        self.godot_bin = godot_bin
        self.tag = tag
        self.selected_presets = selected_presets
        self.use_upx = use_upx
        self.jobs = jobs
        # Docker-сборка Linux-шаблона (обратная совместимость со старыми ОС).
        # Только для platform=linuxbsd: только Linux-бинарник зависит от
        # GLIBC хоста — Windows/Web собираются локально, как раньше.
        self.use_docker = use_docker
        # Режим сборки (радио Прод/Дев в GUI): "release" -> target=template_release
        # + --export-release; "debug" -> target=template_debug + --export-debug.
        self.build_mode = build_mode
        # Режим текстового сервера (выпадающий список в GUI): "auto" —
        # авто-детект по шрифтам/письменностям/настройкам проекта,
        # "fb"/"adv" — принудительный выбор.
        self.text_server_mode = text_server_mode
        # Версия emsdk (Emscripten) для платформы web: обычно "latest",
        # закрепить можно ключом emsdk_version в builder_config.json.
        self.emsdk_version = emsdk_version or DEFAULT_EMSDK_VERSION
        # Состояние ПРЕДЫДУЩЕЙ сборки (из конфига GUI): для заметок в логе
        # «тулчейн/режим сменился — первая сборка будет полной, это норм».
        self.prev_build_docker = prev_build_docker
        self.prev_build_mode = prev_build_mode
        # Целевой шаблон SCons и флаг экспорта — единые для всей сборки.
        self.tpl_target = "template_debug" if build_mode == "debug" else "template_release"
        self.export_flag = "--export-debug" if build_mode == "debug" else "--export-release"
        # Язык сообщений лога фиксируется на момент запуска сборки: смена
        # языка в GUI во время сборки на уже идущий лог не влияет.
        self.lang = lang
        # Коммит тега (заполняется после checkout) — для итоговой сводки.
        self.commit = ""
        self._cancel_requested = False
        self._active_proc = None
        # Имя активного Docker-контейнера (для остановки по кнопке «Стоп»)
        # и кэш результата проверки/сборки образа (None — еще не проверяли).
        self._active_docker_container = None
        self._docker_ready = None
        # Готовые (уже локализованные) строки итоговой статистики.
        self.stats = []

    def request_cancel(self):
        self._cancel_requested = True
        # Восстановлено из базовой версии: явное сообщение в лог при отмене.
        self.log_signal.emit(translate(self.lang, "log_cancel_requested"))
        # Docker-сборка: останавливаем КОНТЕЙНЕР, а не только локальный клиент
        # `docker run` — иначе контейнер продолжит жечь CPU в фоне. После
        # `docker rm -f` клиент завершится сам (контролируем его killpg ниже).
        if self._active_docker_container:
            self.log_signal.emit(translate(
                self.lang, "log_docker_stop", name=self._active_docker_container
            ))
            try:
                subprocess.Popen(
                    ["docker", "rm", "-f", self._active_docker_container],
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                )
            except OSError:
                pass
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

    # --- Docker-сборка (чекбокс в GUI, только Linux-платформа) ------------
    def _host_uid_gid(self):
        """uid/gid текущего пользователя хоста для флага --user.

        Нужен, чтобы файлы в примонтированном кэше создавались от имени
        пользователя, а не root (иначе потом не удалить их из GUI).
        На Windows-хосте os.getuid отсутствует — там сборка пойдет от root,
        Docker Desktop сам корректно мапит права на NTFS-маунты.
        """
        uid = getattr(os, "getuid", lambda: 0)()
        gid = getattr(os, "getgid", lambda: 0)()
        return uid, gid

    def _docker_python_ok(self, env: dict) -> bool:
        """Проверяет, что python3 внутри образа >= 3.9 (минимум для Godot 4).

        Godot 4 отказывается собираться на старом Python: «Python 3.9 or
        greater required, but you have Python 3.8.10». Именно так падает
        образ, собранный из ДО-обновленного Dockerfile: системный python3
        ubuntu:20.04 — это 3.8, PPA deadsnakes там не подключался. Проверка
        — одноразовый контейнер (~0.5 сек), который молча выходит с кодом
        0 (python подходит) или 7 (python старый).
        """
        rc = self._run_subprocess_streamed(
            [
                "docker", "run", "--rm", DOCKER_IMAGE,
                "python3", "-c",
                "import sys; sys.exit(0 if sys.version_info >= (3, 9) else 7)",
            ],
            cwd=SCRIPT_DIR,
            env=env,
        )
        return rc == 0

    def _docker_build_image(self, env: dict) -> bool:
        """Строит DOCKER_IMAGE из Dockerfile рядом с builder.py.

        False при отсутствии Dockerfile или ошибке docker build (вывод
        apt/pip стримится в лог). Используется и для первой сборки образа,
        и для пересборки «устаревшего» образа со старым Python.
        """
        dockerfile = SCRIPT_DIR / "Dockerfile"
        if not dockerfile.exists():
            self.log_signal.emit(translate(
                self.lang, "log_docker_no_dockerfile", path=str(dockerfile)
            ))
            return False
        self.log_signal.emit(translate(self.lang, "log_docker_build_image"))
        rc = self._run_subprocess_streamed(
            ["docker", "build", "-t", DOCKER_IMAGE, "-f", str(dockerfile), str(SCRIPT_DIR)],
            cwd=SCRIPT_DIR,
            env=env,
        )
        if rc != 0:
            self.log_signal.emit(translate(self.lang, "log_docker_image_failed", code=rc))
            return False
        return True

    def _ensure_docker_image(self, env: dict) -> bool:
        """Проверяет Docker и образ; при необходимости строит образ из Dockerfile.

        Вызывается один раз за сборку (результат кэшируется в self._docker_ready).
        Возвращает True, если контейнерная сборка возможна; все шаги логируются.

        Образ строится в двух случаях:
        1) образа еще нет в системе — обычная первая сборка;
        2) образ есть, но «устарел»: внутри python3 < 3.9 (собран из
           до-обновленного Dockerfile, где не было deadsnakes). Такой образ
           молча пересобирается из актуального Dockerfile — иначе сборка
           падает где-то посередине компиляции с непонятной ошибкой про
           Python 3.8.
        """
        if not shutil.which("docker"):
            self.log_signal.emit(translate(self.lang, "log_docker_missing"))
            return False
        self.log_signal.emit(translate(self.lang, "log_docker_ensure", image=DOCKER_IMAGE))
        probe = subprocess.run(
            ["docker", "image", "inspect", DOCKER_IMAGE],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        if probe.returncode != 0:
            # Сценарий 1: образа нет — строим его один раз.
            if not self._docker_build_image(env):
                return False
        else:
            # Сценарий 2: образ есть, но, возможно, со старым Python.
            if not self._docker_python_ok(env):
                self.log_signal.emit(translate(
                    self.lang, "log_docker_old_python", image=DOCKER_IMAGE
                ))
                if not self._docker_build_image(env):
                    return False
                if not self._docker_python_ok(env):
                    # Dockerfile на диске тоже старый (без deadsnakes):
                    # пересборка ничего не изменила — объясняем, что делать.
                    self.log_signal.emit(translate(
                        self.lang, "log_docker_stale_python", image=DOCKER_IMAGE
                    ))
                    return False
        self.log_signal.emit(translate(self.lang, "log_docker_image_ready", image=DOCKER_IMAGE))
        return True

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

        # Пакетирование вывода (см. комментарий у LOG_FLUSH_INTERVAL):
        # строки копятся в буфер и уходят в GUI одним сигналом-порцией.
        # ВАЖНО: QThread.run() не имеет собственного event loop, поэтому
        # QTimer здесь не работает — сброс делается прямо в цикле чтения
        # по времени/количеству строк. Это не теряет ни одной строки:
        # остаток буфера сбрасывается после выхода из цикла.
        log_batch: list = []
        last_flush = time.monotonic()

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
                log_batch.append(clean_line)

            now = time.monotonic()
            # Порция уходит только если она непустая: строки «Compiling …»
            # фильтруются (не попадают в буфер), и пустые сбросы каждые
            # 120 мс засоряли бы лог пустыми строками во время компиляции.
            if log_batch and (len(log_batch) >= LOG_FLUSH_MAX_LINES
                              or now - last_flush >= LOG_FLUSH_INTERVAL):
                self.log_signal.emit("\n".join(log_batch))
                log_batch.clear()
                last_flush = now

        # Хвост вывода: всё, что накопилось с последней порции (в т.ч. при
        # остановке сборки) — сбрасываем ДО wait(), чтобы строки не «висели»
        # в буфере до конца процесса.
        if log_batch:
            self.log_signal.emit("\n".join(log_batch))

        self._active_proc.wait()
        rc = self._active_proc.returncode
        self._active_proc = None
        return rc

    def run(self):
        start_time = time.time()
        success = True
        try:
            self.progress_signal.emit(2)
            analyzer = ProjectAnalyzer(self.project_dir, lang=self.lang,
                                       godot_tag=self.tag)
            # Режим текстового сервера из GUI ("auto"/"fb"/"adv").
            analyzer.text_server_mode = self.text_server_mode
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
            # Был ли кэш ДО старта: если да и с прошлого раза сменился
            # тулчейн (Docker <-> локально) или режим (release <-> debug),
            # SCons честно пересоберет всё заново — сообщаем об этом в логе,
            # чтобы пользователь не принимал это за «сломавшийся кэш».
            src_cache_hit = src_dir.exists()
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
                # Коммит нужен и итоговой сводке (строка «Godot: тег (коммит)»).
                self.commit = commit

            if src_cache_hit:
                # Переключение Docker <-> локальная сборка меняет компилятор
                # (gcc 20.04 vs gcc 24.04): SCons считает все объекты устаревшими
                # и пересобирает проект. Это НОРМАЛЬНО, а не «кэш не работает»:
                # оба тулчейна дают корректный шаблон, просто разную GLIBC.
                if self.prev_build_docker is not None and self.prev_build_docker != self.use_docker:
                    self.log_signal.emit(translate(self.lang, "log_toolchain_changed"))
                # Смена Прод <-> Дев: другой target (template_release/debug) —
                # тоже разовая полная пересборка.
                if self.prev_build_mode is not None and self.prev_build_mode != self.build_mode:
                    old_name = translate(
                        self.lang, "mode_debug" if self.prev_build_mode == "debug" else "mode_release"
                    )
                    new_name = translate(
                        self.lang, "mode_debug" if self.build_mode == "debug" else "mode_release"
                    )
                    self.log_signal.emit(translate(
                        self.lang, "log_mode_changed", old=old_name, new=new_name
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
                # Явная фиксация режима в логе (запрос пользователя «стоит
                # собирать под прод — собирается под дев»): теперь видно,
                # какой target уйдет в SCons и каким флагом будет экспорт.
                mode_name = translate(
                    self.lang,
                    "mode_debug" if self.build_mode == "debug" else "mode_release",
                )
                self.log_signal.emit(translate(
                    self.lang, "log_build_mode",
                    mode=mode_name, target=self.tpl_target, flag=self.export_flag,
                ))
                custom_py = src_dir / "custom.py"
                # src_dir обязателен: имена модулей резолвятся по ФАКТИЧЕСКОМУ
                # содержимому modules/ исходников (minimp3 -> mp3 в 4.5+).
                # Без этого SCons молча игнорировал бы несуществующие ключи.
                analyzer.generate_custom_py(
                    custom_py, build_mode=self.build_mode,
                    src_dir=src_dir, log_fn=self.log_signal.emit,
                )

                # Отпечаток конфигурации: сравниваем только что сгенерированный
                # custom.py с тем, из которого собран шаблон в bin/ (если он
                # там есть). Так в логе сразу видно, что SCons будет
                # пересобирать только затронутые модули — например, после
                # добавления в проект mp3-файлов или классов форматов в коде.
                # (Сам custom.py SCons подхватит при запуске ниже.)
                try:
                    config_sha = custom_config_sha(custom_py.read_text(encoding="utf-8"))
                except OSError:
                    config_sha = ""
                prev_state = read_build_state(src_dir)
                if prev_state and config_sha and prev_state.get("sha256") != config_sha:
                    self.log_signal.emit(translate(self.lang, "log_config_changed"))

                # Docker-сборка включается чекбоксом и применяется ТОЛЬКО к
                # Linux-пресетам (linuxbsd): именно Linux-бинарник привязывается
                # к GLIBC хоста. Контейнер ubuntu:20.04 (GLIBC 2.31) дает
                # бинарник, запускаемый на старых дистрибутивах (п.3 ТЗ Docker).
                use_docker_here = self.use_docker and scons_plat == "linuxbsd"
                if use_docker_here and self._docker_ready is None:
                    # Проверка/сборка образа — один раз на всю сессию сборки.
                    self._docker_ready = self._ensure_docker_image(clean_env)
                if use_docker_here and not self._docker_ready:
                    continue  # причина уже напечатана в _ensure_docker_image

                # Платформа web требует emsdk (Emscripten): без него SCons
                # отвечает «Invalid target platform "web"» (tools/web.py не
                # находит emcc). Docker-режим здесь не помогает — он
                # применяется только к linuxbsd, поэтому emsdk нужен НА ХОСТЕ.
                # Аудит обязан был поймать отсутствие emsdk до сборки; здесь
                # подстраховка + подготовка окружения для scons-команды.
                emsdk_mgr = None
                run_env = clean_env
                if scons_plat == "web":
                    emsdk_mgr = EmsdkManager(version=self.emsdk_version)
                    if not emsdk_mgr.is_installed():
                        self.log_signal.emit(translate(
                            self.lang, "log_emsdk_missing", path=str(EMSDK_DIR)
                        ))
                        success = False
                        continue
                    emcc_ver = emsdk_mgr.detected_version()
                    if emcc_ver:
                        self.log_signal.emit(translate(
                            self.lang, "log_emsdk_env_ok", version=emcc_ver
                        ))

                if use_docker_here:
                    uid, gid = self._host_uid_gid()
                    # Уникальное имя контейнера: по нему «Стоп» делает docker rm -f.
                    container_name = (
                        f"godot-slim-builder-{os.getpid()}-{int(time.time() * 1000) % 10**6}"
                    )
                    self._active_docker_container = container_name
                    self.log_signal.emit(translate(
                        self.lang, "log_docker_run", image=DOCKER_IMAGE, uid=uid, gid=gid
                    ))
                    # Каталог исходников монтируется ПО ТЕМ ЖЕ абсолютным путям,
                    # что и на хосте: пути в логе/ошибках совпадают 1:1, а
                    # custom.py (он лежит в корне исходников) SCons подхватывает
                    # из -w сам. --user: файлы кэша не принадлежат root.
                    # --init: tini как PID 1 — корректная доставка сигналов и
                    # отсутствие зомби от gcc. HOME=/tmp: у uid нет записи в
                    # /etc/passwd контейнера, scons не должен искать $HOME.
                    cmd = [
                        "docker", "run", "--rm", "--init",
                        "--name", container_name,
                        "-v", f"{src_dir}:{src_dir}",
                        "-w", str(src_dir),
                        "--user", f"{uid}:{gid}",
                        "-e", "HOME=/tmp",
                        "-e", "NO_COLOR=1",
                        DOCKER_IMAGE,
                        "python3", "-m", "SCons", f"platform={scons_plat}",
                        f"target={self.tpl_target}", f"-j{self.jobs}",
                    ]
                else:
                    # target ОБЯЗАН идти явным аргументом командной строки:
                    # platform/web/detect.py (get_flags) ФОРСИРУЕТ
                    # target=template_debug для web-платформы, а SConstruct
                    # применяет платформенные флаги ко ВСЕМ значениям, кроме
                    # явно переданных в ARGUMENTS. target из custom.py для
                    # web молча перекрывался — релизный Прод-режим собирал
                    # template_debug («up to date» за секунды и пустой
                    # поиск godot.web.template_release* в bin/).
                    cmd = [
                        str(venv_python), "-m", "SCons",
                        f"platform={scons_plat}",
                        f"target={self.tpl_target}", f"-j{self.jobs}",
                    ]
                    if scons_plat == "web":
                        # Вариант потоков берется из пресета
                        # (variant/thread_support, по умолчанию Godot — no):
                        # иначе SCons соберет threads=yes, а экспортированная
                        # игра упадет в браузере без COOP/COEP заголовков.
                        threads_flag = "yes" if preset.get("thread_support") else "no"
                        cmd.append(f"threads={threads_flag}")
                        self.log_signal.emit(translate(
                            self.lang, "log_web_threads",
                            value="yes" if preset.get("thread_support") else "no",
                        ))
                        if preset.get("extensions_support"):
                            self.log_signal.emit(translate(
                                self.lang, "log_web_extensions_warn"
                            ))
                    if scons_plat == "windows":
                        cmd.extend(["d3d12=no", "angle=no", "winrt=no"])
                    # Подключение emsdk к scons-команде для platform=web.
                    # ВАЖНО: emsdk-окружение НЕ вливается в clean_env (он
                    # общий для всех пресетов) — clang из emsdk в PATH попал
                    # бы впереди gcc и сломал соседние linux/windows сборки.
                    # Используется локальный run_env только для ЭТОГО пресета.
                    if scons_plat == "web" and emsdk_mgr is not None:
                        if os.name == "nt":
                            cmd = emsdk_mgr.wrap_command_windows(cmd)
                        else:
                            merged_env = emsdk_mgr.build_env(clean_env)
                            if merged_env is None:
                                self.log_signal.emit(translate(
                                    self.lang, "log_emsdk_env_fail"
                                ))
                            else:
                                run_env = merged_env

                self.log_signal.emit(translate(self.lang, "log_scons_run", jobs=self.jobs, cmd=" ".join(cmd)))
                self.log_signal.emit(translate(self.lang, "log_scons_note"))

                try:
                    rc = self._run_subprocess_streamed(
                        cmd, cwd=src_dir, env=run_env,
                        parse_progress=True, prog_start=base_prog, prog_end=end_prog - 5
                    )
                finally:
                    # Контейнер завершен (или уже остановлен «Стоп») — сбрасываем
                    # имя, чтобы повторная отмена не трогала старый контейнер.
                    self._active_docker_container = None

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
                        f for f in bin_dir.glob(f"godot.{scons_plat}.{self.tpl_target}*")
                        if ".console." not in f.name
                    ],
                    key=os.path.getmtime,
                    reverse=True,
                )
                if scons_plat == "web":
                    # Для web экспортёру нужен именно ZIP-пакет
                    # (custom_template/release = *.zip, см.
                    # platform/web/export: _extract_template переименовывает
                    # записи godot.* в <имя проекта>.*). Рядом лежат и
                    # голые .js/.wasm — их подсовывать нельзя.
                    zip_files = [f for f in built_files if f.suffix == ".zip"]
                    if not zip_files:
                        if built_files:
                            # Голые файлы есть, а пакета нет: сборка не
                            # дошла до CreateTemplateZip — честно сообщаем.
                            self.log_signal.emit(translate(
                                self.lang, "log_web_zip_missing", dir=str(bin_dir)
                            ))
                        else:
                            self.log_signal.emit(translate(
                                self.lang, "log_template_missing",
                                plat=scons_plat, target=self.tpl_target, dir=str(bin_dir),
                            ))
                        success = False
                        continue
                    template_path = zip_files[0].resolve()
                    tpl_size_mb = template_path.stat().st_size / (1024 * 1024)
                    self.log_signal.emit(translate(
                        self.lang, "log_template_ready",
                        name=template_path.name, mb=f"{tpl_size_mb:.1f}",
                    ))
                else:
                    if not built_files:
                        self.log_signal.emit(translate(
                            self.lang, "log_template_missing",
                            plat=scons_plat, target=self.tpl_target, dir=str(bin_dir),
                        ))
                        success = False
                        continue

                    template_path = built_files[0].resolve()
                    tpl_size_mb = template_path.stat().st_size / (1024 * 1024)
                    self.log_signal.emit(translate(
                        self.lang, "log_template_ready",
                        name=template_path.name, mb=f"{tpl_size_mb:.1f}",
                    ))

                # Фиксируем отпечаток конфигурации, из которой собран ЭТОТ
                # бинарник: драй-ран GUI сравнит с ним свежий пресет и
                # предупредит, если пользователь забыл пересобрать шаблон
                # (главная причина «та же ошибка» после изменения проекта).
                write_build_state(src_dir, {
                    "sha256": config_sha,
                    "built_at": time.strftime("%Y-%m-%d %H:%M"),
                    "tag": self.tag,
                    "target": self.tpl_target,
                    "docker": bool(self.use_docker and scons_plat == "linuxbsd"),
                })

                # Статическая проверка реестра модулей: в собранном
                # register_module_types.gen.cpp должны присутствовать ВСЕ
                # включенные модули. Ловит случай «ключ модуля есть, но SCons
                # его молча не понял» (как было с minimp3/mp3) даже без
                # запуска шаблона.
                if not self._verify_module_registry(src_dir, analyzer):
                    success = False

                # Пост-проверка: реально запускаем собранный шаблон и убеждаемся,
                # что ВСЕ классы проекта (сцены, ресурсы, extends, классы
                # модулей из кода и .import) в нем зарегистрированы. Если чего-то
                # нет — игра упадет с "Could not find type ...": узнаем об этом
                # здесь, а не после экспорта (см. _verify_template_classes).
                if not self._verify_template_classes(template_path, analyzer):
                    success = False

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
            # Итоговая сводка: перед размерами из экспорта добавляем общий
            # контекст сборки (запрос пользователя «нет инфы в финале, как
            # запустится сборка: модули, режим и пр»): версия Godot, режим,
            # Docker и ПОЛНЫЙ список модулей, реально вошедших в custom.py.
            info = []
            if self.tag:
                info.append(translate(
                    self.lang, "stat_version",
                    tag=self.tag, commit=self.commit or "-",
                ))
            info.append(translate(
                self.lang, "stat_mode",
                mode=translate(
                    self.lang,
                    "mode_debug" if self.build_mode == "debug" else "mode_release",
                ),
                target=self.tpl_target, flag=self.export_flag,
            ))
            info.append(translate(
                self.lang, "stat_docker",
                value=translate(
                    self.lang, "value_yes" if self.use_docker else "value_no"
                ),
            ))
            mods = sorted(getattr(analyzer, "resolved_modules", []) or [])
            if mods:
                info.append(translate(
                    self.lang, "stat_modules",
                    count=len(mods), modules=", ".join(mods),
                ))
            # Карта версий, по которой резолвились имена модулей, и итоговый
            # текстовый сервер — «как запустится сборка» в одной сводке.
            vkey = getattr(analyzer, "version_map_key", None)
            if vkey:
                info.append(translate(self.lang, "stat_map", vkey=vkey))
            ts_final = getattr(analyzer, "text_server_final", None)
            if ts_final:
                ts_mode = translate(
                    self.lang, "ts_name_adv" if ts_final == "adv" else "ts_name_fb"
                )
                ts_line = translate(self.lang, "stat_textserver", mode=ts_mode)
                ts_reasons = getattr(analyzer, "text_server_reasons", []) or []
                if ts_final == "adv" and ts_reasons:
                    ts_line += translate(
                        self.lang, "stat_textserver_reason", reason=ts_reasons[0]
                    )
                info.append(ts_line)
            self.stats = info + self.stats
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

    def _verify_module_registry(self, src_dir: Path, analyzer) -> bool:
        """Статическая проверка: все нужные модули попали в реестр шаблона.

        SCons генерирует modules/register_module_types.gen.cpp со списком
        РЕАЛЬНО включенных модулей. Читаем этот файл после сборки и ищем в
        нем каждый модуль из resolved_modules: по вызову register_<имя>_types
        (классический формат Godot 4) или по определу MODULE_<ИМЯ>_ENABLED
        (новый формат генератора), с запасным поиском имени по границам
        слова. Ловит ситуацию «ключ в custom.py был, но SCons его молча не
        понял» (как было с minimp3 в 4.5+) даже когда пробу запустить нельзя.

        Возвращает False только при УВЕРЕННОМ отсутствии модуля в реестре;
        если сам файл реестра не найден (структура источников изменилась) —
        проверка пропускается, чтобы не блокировать сборку ложной тревогой.
        """
        gen_file = src_dir / "modules" / "register_module_types.gen.cpp"
        try:
            registry = gen_file.read_text(encoding="utf-8", errors="ignore")
        except OSError:
            self.log_signal.emit(translate(
                self.lang, "log_registry_no_file", path=str(gen_file)
            ))
            return True

        missing = []
        resolved = list(getattr(analyzer, "resolved_modules", []) or [])
        for mod in resolved:
            has_call = f"register_{mod}_types" in registry
            has_define = f"MODULE_{mod.upper()}_ENABLED" in registry
            has_word = re.search(rf"\b{re.escape(mod)}\b", registry) is not None
            if not (has_call or has_define or has_word):
                missing.append(mod)
        if not missing:
            self.log_signal.emit(translate(
                self.lang, "log_registry_ok", count=len(resolved)
            ))
            return True

        self.log_signal.emit(translate(
            self.lang, "log_registry_missing", modules=", ".join(missing)
        ))
        self.log_signal.emit(translate(self.lang, "log_registry_hint"))
        return False

    def _verify_template_classes(self, template_path: Path, analyzer) -> bool:
        """Пост-проверка: все ли классы проекта есть в собранном шаблоне.

        Запускает ТОЛЬКО ЧТО собранный шаблон headless с пробным скриптом
        (PROBE_GDSCRIPT): тот через ClassDB.class_exists проверяет каждое
        имя из списка collect_probe_classes и печатает маркер
        SLIM_PROBE_RESULT. Так «Could not find type AudioStreamMP3» ловится
        на этапе сборки, а не при первом запуске экспортированной игры.

        Возвращает False (и помечает сборку ошибкой) только когда шаблон
        УВЕРЕННО ответил, что классов нет. Если пробу запустить не удалось
        (чужая платформа, старый бинарник и т.п.) — проверка просто
        пропускается, чтобы не блокировать рабочую сборку ложной тревогой.
        """
        probe_classes = sorted(analyzer.collect_probe_classes())
        if not probe_classes:
            return True  # проект не ссылается ни на один проверяемый класс

        # Шаблон можно запустить локально только «родной» для хоста сборкой:
        # Windows-.exe под POSIX и Linux-бинарник под Windows не стартуют.
        # Web-шаблон (.zip/.wasm/.js) не запускается нигде локально —
        # статическая проверка реестра модулей уже отработала выше.
        template_suffix = template_path.suffix.lower()
        if template_suffix in (".wasm", ".js", ".zip"):
            self.log_signal.emit(translate(
                self.lang, "log_probe_skipped",
                reason=translate(self.lang, "log_probe_web_skip"),
            ))
            return True
        if os.name == "nt" and template_suffix != ".exe":
            return True
        if os.name != "nt" and template_suffix == ".exe":
            return True

        self.log_signal.emit(translate(
            self.lang, "log_probe_start", count=len(probe_classes)
        ))
        probe_dir = tempfile.mkdtemp(prefix="slim_probe_")
        try:
            (Path(probe_dir) / "project.godot").write_text(PROBE_PROJECT_GODOT, encoding="utf-8")
            (Path(probe_dir) / "probe.gd").write_text(PROBE_GDSCRIPT, encoding="utf-8")
            (Path(probe_dir) / "probe.tscn").write_text(PROBE_TSCN, encoding="utf-8")
            (Path(probe_dir) / "probe_classes.txt").write_text(
                "\n".join(probe_classes) + "\n", encoding="utf-8"
            )
            try:
                # Запуск как ОБЫЧНОГО проекта с главной сценой (см.
                # комментарий у PROBE_GDSCRIPT: --script в release-шаблоне
                # не работает). Это тот же механизм, что и запуск игры.
                proc = subprocess.run(
                    [
                        str(template_path), "--headless",
                        "--path", probe_dir,
                    ],
                    capture_output=True, text=True, errors="replace", timeout=60,
                )
            except (OSError, subprocess.TimeoutExpired) as e:
                self.log_signal.emit(translate(
                    self.lang, "log_probe_skipped", reason=str(e)
                ))
                return True

            m = PROBE_RESULT_RE.search(proc.stdout or "")
            if not m:
                # Бинарник не запустился (GLIBC, wine и т.п.) или упал до
                # пробы. Для диагностики прикладываем первые строки вывода
                # вместо молчаливого пропуска.
                snippet = " ".join(((proc.stdout or "") + (proc.stderr or "")).split())[:200]
                reason = "no SLIM_PROBE_RESULT output"
                if snippet:
                    reason += f" | output: {snippet}"
                self.log_signal.emit(translate(
                    self.lang, "log_probe_skipped", reason=reason
                ))
                return True

            missing = [c for c in m.group(2).split(",") if c]
            if missing:
                shown = ", ".join(missing[:8])
                if len(missing) > 8:
                    shown += translate(self.lang, "log_probe_more", count=len(missing) - 8)
                self.log_signal.emit(translate(
                    self.lang, "log_probe_missing", classes=shown
                ))
                self.log_signal.emit(translate(self.lang, "log_probe_missing_hint"))
                return False

            self.log_signal.emit(translate(
                self.lang, "log_probe_ok", count=m.group(1)
            ))
            return True
        finally:
            shutil.rmtree(probe_dir, ignore_errors=True)

    def _export_with_custom_template(self, preset: dict, template_path: Path, tpl_size_mb: float) -> str:
        cfg_file = self.project_dir / "export_presets.cfg"
        backup_text = cfg_file.read_text(encoding="utf-8")

        try:
            section_header = f"[preset.{preset['index']}.options]"
            # Ключ поля должен совпадать с режимом экспорта: раньше сюда
            # жестко писался custom_template/release даже в режиме Дев
            # (debug), и редактор молча игнорировал его — экспорт шел со
            # СТАНДАРТНЫМ полным шаблоном, а slim-бинарник не использовался.
            # (--export-debug ищет custom_template/debug, если он пуст —
            # берет дефолтный шаблон из export_templates.)
            tpl_key = f'custom_template/{"debug" if self.build_mode == "debug" else "release"}'
            tpl_line = f'{tpl_key}="{template_path.as_posix()}"'
            lines = backup_text.splitlines()
            new_lines = []
            in_target_section = False
            replaced = False

            for line in lines:
                stripped = line.strip()
                if stripped.startswith("["):
                    if in_target_section and not replaced:
                        new_lines.append(tpl_line)
                        replaced = True
                    in_target_section = (stripped == section_header)

                if in_target_section and stripped.startswith(f"{tpl_key}="):
                    new_lines.append(tpl_line)
                    replaced = True
                elif in_target_section and stripped.startswith("custom_template/"):
                    # Устаревший указатель другого режима (например, релизная
                    # строка, вручную прописанная в редакторе месяц назад):
                    # молча убираем. Иначе в Дев-режиме в секции остается
                    # СТАРЫЙ путь к release-бинарнику — и экспорт из
                    # редактора в режиме Прод снова возьмет старый шаблон
                    # (тот самый «Could not find type ...»).
                    continue
                else:
                    new_lines.append(line)

            if in_target_section and not replaced:
                new_lines.append(tpl_line)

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
                self.export_flag, preset["name"], str(export_out),
            ])
            before_mb = export_out.stat().st_size / (1024 * 1024)
            self.log_signal.emit(translate(self.lang, "log_export_ok", mb=f"{before_mb:.1f}"))
            # Путь готового файла в итоговой сводке (запрос пользователя:
            # «нет инфы в финале, как запустится сборка»).
            self.stats.append(translate(
                self.lang, "stat_output", path=str(export_out)
            ))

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
# 6.7. ПРЕДПОЛЕТНЫЙ АУДИТ И УСТАНОВКА EMSDK (фоновые потоки)
# =====================================================================
class PreflightWorker(QThread):
    """Запускает PreflightAudit в фоновом потоке и отдает готовый отчет.

    Аудит дергает внешние процессы (docker info, g++ -v, emcc --version,
    SCons --version) — в GUI-потоке это подвесило бы интерфейс на секунды.
    Локализованные строки отчета уходят в log_signal ПОРЦИЕЙ (одна вставка
    в лог вместо десятков), итог — сигналом audit_done(ok, audit).

    Схема по запросу пользователя: «на основании выбранных пунктов сборки
    сразу для каждого включить аудит. не прошел — не собираем». Окно на
    audit_done(ok=False) показывает диалог с проваленными пунктами (и
    кнопкой «Установить emsdk сейчас», если среди провалов emsdk) и сборку
    НЕ запускает; на ok=True сборка стартует автоматически.
    """

    log_signal = Signal(str)
    audit_done = Signal(bool, object)

    def __init__(self, lang: str, presets: list, use_docker: bool,
                 use_upx: bool, tag: str, emsdk_version: str = None):
        super().__init__()
        self.lang = lang
        self.presets = presets
        self.use_docker = use_docker
        self.use_upx = use_upx
        self.tag = tag
        self.emsdk_version = emsdk_version

    def run(self):
        audit = PreflightAudit(
            lang=self.lang, presets=self.presets,
            use_docker=self.use_docker, use_upx=self.use_upx,
            tag=self.tag, emsdk_version=self.emsdk_version,
        )
        result = audit.run()
        # Отчет одной порцией: строки уже локализованы (язык зафиксирован
        # на момент нажатия «Собрать», как у BuildWorker).
        if result.lines:
            self.log_signal.emit("\n".join(result.lines))
        self.audit_done.emit(result.ok, result)


class EmsdkWorker(QThread):
    """Установка Emscripten SDK (клон + install + activate) в фоне.

    Долгая операция (~1 ГБ загрузки, минуты): весь вывод emsdk/git
    стримится в лог GUI. Отмены нет и не нужно: операция идемпотентна,
    повторный запуск продолжит незавершенную установку (git-клон
    пропускается, если репозиторий уже на диске). По успеху окно
    перезапускает аудит и при его прохождении сразу стартует сборку.
    """

    log_signal = Signal(str)
    install_done = Signal(bool)

    def __init__(self, lang: str, version: str = None):
        super().__init__()
        self.lang = lang
        self.version = version

    def run(self):
        mgr = EmsdkManager(version=self.version, log_fn=self.log_signal.emit)
        try:
            ok = mgr.install(self.lang)
        except Exception as e:  # сеть, диск, антивирус — что угодно
            self.log_signal.emit(translate(self.lang, "log_critical", err=e))
            ok = False
        self.install_done.emit(ok)
