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

# ГЛАВНЫЙ ФАЙЛ (точка входа). Раньше весь код жил в одном builder.py —
# теперь он разложен по модулям рядом:
#   builder_config.py  — пути, язык по умолчанию, ранняя читка конфига;
#   builder_i18n.py    — словарь переводов RU/EN и translate();
#   builder_utils.py   — чистка ANSI, форматирование времени, размер каталога;
#   builder_analyzer.py — анализатор проекта Godot и генератор custom.py;
#   builder_presets.py — парсер export_presets.cfg, маппинг платформ;
#   builder_workers.py — BuildWorker (git/scons/Docker/UPX) и CacheSizeWorker;
#   builder_window.py  — главное окно PySide6.
# Запуск: python3 builder.py  (модули импортируются из каталога скрипта).

# =====================================================================
# АВТО-РАЗВЕРТЫВАНИЕ VENV И ЗАВИСИМОСТЕЙ (бывшая секция 2 монолита)
# =====================================================================
import os
import sys
import subprocess

from builder_config import UI_LANG, VENV_DIR
from builder_i18n import translate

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

# GUI-зависимости импортируются ТОЛЬКО после ensure_venv(): к этому моменту
# внутри .venv гарантированно установлены PySide6 и SCons.
from PySide6.QtWidgets import QApplication

from builder_window import SlimBuilderWindow

if __name__ == "__main__":
    app = QApplication(sys.argv)
    window = SlimBuilderWindow()
    window.show()
    sys.exit(app.exec())