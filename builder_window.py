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

# ГРАФИЧЕСКИЙ ИНТЕРФЕЙС (бывшая секция 7 монолита): главное окно,
# локализация на лету, лог, чекбоксы Docker/UPX, кнопки управления.

# =====================================================================

import html
import json
import os
import shutil
import time
from pathlib import Path

from PySide6.QtCore import Qt, QUrl, QTimer
from PySide6.QtGui import QDesktopServices, QFont, QTextCursor
from PySide6.QtWidgets import (
    QApplication, QMainWindow, QWidget, QVBoxLayout, QHBoxLayout, QGridLayout,
    QGroupBox, QLabel, QLineEdit, QPushButton, QCheckBox, QTextEdit,
    QFileDialog, QMessageBox, QProgressBar, QSpinBox, QSystemTrayIcon, QStyle,
    QComboBox, QRadioButton
)

from builder_config import CACHE_DIR, CONFIG_FILE, EMSDK_DIR, SCRIPT_DIR
from builder_i18n import DEFAULT_LANG, TRANSLATIONS, translate
from builder_utils import custom_config_sha, format_duration, read_build_state, strip_ansi
from builder_analyzer import ProjectAnalyzer
from builder_presets import detect_godot_git_tag, map_godot_platform_to_scons, parse_export_presets
from builder_workers import BuildWorker, CacheSizeWorker, EmsdkWorker, PreflightWorker

# Мягкий потолок размера лога в символах (вывод docker build/scons/git
# может занимать десятки тысяч строк). При превышении начало лога
# обрезается до половины лимита в append_log() — свежие строки всегда
# остаются видимыми. Это НЕ блоки QTextDocument: строки вставляются
# через <br> и живут в одном блоке, поэтому setMaximumBlockCount здесь
# не работает — ограничение сделано по characterCount().
LOG_MAX_CHARS = 1_500_000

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
        # Предполетный аудит (PreflightWorker) и установка emsdk (EmsdkWorker):
        # запускаются СРАЗУ после кнопки «Собрать», до самой сборки.
        self._audit_worker = None
        self._emsdk_worker = None
        # Параметры нажатия «Собрать» (замороженные на время аудита): с ними
        # стартует BuildWorker после успешного аудита — пользователь не может
        # «половину галочек перещелкать» между аудитом и сборкой.
        self._pending_build = None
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
                data.setdefault("use_docker", False)
                data.setdefault("build_mode", "release")
                data.setdefault("text_server_mode", "auto")
                data.setdefault("emsdk_version", "latest")
                data.setdefault("last_build_docker", None)
                data.setdefault("last_build_mode", None)
                return data
            except Exception:
                pass
        return {
            "project_dir": "",
            "godot_bin": shutil.which("godot") or shutil.which("godot4") or "",
            "godot_tag": "4.4-stable",
            "selected_presets": [],
            "use_upx": False,
            "use_docker": False,
            "build_mode": "release",
            "text_server_mode": "auto",
            "emsdk_version": "latest",
            "last_build_docker": None,
            "last_build_mode": None,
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
        self.config["use_docker"] = self.use_docker_check.isChecked()
        self.config["build_mode"] = (
            "debug" if self.rb_mode_debug.isChecked() else "release"
        )
        self.config["text_server_mode"] = self.ts_combo.currentData() or "auto"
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

        # Чекбокс Docker-сборки (обратная совместимость со старыми ОС):
        # Linux-шаблон собирается в контейнере ubuntu:20.04 (GLIBC 2.31),
        # поэтому бинарник не привязывается к свежему GLIBC хоста (п.3 ТЗ Docker).
        # Windows/Web пресеты при этом собираются локально, как раньше.
        self.use_docker_check = QCheckBox()
        self.use_docker_check.setChecked(self.config.get("use_docker", False))
        self.use_docker_check.toggled.connect(self._save_config)
        actions_layout.addWidget(self.use_docker_check)

        # Радио-переключатель Прод/Дев (запрос пользователя: при экспорте
        # Godot спрашивал «с отладкой или без» — теперь это явный выбор в
        # builder'е): release -> target=template_release + --export-release
        # (минимум размера), debug -> target=template_debug + --export-debug
        # (поддержка отладчика редактора Godot).
        mode_row = QHBoxLayout()
        self.lbl_build_mode = QLabel()
        mode_row.addWidget(self.lbl_build_mode)
        self.rb_mode_release = QRadioButton()
        self.rb_mode_debug = QRadioButton()
        (self.rb_mode_debug if self.config.get("build_mode", "release") == "debug"
         else self.rb_mode_release).setChecked(True)
        self.rb_mode_release.toggled.connect(self._save_config)
        self.rb_mode_debug.toggled.connect(self._save_config)
        mode_row.addWidget(self.rb_mode_release)
        mode_row.addWidget(self.rb_mode_debug)

        # Выбор текстового сервера: авто-детект (шрифты GPOS/kern, сложные
        # письменности, text_driver в project.godot) или принудительно
        # Fallback/Advanced. Значение хранится в itemData — пере-перевод
        # интерфейса меняет только тексты, выбор сохраняется.
        self.lbl_text_server = QLabel()
        mode_row.addWidget(self.lbl_text_server)
        self.ts_combo = QComboBox()
        for ts_data in ("auto", "fb", "adv"):
            self.ts_combo.addItem("", ts_data)
        saved_ts = self.config.get("text_server_mode", "auto")
        ts_idx = self.ts_combo.findData(saved_ts)
        self.ts_combo.setCurrentIndex(ts_idx if ts_idx >= 0 else 0)
        self.ts_combo.currentIndexChanged.connect(self._save_config)
        mode_row.addWidget(self.ts_combo)

        mode_row.addStretch()
        self.lbl_mode_hint = QLabel()
        self.lbl_mode_hint.setStyleSheet("color: #666666;")
        mode_row.addWidget(self.lbl_mode_hint)
        actions_layout.addLayout(mode_row)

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
        # Ограничение длины лога — см. LOG_MAX_CHARS и append_log(): строки
        # вставляются как <br> внутри одного блока QTextDocument, поэтому
        # document().setMaximumBlockCount() тут НЕ работает (блок всегда один).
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
        self.use_docker_check.setText(self.t("chk_docker"))
        self.lbl_build_mode.setText(self.t("lbl_build_mode"))
        self.rb_mode_release.setText(self.t("mode_release"))
        self.rb_mode_debug.setText(self.t("mode_debug"))
        self.lbl_mode_hint.setText(self.t("lbl_mode_hint"))
        self.lbl_text_server.setText(self.t("lbl_text_server"))
        for i in range(self.ts_combo.count()):
            self.ts_combo.setItemText(i, self.t(f"ts_{self.ts_combo.itemData(i)}"))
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
                "[Ошибка]", "[Критическая ошибка]", "[Ошибка шаблона]",
                "[Error]", "[Template error]", "[Critical error]",
                "Error", "FAILED", "error:", "scons: ***", "НЕ ПРОЙДЕНО")):
            color = "#f44747"  # Красный
        elif any(k in clean_msg for k in (
                "[Успех]", "[Готово]", "[Success]", "[Done]", "scons: done")):
            color = "#4ec9b0"  # Бирюзово-зеленый
        elif any(k in clean_msg for k in (
                "[Пропуск", "[Отмена]", "[Внимание]", "[Skip", "[Cancel",
                "Пропуск", "Skipping", "warning:", "Warning:",
                "ПРЕДУПРЕЖДЕНИЕ", "WARNING")):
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
        """Добавляет в лог строку или ПОРЦИЮ строк (разделитель \n).

        BuildWorker (см. LOG_FLUSH_INTERVAL в builder_workers.py) отдаёт вывод
        порциями: один insertHtml
        на порцию вместо тысяч одиночных вставок в секунду. Раскраска
        всё равно делается построчно (как в базовой версии), но
        moveCursor/перерисовка выполняются один раз на порцию — GUI-поток
        успевает обрабатывать ввод даже на «шумных» фазах apt-get/docker.
        """
        clean_msg = strip_ansi(msg)
        if "\n" in clean_msg:
            html_chunk = "<br>".join(
                self._colorize_log_line(line)
                for line in clean_msg.split("\n")
                if line
            )
        else:
            html_chunk = self._colorize_log_line(clean_msg)
        # Вставка через insertHtml (как в базовой версии) — сохраняет
        # цвета строк и корректно показывает пустые строки-разделители.
        self.log_text.moveCursor(QTextCursor.MoveOperation.End)
        self.log_text.insertHtml(html_chunk + "<br>")
        # Ограничение длины лога (см. LOG_MAX_CHARS): самая редкая операция —
        # срабатывает раз на сотни тысяч символов, зато документ не растет
        # бесконечно (вывод docker build/scons достигает десятков тысяч строк).
        doc = self.log_text.document()
        if doc.characterCount() > LOG_MAX_CHARS:
            cut = QTextCursor(doc)
            cut.setPosition(0, QTextCursor.MoveMode.MoveAnchor)
            cut.setPosition(doc.characterCount() - LOG_MAX_CHARS // 2,
                            QTextCursor.MoveMode.KeepAnchor)
            cut.removeSelectedText()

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
            # emsdk (внутри кэша) исключается: его внутренний кэш системных
            # библиотек (.o/.a) emcc пересоберет сам при следующей web-сборке,
            # а сносить его «объектной чисткой» — лишние минуты впустую.
            for root, dirs, files in os.walk(CACHE_DIR):
                if Path(root) == CACHE_DIR and "emsdk" in dirs:
                    dirs.remove("emsdk")  # обрезать ветку на верхнем уровне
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
            # emsdk теперь живет внутри кэша (godot_source_cache/emsdk) и
            # удаляется вместе с ним. Пользователю честно сообщаем, что
            # тулчейн снесен и при следующей web-сборке будет предложена
            # его установка (аудит -> «Установить emsdk сейчас»). Это
            # осознанный выбор: одна кэш-папка для всего, что скачивает
            # билдер, без отдельных папок рядом с кодом.
            emsdk_was_there = EMSDK_DIR.exists()
            shutil.rmtree(CACHE_DIR, ignore_errors=True)
            # Освобождено всё содержимое; если фоновый подсчет еще не успел
            # выполниться, точный объем неизвестен — в лог попадает 0.0.
            freed_mb = self._cache_size_mb if self._cache_size_mb is not None else 0.0
            self.append_log(self.t("log_cache_all", path=str(CACHE_DIR), mb=f"{freed_mb:.1f}"))
            if emsdk_was_there:
                self.append_log(self.t("log_cache_emsdk_removed"))
            # Папка удалена — актуальный размер кэша теперь 0, без нового скана.
            self._cache_size_mb = 0.0
            self.btn_clean_cache.setText(self._clean_cache_btn_text())

    def _run_analyze_only(self):
        pdir = Path(self.project_edit.text().strip())
        if not (pdir / "project.godot").exists():
            QMessageBox.critical(self, self.t("err_title"), self.t("err_invalid_project"))
            return
        self._save_config()
        analyzer = ProjectAnalyzer(pdir, lang=self.lang,
                                   godot_tag=self.tag_edit.text().strip())
        # Режим текстового сервера из GUI — превью должно совпадать со сборкой.
        analyzer.text_server_mode = self.ts_combo.currentData() or "auto"
        analyzer.scan(self.append_log)
        preview_file = SCRIPT_DIR / "preview_custom.py"
        # Превью генерируем с тем же режимом, что выбран в GUI: отпечаток
        # должен быть сравним с отпечатком последней сборки (target= строка
        # в custom.py отличается между Прод и Дев — иначе было бы ложное
        # предупреждение «шаблон устарел» при смене режима).
        build_mode = "debug" if self.rb_mode_debug.isChecked() else "release"
        # Имена модулей резолвим по ФАКТИЧЕСКОМУ кэшу исходников (если он
        # уже скачан): minimp3 -> mp3 и т.п. Тогда превью совпадает с тем,
        # что реально уйдет в SCons при сборке, и отпечаток SHA256 не дает
        # ложных предупреждений «шаблон устарел».
        src_dir_guess = CACHE_DIR / f"godot-{self.tag_edit.text().strip()}"
        analyzer.generate_custom_py(
            preview_file, build_mode=build_mode,
            src_dir=src_dir_guess if src_dir_guess.exists() else None,
            log_fn=self.append_log,
        )
        self.append_log(self.t("log_preview_saved", path=str(preview_file)) + "\n")
        self._warn_stale_template(preview_file.read_text(encoding="utf-8"))

    def _warn_stale_template(self, config_text: str):
        """Драй-ран: предупредить, если бинарник в кэше собран из другого пресета.

        Исправление «та же ошибка» (Could not find type AudioStreamMP3):
        пользователь обновил пресет, увидел в превью правильный custom.py
        (module_minimp3_enabled = "yes"), но шаблон в godot_source_cache/bin
        остался от старой сборки без этого модуля — и экспортированная игра
        продолжала падать. Превью конфиг НЕ меняет: классы появляются в
        бинарнике только после «Собрать». Сравниваем SHA256 свежего
        custom.py с отпечатком последней успешной сборки (см.
        custom_config_sha / write_build_state в builder_utils.py) и прямо
        в логе говорим, что нужна пересборка.
        """
        tag = self.tag_edit.text().strip()
        state = read_build_state(CACHE_DIR / f"godot-{tag}")
        if state is None:
            self.append_log(self.t("log_no_template_yet", tag=tag))
            return
        if state.get("sha256") != custom_config_sha(config_text):
            self.append_log(self.t(
                "log_stale_template", when=str(state.get("built_at", "?"))
            ))

    def _start_build(self):
        """Вход в сборку: сначала ПРЕДПОЛЕТНЫЙ АУДИТ, затем сама сборка.

        Ранее проверки зависимостей были раскиданы по коду и срабатывали
        «по ходу дела» (mingw — в цикле пресетов, Docker — перед первым
        linuxbsd-пресетом), а отсутствие emsdk приводило к падению SCons
        посередине (`Invalid target platform "web"`). По запросу пользователя
        («на основании выбранных пунктов сборки — сразу для каждого включить
        аудит; не прошел — не собираем») теперь СРАЗУ после кнопки «Собрать»
        запускается PreflightWorker: он собирает ВСЕ зависимости, нужные
        именно выбранным пресетам, и либо пропускает сборку дальше, либо
        останавливает ее с точным списком «что починить».

        Параметры сборки замораживаются в self._pending_build: между аудитом
        и запуском воркера они не могут измениться от щелчков по галочкам.
        """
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

        # п.4 ТЗ: лог обнуляется при каждом запуске (в т.ч. перед аудитом и
        # повторным аудитом после установки emsdk).
        self.log_text.clear()

        build_mode = "debug" if self.rb_mode_debug.isChecked() else "release"
        self._pending_build = {
            "project_dir": pdir,
            "godot_bin": self.godot_bin_edit.text().strip(),
            "tag": self.tag_edit.text().strip(),
            "presets": selected,
            "use_upx": self.use_upx_check.isChecked(),
            "jobs": self.jobs_spin.value(),
            "use_docker": self.use_docker_check.isChecked(),
            "build_mode": build_mode,
            "text_server_mode": self.ts_combo.currentData() or "auto",
            "emsdk_version": self.config.get("emsdk_version", "latest"),
        }

        self._lock_ui_for_aux(True)
        self._set_status("status_audit")
        self.append_log(self.t("log_audit_started"))

        self._audit_worker = PreflightWorker(
            lang=self.lang,
            presets=selected,
            use_docker=self._pending_build["use_docker"],
            use_upx=self._pending_build["use_upx"],
            tag=self._pending_build["tag"],
            emsdk_version=self._pending_build["emsdk_version"],
        )
        self._audit_worker.log_signal.connect(self.append_log)
        self._audit_worker.audit_done.connect(self._on_audit_done)
        self._audit_worker.start()

    def _lock_ui_for_aux(self, locked: bool):
        """Блокировка контролов на время аудита/установки emsdk.

        Отличие от фазы сборки: кнопка «Стоп» не активируется — у аудита
        и emsdk-install нет останавливаемых сборочных процессов (аудит
        занимает секунды, установка emsdk завершается сама).
        """
        self.btn_build.setEnabled(not locked)
        self.btn_analyze.setEnabled(not locked)
        self.btn_clean_cache.setEnabled(not locked)
        # Язык лога фиксируется на момент запуска аудита — блокируем
        # переключение, чтобы сообщения GUI и воркеров не смешивались.
        self.lang_combo.setEnabled(not locked)
        if locked:
            self.btn_stop.setEnabled(False)
            self._set_stop_running(False)

    def _on_audit_done(self, ok: bool, audit):
        self._audit_worker = None
        if ok:
            self.append_log(self.t("log_audit_ok"))
            self._launch_build(self._pending_build)
            return

        # Аудит НЕ ПРОЙДЕН — не собираем (пользовательская схема:
        # «не прошел — не собираем; если все устраивает — работаем»).
        self._lock_ui_for_aux(False)
        self._set_status("status_error")
        self.append_log(self.t("log_audit_fail"))

        # Диалог со списком проваленных пунктов. Если среди провалов emsdk —
        # предлагаем установить его прямо сейчас одной кнопкой.
        fatal_names = []
        emsdk_fatal = False
        for item in audit.fatal:
            fatal_names.append("• " + translate(self.lang, item.name_key, **item.hint_args))
            if item.name_key == "audit_name_emsdk":
                emsdk_fatal = True
        dlg = QMessageBox(self)
        dlg.setIcon(QMessageBox.Icon.Critical)
        dlg.setWindowTitle(self.t("audit_dlg_title"))
        dlg.setText(self.t("audit_dlg_text", items="\n".join(fatal_names) + "\n\n"))
        btn_install = None
        if emsdk_fatal:
            btn_install = dlg.addButton(
                self.t("audit_btn_install_emsdk"), QMessageBox.ButtonRole.ActionRole
            )
        dlg.addButton(self.t("audit_btn_close"), QMessageBox.ButtonRole.RejectRole)
        dlg.exec()
        if btn_install is not None and dlg.clickedButton() is btn_install:
            self._start_emsdk_install()

    def _start_emsdk_install(self):
        """Кнопка «Установить emsdk сейчас» из диалога проваленного аудита.

        Долгая операция (~1 ГБ): весь вывод стримится в лог. По успеху
        запускается повторный аудит — при его прохождении сборка стартует
        сама (пользователь больше ничего нажимать не должен).
        """
        self._lock_ui_for_aux(True)
        self._set_status("status_emsdk")
        self._emsdk_worker = EmsdkWorker(
            lang=self.lang, version=self.config.get("emsdk_version", "latest")
        )
        self._emsdk_worker.log_signal.connect(self.append_log)
        self._emsdk_worker.install_done.connect(self._on_emsdk_installed)
        self._emsdk_worker.start()

    def _on_emsdk_installed(self, ok: bool):
        self._emsdk_worker = None
        if ok and self._pending_build is not None:
            self.append_log(self.t("log_audit_recheck"))
            self._start_build()  # повторный аудит -> при успехе сборка стартует сама
        else:
            self._lock_ui_for_aux(False)
            self._set_status("status_error")

    def _launch_build(self, params: dict):
        """Запуск BuildWorker с замороженными на аудите параметрами."""
        self._lock_ui_for_aux(True)
        self.btn_stop.setEnabled(True)
        self._set_stop_running(True)  # п.3 ТЗ: ярко-красная только во время сборки
        self._set_status("status_running")
        self.progress_bar.setValue(0)

        self.build_start_ts = time.time()
        self.timer_label.setText(self.t("time_prefix") + "00:00")
        self.elapsed_timer.start()

        # Предыдущее состояние (из конфига): воркер использует его для
        # заметок «тулчейн/режим сменился — будет полная пересборка».
        prev_docker = self.config.get("last_build_docker")
        prev_mode = self.config.get("last_build_mode")
        self.config["last_build_docker"] = params["use_docker"]
        self.config["last_build_mode"] = params["build_mode"]
        self._save_config()

        self.worker = BuildWorker(
            project_dir=params["project_dir"],
            godot_bin=params["godot_bin"],
            tag=params["tag"],
            selected_presets=params["presets"],
            use_upx=params["use_upx"],
            jobs=params["jobs"],
            lang=self.lang,
            use_docker=params["use_docker"],
            build_mode=params["build_mode"],
            text_server_mode=params["text_server_mode"],
            emsdk_version=params["emsdk_version"],
            prev_build_docker=prev_docker,
            prev_build_mode=prev_mode,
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
        # Параметры последнего «нажатия» отработаны: следующий «Собрать»
        # начнет с нового аудита и новых замороженных параметров.
        self._pending_build = None
