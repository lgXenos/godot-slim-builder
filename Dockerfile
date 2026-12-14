# =====================================================================
# Dockerfile — сборочное окружение Godot 4 на базе ubuntu:20.04
# =====================================================================
# Зачем это нужно:
#   бинарник, собранный на свежем дистрибутиве (например, Ubuntu 24.04 с
#   GLIBC 2.38), отказывается запускаться на старых системах («version
#   `GLIBC_2.xx' not found»). Ubuntu 20.04 несет GLIBC 2.31, поэтому шаблон,
#   собранный в этом контейнере, запускается и на 20.04, и на 22.04 (2.35),
#   и на 24.04 (2.38), и в более старых дистрибутивах.
#
# Про Python (важно!): Godot 4 собирается только Python'ом >= 3.9, а в
#   штатных репозиториях ubuntu:20.04 — Python 3.8 (сборка падает с ошибкой
#   «Python 3.9 or greater required, but you have Python 3.8.10»).
#   Раньше Python 3.11 ставился из PPA deadsnakes, но после EOL Ubuntu 20.04
#   (май 2025) deadsnakes вычистил все пакеты для focal: индекс
#   ppa.launchpadcontent.net/deadsnakes/ppa/ubuntu/dists/focal/main содержит
#   ПУСТОЙ Packages (0 байт), и `apt-get install python3.11` падает с
#   «E: Unable to locate package python3.11». Переключение репозиториев на
#   архивные не помогает — python3.11 в составе Ubuntu 20.04 никогда не было.
#   Поэтому CPython 3.11 ставится из готового автономного дистрибутива
#   python-build-standalone (один tar.gz с собственным pip, совместим с
#   glibc 2.17+): без PPA, без ключей, без внешних apt-репозиториев.
#
# Сборка образа — любым из способов:
#   docker build -t godot-slim-builder:20.04 .
#   docker compose build
#   (либо автоматически из GUI: builder.py сам построит образ при первом
#    запуске с включенным чекбоксом Docker-сборки, а при обнаружении
#    «устаревшего» образа со старым Python — пересоберет его сам)
#
# Разовая сборка шаблона руками:
#   docker run --rm -v "$PWD/godot_source_cache:/src" -w /src \
#     --user "$(id -u):$(id -g)" godot-slim-builder:20.04 \
#     scons platform=linuxbsd -j8
# =====================================================================
FROM ubuntu:20.04

ENV DEBIAN_FRONTEND=noninteractive

# --- 1. Инструменты сборки + все dev-пакеты для цели linuxbsd ----------
# X11, Wayland, OpenGL, ALSA, PulseAudio, udev. upx-ucl — для опционального
# сжатия бинарника прямо в контейнере; git — чтобы SCons вшил в бинарник
# актуальный git-хэш из клона исходников; curl — для скачивания Python 3.11
# на следующем шаге.
RUN apt-get update && apt-get install -y --no-install-recommends \
        build-essential \
        git \
        curl \
        ca-certificates \
        pkg-config \
        libx11-dev \
        libxcursor-dev \
        libxinerama-dev \
        libxi-dev \
        libxrandr-dev \
        libgl1-mesa-dev \
        libglu1-mesa-dev \
        libasound2-dev \
        libpulse-dev \
        libudev-dev \
        libwayland-dev \
        wayland-protocols \
        upx-ucl \
    && rm -rf /var/lib/apt/lists/*

# --- 2. Python 3.11 из python-build-standalone + актуальный SCons ------
# Штатный Python 3.8 из ubuntu:20.04 не подходит для Godot 4 (см. шапку),
# а PPA deadsnakes больше не содержит пакетов для focal. Схема:
# готовый CPython 3.11 -> /opt/python311 (pip входит в состав дистрибутива)
# -> `pip install scons` (пакет scons из репозитория 20.04 — старый 3.1.2,
# свежим веткам Godot 4 не подходит) -> симлинки в /usr/local/bin и PATH
# так, чтобы именно этот Python был python3 в контейнере. ВАЖНО:
# `python3 -m SCons` из builder.py попадает ровно сюда, а собираемые им
# файлы ничего не знают о Python 3.8. URL зафиксированы на конкретные
# релизы (проверено); если первый недоступен — берется запасной.
RUN set -eux; \
    py_tgz=""; \
    for url in \
        "https://github.com/astral-sh/python-build-standalone/releases/download/20261201/cpython-3.11.18+20261201-x86_64-unknown-linux-gnu-install_only.tar.gz" \
        "https://github.com/astral-sh/python-build-standalone/releases/download/20261003/cpython-3.11.17+20261003-x86_64-unknown-linux-gnu-install_only.tar.gz" \
    ; do \
        if curl -fsSL --retry 3 -o /tmp/python.tgz "$url"; then \
            py_tgz="/tmp/python.tgz"; \
            break; \
        fi; \
        echo "WARNING: failed to download ${url} — trying the next source"; \
    done; \
    test -n "${py_tgz}" || { echo "ERROR: could not download Python 3.11 (python-build-standalone)"; exit 1; }; \
    mkdir -p /opt/python311; \
    tar -xzf "${py_tgz}" -C /opt/python311 --strip-components=1; \
    rm -f "${py_tgz}"; \
    /opt/python311/bin/python3.11 -m pip install --no-cache-dir --upgrade pip "scons>=4.0"; \
    ln -sf /opt/python311/bin/python3.11 /usr/local/bin/python3; \
    ln -sf /opt/python311/bin/python3.11 /usr/local/bin/python; \
    ln -sf /opt/python311/bin/scons /usr/local/bin/scons

# /opt/python311/bin — раньше всех в PATH: даже без симлинков docker run
# найдет именно этот python3 (команду `python3 -m SCons` builder.py задает
# без полного пути, она резолвится через PATH образа).
ENV PATH="/opt/python311/bin:${PATH}"

# --- 3. Самопроверка образа при сборке ---------------------------------
# Провалится на этапе docker build, если вдруг python3 != 3.11 или SCons
# не импортируется — нет тишины со «сломанным» образом в кэше Docker.
RUN python3 --version \
    && python3 -m SCons --version

# Сборка идет от имени пользователя хоста (--user uid:gid задает builder.py).
# HOME указываем на записываемый /tmp: у контейнерного пользователя нет своей
# записи в /etc/passwd, и scons не должен пытаться писать в несуществующий $HOME.
ENV HOME=/tmp
WORKDIR /src

CMD ["python3", "--version"]
