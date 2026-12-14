# Godot Slim 2D Builder

**Language / Язык:** [Русский](README.md) | English

A **PySide6** GUI utility for automatically building lightweight Godot 4 export templates, packaging your game, and compressing the resulting executables.

![Interface](img/demo_en.png)

---

## Key Features

* **Automated Project Analysis:** Scans scenes, scripts, resources, and `project.godot` (`.tscn`, `.tres`, `.gd`) to detect used classes and assets. Classes are collected from every text resource and matched generously against module prefixes: if a class is used in code only (e.g. `AudioStreamMP3` without a .mp3 file), the matching module stays enabled. Disables unused subsystems (3D engine, OpenXR, Vulkan when using `gl_compatibility`, extra codecs, and heavy GUI nodes), reducing the baseline 2D binary size from 70–90+ MB.
* **Module Version Map (version_map.py):** a tag-to-module-name mapping file verified against the actual `modules/` contents of real repository tags 4.0–4.8. It covers every boundary: since 4.6 `minimp3` is called `mp3`, since 4.5 `navigation` is split into `navigation_2d`/`navigation_3d`, and there is no `modules/wav` or `modules/png` directory in any 4.x release — AudioStreamWAV and PNG are provided by the engine core (this used to produce a false "Module wav does not exist..." warning; it is now an informational "no module needed" line). For tags outside the map the nearest known version is used, and the actual `modules/` set is still verified against the live sources; a new Godot release is added with a single entry in `version_map.py`.
* **Text Server Auto-Detection:** the slim template ships `text_server_fb` by default, which lacks OpenType shaping — designer font kerning got lost ("stuck" letters in fonts like Kelly Slab) and complex scripts rendered incorrectly. The builder automatically enables `text_server_adv` (HarfBuzz+ICU) when: a project font (.ttf/.otf/.woff) contains GPOS/kern tables (sfnt header parsed without third-party libraries), project texts contain scripts requiring shaping/BiDi (Arabic, Hebrew, Devanagari, Thai, CJK, Hangul, etc.), `project.godot` sets `text_driver="Advanced"`, or scripts use the TextServer API. The decision reasons are printed to the log, and the build summary shows the final choice. The GUI offers a "Text server" combo: Auto / Minimal (Fallback) / Full (Advanced).
* **Module Dependencies:** Godot silently skips a module whose dependency is disabled (can_build). The builder adds dependencies automatically (vorbis → ogg, theora → ogg + vorbis — verified against the modules' own config.py), so switching a project to .ogg/.ogv does not break the template.
* **Automatic Engine Version Detection:** Reads the version directly from your Godot binary (`--version`) and selects the matching Git tag to fetch the engine source code.
* **Size-Optimized SCons Builds:** Generates a tailored `custom.py` configuration and compiles export templates with size optimization flags (`optimize=size`, `lto=auto`, stripped debug symbols).
* **Docker Builds for Older OSes (optional):** The "Build Linux template in Docker" checkbox runs the compilation inside an `ubuntu:20.04`-based container — the binary links against GLIBC 2.31 and runs on older distros (Ubuntu 22.04/20.04, Debian, etc.). The image is built automatically, and the Stop button also stops the container itself.
* **Prod/Dev Build Mode (radio):** "Prod (release)" builds `template_release` and exports via `--export-release` (smallest size); "Dev (debug)" builds `template_debug` and exports via `--export-debug` with Godot editor debugger support. Switching the mode triggers a one-time full rebuild (the builder notes it in the log).
* **Safe Export & UPX Compression:** Temporarily injects the custom template path into `export_presets.cfg`, runs a `--headless` export (`--export-release` or `--export-debug` depending on the selected Prod/Dev mode), safely restores your original configuration file, and optionally compresses the executable down to 9–12 MB with UPX.
* **Modern Desktop Interface (PySide6):**
  * Does not depend on system `tkinter` — `PySide6` and `SCons` are automatically installed into a local `.venv` on first launch.
  * Real-time compilation progress bar and live elapsed timer.
  * Syntax-highlighted build log with automatic stripping of raw ANSI escape codes.
  * Safe build cancellation button (`SIGTERM` / process group termination) without closing the application.
  * Configurable CPU thread count to keep your system responsive during LTO linking.
  * One-click access to the build output directory, cache cleanup tools (object files or full source cache), and desktop completion notifications.

---

## System Requirements

* **Core:** Python 3.10+ and Git.
* **Local Linux Compilation:** C++ compiler and system development headers (`build-essential`, `pkg-config`, X11, Mesa, ALSA, PulseAudio, Wayland headers, etc.). Not required for Docker builds — everything is installed inside the image.
* **Docker Builds (optional):** Docker Engine (or Docker Desktop) — for building templates compatible with older distros.
* **Windows Cross-Compilation (from Linux):** `mingw-w64` package (on Debian/Ubuntu, switch the thread model to `posix` via `update-alternatives`).
* **Web Builds:** Emscripten SDK (emsdk) — the `web` platform can only be compiled with it (without it SCons reports `Invalid target platform "web"`). It installs right from the GUI: when the audit fails, press **Build → "Install emsdk now"** (~1 GB into the `godot_source_cache/emsdk/` subfolder of the shared app cache). The Godot documentation requires Emscripten 6.0.12+ — `latest` is installed by default; pin a specific version via the `emsdk_version` key in `builder_config.json`.
* **UPX Compression (optional):** `upx-ucl` or `upx` package.

### Example Dependency Setup on Ubuntu / Debian

```bash
# Core dependencies for LOCAL Linux builds
# (not needed on the host when building inside Docker)
sudo apt update
sudo apt install -y git build-essential scons pkg-config \
  libx11-dev libxcursor-dev libxinerama-dev libgl1-mesa-dev \
  libglu1-mesa-dev libasound2-dev libpulse-dev libudev-dev \
  libxi-dev libxrandr-dev libwayland-dev

# Optional: Windows cross-compilation and UPX compression
sudo apt install -y mingw-w64 upx-ucl
sudo update-alternatives --set x86_64-w64-mingw32-gcc /usr/bin/x86_64-w64-mingw32-gcc-posix
sudo update-alternatives --set x86_64-w64-mingw32-g++ /usr/bin/x86_64-w64-mingw32-g++-posix
```

---

## Quick Start

1. Run the script:
   ```bash
   python3 builder.py
   ```
   *(On first run, the utility automatically creates `.venv` and installs `PySide6` and `SCons`.)*
2. Select your Godot project folder (containing `project.godot`) and the path to your Godot editor executable.
3. Configure your export presets inside the Godot Editor (*Project -> Export*) to generate `export_presets.cfg`, then click **"Refresh Presets"** in the builder.
4. *(Optional)* Click **"Dry Run (Analyze Only)"** to generate `preview_custom.py` and inspect the enabled module list without compiling.
5. Check the desired presets, adjust the CPU thread count, optionally enable UPX compression, and click **"Build Templates & Export"**. Right after the click the builder runs a **pre-flight dependency audit** for the selected presets (gcc/mingw/emsdk/docker/scons/disk space): everything present — the build starts automatically; anything missing — the build does NOT start, and the log plus dialog show the exact list of fixes (for emsdk — with an "Install emsdk now" button: after the installation the audit re-runs and the build starts on its own).
6. *(Optional)* If your game must also run on older distros (e.g., Ubuntu 22.04 or earlier), enable the **"Build Linux template in Docker"** checkbox — see the section below.

---

## Building the Linux Template in Docker (Compatibility with Older OSes)

**Why.** A binary built on a recent distro (Ubuntu 24.04, GLIBC 2.38) refuses to start on older systems: `version 'GLIBC_2.xx' not found`. Ubuntu 20.04 ships GLIBC 2.31 — a template built inside the container runs on 20.04, 22.04, 24.04 and anything newer.

**How to enable.** Check "Build Linux template in Docker (compatible with older distros / Ubuntu 20.04+)" in the main window. Docker applies only to Linux presets (`linuxbsd`): Windows/Web presets are still built locally as before.

**What the builder does.** On the first build it creates the image from the `Dockerfile` (once, a few minutes), then runs the compilation for each Linux preset inside a container:

```bash
docker run --rm --init --name godot-slim-builder-<pid>-<ms> \
  -v <godot_source_cache/godot-<tag>>:<the same path> \
  -w <the same path> \
  --user $(id -u):$(id -g) -e HOME=/tmp -e NO_COLOR=1 \
  godot-slim-builder:20.04 \
  python3 -m SCons platform=linuxbsd -j<threads>
```

* the source directory is mounted **under the same absolute paths** as on the host — log paths match 1:1, and `custom.py` is picked up by SCons automatically;
* `--user $(id -u):$(id -g)` — built files belong to your user, not root (the cache can still be cleaned from the GUI);
* the Stop button also stops the container itself (`docker rm -f <container name>`), not just the local client;
* compilation runs on Python 3.11 inside the image: Godot 4 requires Python ≥ 3.9, while the default repositories of ubuntu:20.04 only carry 3.8 — so the `Dockerfile` installs a ready-made CPython 3.11 from python-build-standalone (a self-contained distribution with pip: no PPA, no external apt repositories; the deadsnakes PPA removed all focal packages after the 20.04 end-of-life, so the old "apt-get install python3.11" path no longer works);
* if an image built from an older version of the `Dockerfile` (with an outdated Python) is still present, the builder detects it before the build and rebuilds the image automatically — no manual action needed.

### Via docker compose

```bash
# 1) Build/refresh the image
docker compose build

# 2) One-off manual template build (adjust the paths)
GODOT_CACHE_DIR=/abs/path/godot_source_cache \
GODOT_PROJECT_DIR=/abs/path/project \
  docker compose run --rm --user "$(id -u):$(id -g)" godot-build \
    scons platform=linuxbsd -j8
```

**Image contents:** `build-essential`, `git`, `pkg-config`, Python 3.11 (built from source) + up-to-date SCons, X11/Wayland/OpenGL headers (`libx11-dev`, `libxcursor-dev`, `libxinerama-dev`, `libxi-dev`, `libxrandr-dev`, `libgl1-mesa-dev`, `libglu1-mesa-dev`, `libwayland-dev`, `wayland-protocols`), audio/udev (`libasound2-dev`, `libpulse-dev`, `libudev-dev`) and `upx-ucl`.

---

## Working Directory Structure

### Project files

* `builder.py` — entry point: auto-creates `.venv` (PySide6 + SCons) and launches the GUI;
* `builder_config.py` — paths, default language, Docker image name;
* `builder_i18n.py` — RU/EN translation dictionary (UI + log) and the `translate()` helper;
* `builder_utils.py` — ANSI stripping, time formatting, directory size calculation;
* `builder_analyzer.py` — Godot project analyzer: classes, 3D/GUI, fonts/scripts (text server choice), `custom.py` generation;
* `version_map.py` — Godot version map: "tag → modules/ directory names", rename boundaries (mp3 since 4.6, navigation since 4.5), core-provided formats (wav/png), module dependencies;
* `builder_presets.py` — `export_presets.cfg` parser, platform-to-SCons mapping;
* `builder_emsdk.py` — Emscripten SDK manager: installation (`git clone` + `emsdk install/activate`), version checks, wiring the environment into SCons for `platform=web`;
* `builder_preflight.py` — pre-flight audit of external dependencies scoped to the selected presets (a Qt-free module, runs from a background thread);
* `builder_workers.py` — background threads: pre-flight audit, emsdk installation, the build itself (git → scons/Docker → export → UPX) and cache size calculation;
* `builder_window.py` — main window, on-the-fly localization, log, control buttons;
* `Dockerfile` — build environment based on `ubuntu:20.04` (GLIBC 2.31, Python 3.11);
* `docker-compose.yml` — image build and manual runs via `docker compose`.

### Generated files (created automatically)

* `.venv/` — isolated Python virtual environment containing `PySide6` and `SCons`.
* `godot_source_cache/` — the shared app cache: cached Godot source repositories for faster subsequent builds, plus the Emscripten SDK in the `godot_source_cache/emsdk/` subfolder; `godot_source_cache/godot-<tag>/bin/` holds the built template plus `.slim_build_state.json` — a fingerprint of the config it was built from. 'Object Files Only' leaves emsdk untouched; 'Delete Entire Cache' removes it together with the cache — the next web build will offer to install it again automatically.
* `builder_config.json` — saved paths, selected presets, and UI preferences (including the Docker checkbox state).
* `preview_custom.py` — module configuration generated during a *Dry Run*.

---

## Notes & Limitations

* **`.pck` Packaging & UPX:** UPX compression only runs when the `.pck` file is exported separately (*Embed PCK* must be disabled in Godot's export settings). If resources are embedded into the binary, the UPX step is automatically skipped to prevent corrupting the executable.
* **Pre-flight dependency audit:** pressing Build first checks ONLY what the selected presets require: no Linux presets — docker is not checked; no web preset — emsdk is not required; Docker enabled — the host compiler is not needed, but docker CLI/daemon/image are checked instead. A failure blocks the entire build (no more "crashes in the middle of compilation"), while a warning (UPX, outdated Emscripten, low disk space) is informational only.
* **Web platform (emsdk):** Docker builds apply only to `linuxbsd`, so Web is always built natively and needs emsdk on the host. The emsdk environment is wired into the scons command for the web preset only (clang from emsdk never leaks into the PATH of sibling Linux/Windows builds). `target` and `threads` are passed to SCons as explicit command-line arguments: the web platform in Godot force-overrides `template_debug` via a platform flag (platform/web/detect.py), so a target from custom.py was silently ignored for web. The threads variant comes from the preset (`variant/thread_support`, Godot's default is no): the resulting `godot.web.<target>*.zip` is wired into `custom_template/release`, and the Web exporter unpacks it and renames the files after the project name.
* **Platform Support:** UPX is applied only to native Linux and Windows binaries (Web/WASM builds are skipped). On Windows, some antivirus tools may flag UPX-packed executables as false positives.
* **GLIBC Compatibility:** A template built locally is bound to the host's GLIBC version (Ubuntu 24.04 → GLIBC 2.38) and will not start on older systems (`version 'GLIBC_2.xx' not found`). For compatibility with older OSes, enable Docker builds: the ubuntu:20.04-based image produces a binary with GLIBC 2.31 that runs on any newer distro.
* **Cache & Docker <-> Local Switching:** The source/object cache is shared, but the toolchains differ (gcc 20.04 in the container vs gcc 24.04 on the host). SCons considers objects built by another compiler outdated and rebuilds everything after a switch — this is normal, not a broken cache (the builder notes it in the log). If you build the Linux template via Docker, keep the checkbox enabled. The same applies to Prod <-> Dev mode changes.
* **Build Times:** The initial compilation takes around 5–15 minutes; subsequent builds with the same module set reuse the SCons object cache and finish much faster. The first Docker image build adds a few more minutes (once: apt packages + downloading the ready-made Python 3.11 and SCons).
* **Preset ≠ binary (the main cause of `Could not find type ...` errors):** Dry Run and "Refresh Presets" show/update ONLY the config (`custom.py`). Classes appear inside the template exclusively after a successful Build. If the project changed (e.g. the code now uses `AudioStreamMP3`) but the template was not rebuilt, exports keep using the old binary and the game crashes at startup. The builder no longer lets this go unnoticed: Dry Run compares the SHA256 fingerprint of the fresh preset with the fingerprint of the last build and logs a warning when the template was built from a different config.
* **Post-build template verification:** after every build, the builder runs the produced template headless with a probe script that checks every class referenced by the project (scenes/resources, `extends`, module classes from code and `.import` files) via `ClassDB.class_exists()`. Everything present → the log says the export is safe; anything missing → the build is marked as failed with the exact list of missing classes — the same "Could not find type" diagnostics, but at build time instead of after export.
* **Tested Environment:** Tested on Ubuntu 24.04; the Docker build image is based on Ubuntu 20.04.

---

## Good to Know

* The interface language switches at the top ("Язык / Lang"), English by default; log messages are localized together with the UI.
* The log is cleared every time a new build starts; the cache size is computed in the background and shown on the "Clean cache" button.
* Cached sources are always explicitly switched to the selected tag — the log shows the actual commit (`[Git] Sources at tag ...`).
* After a build, watch for the `[Probe]` lines: "export is safe" means the template contains every class the project references. When the config changes, the log notes `[Cache] ... will rebuild only the affected modules` — that pass is fast, don't interrupt it.
* `[Audit]` lines are the pre-flight check: red `FAILED` items block the build (each one carries an exact "what to install" hint), yellow `WARNING` items do not (e.g. missing UPX or an Emscripten older than recommended).

---

## License

This project is licensed under the **Apache License 2.0** — see the [LICENSE](LICENSE) file for details.
