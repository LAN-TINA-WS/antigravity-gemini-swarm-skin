# antigravity-gemini-swarm-skin

Full-Window Prism Catgirl & Nebula Gradient Theme (V31 Zero-Jank) + 91-Sprite Catgirl Swarm UI Skin for Google Antigravity

[中文](README.md) | English

[![Antigravity](https://img.shields.io/badge/Antigravity-v2.43.0-0078D4)](#key-features)
[![Theme Engine](https://img.shields.io/badge/Theme%20Engine-V31%20Zero--Jank-66CCFF)](#key-features)
[![Stars](https://img.shields.io/github/stars/LAN-TINA-WS/antigravity-gemini-swarm-skin?style=flat&color=E5C07B)](https://github.com/LAN-TINA-WS/antigravity-gemini-swarm-skin/stargazers)
[![Platform](https://img.shields.io/badge/Platform-Windows-0078D4)](#quick-start)
<br>
[![Python](https://img.shields.io/badge/Python-%3E%3D%203.9%20(Zero%20Deps)-3776AB)](#requirements)
[![Sprites](https://img.shields.io/badge/Sprites-91%20WebP%20%C2%B7%2010.5%20MiB-D874A4)](#project-structure)
[![Accent](https://img.shields.io/badge/Accent-%2366CCFF-66CCFF)](#one-click-66ccff-light-blue-accent-configuration)
[![i18n Compat](https://img.shields.io/badge/i18n-Antigravity--Chinese--Localization-4CBB17)](https://github.com/antigravity-cn-community/Antigravity-Chinese-Localization)
[![License](https://img.shields.io/badge/license-MIT-4CBB17)](LICENSE)

> **Quick Navigation**: [Showcase](#showcase) · [Key Features](#key-features) · [Quick Start](#quick-start) · [CLI Usage](#option-2-command-line-cli) · [Project Structure](#project-structure) · [Design Spec](themes/GEMINI_PRISM_CATGIRL_DESIGN_SPEC.md) · [Upgrades & Disclaimer](#upgrades--disclaimer)

---

## Showcase

### Light Mode · Gemini Prism Catgirl (Sky Blue x Silk White x Sakura Rainbow)

![Prism Light Showcase](docs/showcase/prism-light.jpg)

### Dark Mode · Gemini Prism Catgirl (Starlit Indigo x Pastel Aurora)

![Prism Dark Showcase](docs/showcase/prism-dark.jpg)

### Swarm 91-Sprite Catgirl Gallery (Rainbow Queen + 12-Color Workers · 6 States)

![Swarm Catgirl Sprites Gallery](docs/showcase/swarm-sprites-gallery.jpg)

### One-Click `#66CCFF` Light Blue Accent Configuration

When applying the **Prism** theme, the script automatically configures both the CSS `--primary` layer and Antigravity's native Appearance seeds (`~/.gemini/config/config.json`) to `#66CCFF` with matching light/dark base colors — backing up your original settings for lossless restoration:

<p align="center">
  <img src="docs/showcase/accent-66ccff.jpg" alt="One-click #66CCFF Accent Configuration" width="680" />
</p>

---

## Key Features

1. **Dual Full-Window Themes with Automatic Dark/Light Sync**
   - **Gemini Prism (`prism`, recommended default)**: Sky blue, silk white, and pastel rainbow trim paired with the `#66CCFF` primary accent and iridescent bordered composer & user bubbles.
   - **Gemini Aurora (`aurora`)**: Deep cosmic blue-pink-violet nebula dark mode and soft sakura-sky light mode.
   - Three intensity presets (`subtle`, `standard`, `vivid`) that automatically track Antigravity's Light/Dark switch.
2. **Zero-Jank 120 FPS Architecture (Verified up to Antigravity `2.43.0`)**
   - Isolated fixed GPU backdrop layer with **zero `:has()` selectors, zero `backdrop-filter: blur`, and zero universal `[class*=]` DOM scans**.
   - True-alpha `mask-image` scroll fading on conversation viewports (eliminating opaque bottom/top gradient stripes).
   - 5-stop SVG rainbow inner arc on the context usage indicator + crystal model quota gauge.
   - Full coverage for `2.43.0` split-send capsule (`.agy-split-send`), CUA live window pane, inline audio/video players, automation cards, and transparent Browser-Hole pass-through.
3. **91-Sprite Catgirl Swarm Board & `/swarm` Skill Icon**
   - Rainbow Catgirl Queen coordinator + 12-color Catgirl workers across all 6 animation states (`working`, `waiting`, `resting`, `needs_you`, `stuck`, `done`) delivered as a pre-optimized 10.5 MiB 144px WebP/PNG pack.
   - Live in-panel toggles between **Gemini Catgirl / Classic Pixel Bees** and **Prism / Aurora** palettes, plus synced `/swarm` slash-command logo and standalone `gemini-swarm` plugin.
4. **100% Localization-Safe & Triple Immutable Backups**
   - Coexists cleanly with [Antigravity-Chinese-Localization](https://github.com/antigravity-cn-community/Antigravity-Chinese-Localization) — both applying and cleanly stripping the theme preserve existing localization patches.
   - Automatically locks SHA-256-verified backups of `app.asar`, builtin Swarm (16 files), `/swarm` skill assets, and `config.json` accent seeds with cross-version safety guards.
   - Never overwrites a locked `app.asar` while Antigravity is running; stages and verifies the new ASAR first and generates a one-click restart swapper script.

---

## Quick Start

### Requirements

- **OS**: Windows 10 / 11 with Google Antigravity installed (`2.38.0` – `2.43.0`).
- **Python**: Python 3.9+ (**zero third-party pip dependencies** — uses pure stdlib + built-in `tkinter` and the pre-optimized sprite pack; no `Pillow` required).
- **Node.js**: Used for post-patch JS/MJS syntax verification (`node --check`) when building Swarm sidecar files.

### Option 1: GUI Control Center (Recommended)

Clone or download this repository, then double-click [`打开皮肤控制中心.bat`](打开皮肤控制中心.bat) (or run `python skin_control_center.py`):

1. On the first tab, click **One-Click All-in-One Apply** (defaults to **Prism** + automatic **`#66CCFF` accent sync**).
2. If Antigravity is running, confirm the prompt to atomically swap `app.asar` and relaunch (~3 seconds).
3. Revert anytime with one click via **All-in-One Restore** or **Lossless Strip (Keep Localization)**.

### Option 2: Command-Line (CLI)

```bash
# 1. Inspect host, Swarm, backup, and accent status
python skin_control_center.py --status

# 2. Apply Catgirl Swarm skin + /swarm icon (default: prism)
python skin_control_center.py --apply-builtin --theme prism
python skin_control_center.py --sync-plugin --theme prism

# 3. Inject V31 full-window gradient + one-click #66CCFF accent sync
python host_theme_injector.py --apply standard --theme prism

# 4. Sync #66CCFF accent to ~/.gemini/config/config.json only (without touching app.asar)
python host_theme_injector.py --sync-accent --theme prism

# 5. Run lossless sandbox self-test (never modifies live app.asar or config.json)
python host_theme_injector.py --self-test

# 6. Verify SHA-256 integrity of all backups
python skin_control_center.py --verify-backup

# 7. Losslessly strip host gradient (preserves localization & restores original accent)
python host_theme_injector.py --remove
```

---

## Project Structure

```text
antigravity-gemini-swarm-skin/
├── 打开皮肤控制中心.bat          # Portable Windows launcher (resolves %~dp0 automatically)
├── skin_control_center.py       # Tkinter Control Center (GUI + CLI)
├── host_theme_injector.py       # Antigravity Host V31 injector & #66CCFF config sync engine
├── palette_tokens.py            # Single source of truth for Prism / Aurora palettes & seeds
├── build_skin.py                # Swarm plugin builder, immutable backups & zero-Pillow sprites
├── patch_backend.py             # Swarm backend patcher (Windows lock resilience, LRU, v2 IDs)
├── patch_frontend.py            # Swarm board frontend patcher (theme sync & smooth scroll)
├── patch_hive.py                # Swarm hive canvas patcher (catgirl state machine & palettes)
├── assets/
│   ├── logo.png                 # High-res Catgirl avatar (plugin & /swarm icon)
│   └── sprites_ready/           # Pre-optimized 91 WebP + PNG runtime sprites (~10.5 MiB)
├── themes/                      # Custom CSS templates & visual design spec
├── docs/showcase/               # Real-world Light/Dark & accent screenshots
├── README.md                    # Chinese README
├── README.en.md                 # English README
└── LICENSE                      # MIT License
```

---

## Upgrades & Disclaimer

- **After Antigravity Updates**: Upstream upgrades reset `app.asar` and builtin Swarm. Re-run the Control Center's apply action to archive old backups, lock fresh clean backups for the new version, and re-inject cleanly. If you also use a localization patch, apply localization first and then apply the skin.
- **Copyright Notice**: This repository does **not** bundle any proprietary Google Antigravity binaries, original `app.asar`, or upstream Swarm source files. All patches are generated locally on top of the user's own installed copy of Antigravity strictly for personal UI customization and study.
- **License**: Released under the [MIT License](LICENSE).
