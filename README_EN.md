# Godot Slim 2D Builder

**Language / Язык:** [Русский](README.md) | English

A **PySide6** GUI utility for automatically building lightweight Godot 4 export templates, packaging your game, and compressing the resulting executables.

![Interface](img/demo_en.png)

---

## Key Features

* **Automated Project Analysis:** Scans scenes, scripts, resources, and `project.godot` (`.tscn`, `.tres`, `.gd`) to detect used classes and assets. Disables unused subsystems (3D engine, OpenXR, Vulkan when using `gl_compatibility`, extra codecs, and heavy GUI nodes), reducing the baseline 2D binary size from 70–90+ MB.
* **Automatic Engine Version Detection:** Reads the version directly from your Godot binary (`--version`) and selects the matching Git tag to fetch the engine source code.
* **Size-Optimized SCons Builds:** Generates a tailored `custom.py` configuration and compiles export templates with size optimization flags (`optimize=size`, `lto=auto`, stripped debug symbols).
* **Safe Export & UPX Compression:** Temporarily injects the custom template path into `export_presets.cfg`, runs `--headless --export-release`, safely restores your original configuration file, and optionally compresses the executable down to 9–12 MB with UPX.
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
* **Linux Compilation:** C++ compiler and system development headers (`build-essential`, `pkg-config`, X11, Mesa, ALSA, PulseAudio, Wayland headers, etc.).
* **Windows Cross-Compilation (from Linux):** `mingw-w64` package (on Debian/Ubuntu, switch the thread model to `posix` via `update-alternatives`).
* **UPX Compression (optional):** `upx-ucl` or `upx` package.

### Example Dependency Setup on Ubuntu / Debian

```bash
# Core dependencies for Linux builds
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
   python3 godot_slim_builder_pyside6.py
   ```
   *(On first run, the utility automatically creates `.venv` and installs `PySide6` and `SCons`.)*
2. Select your Godot project folder (containing `project.godot`) and the path to your Godot editor executable.
3. Configure your export presets inside the Godot Editor (*Project -> Export*) to generate `export_presets.cfg`, then click **"Refresh Presets"** in the builder.
4. *(Optional)* Click **"Dry Run (Analyze Only)"** to generate `preview_custom.py` and inspect the enabled module list without compiling.
5. Check the desired presets, adjust the CPU thread count, optionally enable UPX compression, and click **"Build Templates & Export"**.

---

## Working Directory Structure

All working files are kept inside the script's directory and can be cleanly removed along with it:

* `.venv/` — isolated Python virtual environment containing `PySide6` and `SCons`.
* `godot_source_cache/` — cached Godot source repositories for faster subsequent builds.
* `builder_config.json` — saved paths, selected presets, and UI preferences.
* `preview_custom.py` — module configuration generated during a *Dry Run*.

---

## Notes & Limitations

* **`.pck` Packaging & UPX:** UPX compression only runs when the `.pck` file is exported separately (*Embed PCK* must be disabled in Godot's export settings). If resources are embedded into the binary, the UPX step is automatically skipped to prevent corrupting the executable.
* **Platform Support:** UPX is applied only to native Linux and Windows binaries (Web/WASM builds are skipped). On Windows, some antivirus tools may flag UPX-packed executables as false positives.
* **Build Times:** The initial compilation takes around 5–15 minutes; subsequent builds with the same module set reuse the SCons object cache and finish much faster.
* **Tested Environment:** Tested on Ubuntu 24.04.

---

## License

This project is licensed under the **Apache License 2.0** — see the [LICENSE](LICENSE) file for details.
