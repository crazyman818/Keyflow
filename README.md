# KeyFlow

**Keyboard Input Automation Research Tool** — a Windows keyboard hook framework with adaptive directional-key auto-reverse, built for studying low-level input APIs.

---

## ⚠️ Disclaimer

**This project is for EDUCATIONAL AND RESEARCH PURPOSES ONLY.**

- It demonstrates Windows input APIs: keyboard hooks (`keyboard` library), `SendInput`, `ctypes` Win32 API calls, and Tkinter UI engineering.
- **It is NOT designed for, tested with, or intended for use with any specific third-party software or game.**
- **Users are solely responsible for ensuring their use complies with all applicable laws and third-party terms of service.** The author assumes no liability for any misuse, damages, or consequences arising from the use of this software.
- If you use this tool with any application, you must verify that doing so is permitted by that application's Terms of Service.
- This software is provided "AS IS", without warranty of any kind. See [LICENSE](LICENSE).

**By using this software, you acknowledge that you have read and understood this disclaimer.**

---

## Features

- **Adaptive auto-reverse** — automatically presses the opposite directional key on release, with hold-duration-aware timing scaling
- **Rapid-trigger keyboard support** — built-in debounce for magnetic/Hall Effect keyboards (Wooting, Razer Huntsman, etc.)
- **Rapid-alternation detection** — automatically reduces response intensity during fast direction changes
- **Bounce decay** — progressive reduction of reverse strength when near boundaries
- **Pre-created consumer thread** — zero per-event thread creation overhead for minimal latency
- **Modifier-key suppression** — automatically disables when holding Space/Shift/Ctrl/Alt
- **Custom frameless UI** — Obsidian · Neon dark theme with breathing status indicator, Canvas-rendered sliders, and rounded buttons

## Requirements

- Windows 10/11
- Python 3.10+ (if running from source)
- Administrator privileges (required for keyboard hook access)

### Dependencies

```bash
pip install keyboard pynput
```

## Quick Start

### From Source

```bash
pip install keyboard pynput
python src/keyflow.py
```

### From Executable

Download the latest `.exe` from [Releases](https://github.com/YOUR_USERNAME/keyflow/releases), right-click → **Run as Administrator**.

## Controls

| Key | Action |
|-----|--------|
| **F9** | Start / Stop |
| **F8** | Toggle enable/disable |
| **Mouse scroll up** | Temporary suppression |

## Architecture

```
keyboard hook (low-level)
    │
    ▼
on_event() ──► trigger queue (SimpleQueue)
                    │
                    ▼
            consumer thread ──► delay calculation
                                    │
                                    ▼
                            KeySender.quick_tap()
                                    │
                                    ▼
                          keyboard.press / keyboard.release
```

### Delay Pipeline

```
Slider baseline (20-200ms)
    × Hold-duration scale (0.4x – 1.6x)
    × Axis bounce decay (1.0 → 0.5 → 0.25 → 0.125)
    × Rapid-alternation cap (0.25x when detected)
    ─────────────────────────────────────────
    → Final delay
```

## Build Executable

```bash
pip install pyinstaller
pyinstaller --onefile --windowed --name "KeyFlow" src/keyflow.py
```

The `.exe` will be in `dist/KeyFlow.exe`.

## License

[MIT](LICENSE) — see the license file for details.

## Author

**CrazyMan** — [GitHub](https://github.com/YOUR_USERNAME)

---

*This project is intended as a technical demonstration of Windows input API programming. No affiliation with or endorsement by any third-party software vendor.*
