import argparse
import copy
import ctypes
import hashlib
import json
import os
import re
import shutil
import struct
import subprocess
import sys
import tempfile
from datetime import datetime
from pathlib import Path

from palette_tokens import AGY_APPEARANCE_SEEDS, THEME_NAMES, THEME_PALETTES

ROOT = Path(__file__).resolve().parent
ANTIGRAVITY_DIR = Path(os.environ.get("LOCALAPPDATA") or (Path.home() / "AppData" / "Local")) / "Programs" / "antigravity"
ANTIGRAVITY_EXE = ANTIGRAVITY_DIR / "Antigravity.exe"
ASAR_PATH = ANTIGRAVITY_DIR / "resources" / "app.asar"
BACKUP_ASAR = ROOT / "backup" / "app.asar.pre_gemini_theme.bak"
BACKUP_ASAR_META = ROOT / "backup" / "host_asar_backup_meta.json"
AGY_CONFIG_JSON = Path.home() / ".gemini" / "config" / "config.json"
BACKUP_ACCENT_JSON = ROOT / "backup" / "agy_accent_backup.json"
STAGING_DIR = ROOT / "staging"
STAGED_ASAR = STAGING_DIR / "app.asar.staged"
RESTART_BAT = STAGING_DIR / "apply_host_theme_and_restart.bat"
THEMES_DIR = ROOT / "themes"
HOST_GRADIENT_CSS = THEMES_DIR / "antigravity-host-gradient.css"
HOST_PRISM_CSS = THEMES_DIR / "antigravity-host-prism.css"

START_MARKER = "/* === GEMINI_HOST_GRADIENT_THEME_START === */"
END_MARKER = "/* === GEMINI_HOST_GRADIENT_THEME_END === */"
VERSION_TAG = "GEMINI_HOST_GRADIENT_V31"
BLOCK_SIZE = 4 * 1024 * 1024  # 4 MiB standard Electron ASAR integrity block size
HOST_ARCHIVE_RETENTION_CAP = 5


def _configure_stdio_utf8() -> None:
    for stream in (sys.stdout, sys.stderr):
        if stream is not None and hasattr(stream, "reconfigure"):
            try:
                stream.reconfigure(encoding="utf-8", errors="replace")
            except Exception:
                pass


def atomic_write_text(path: Path, content: str, encoding: str = "utf-8", newline: str | None = None) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(dir=str(path.parent), prefix=f".{path.name}.", suffix=".tmp")
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "w", encoding=encoding, newline=newline) as f:
            f.write(content)
            f.flush()
        os.replace(tmp_path, path)
    except BaseException:
        try:
            tmp_path.unlink(missing_ok=True)
        except OSError:
            pass
        raise


def atomic_copy(src: Path, dst: Path) -> None:
    dst.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(dir=str(dst.parent), prefix=f".{dst.name}.", suffix=".tmp")
    os.close(fd)
    tmp_path = Path(tmp_name)
    try:
        shutil.copy2(src, tmp_path)
        os.replace(tmp_path, dst)
    except BaseException:
        try:
            tmp_path.unlink(missing_ok=True)
        except OSError:
            pass
        raise


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def compute_asar_integrity(data: bytes, block_size: int = BLOCK_SIZE) -> dict:
    blocks = []
    if len(data) == 0:
        blocks.append(sha256_bytes(b""))
    else:
        for i in range(0, len(data), block_size):
            blocks.append(sha256_bytes(data[i : i + block_size]))
    return {
        "algorithm": "SHA256",
        "hash": sha256_bytes(data),
        "blockSize": block_size,
        "blocks": blocks,
    }


def read_asar(path: Path) -> tuple[dict, bytes, int]:
    with open(path, "rb") as f:
        pre = f.read(16)
        if len(pre) < 16:
            raise ValueError("Invalid ASAR: too short")
        payload_size, header_size, aligned_size, json_len = struct.unpack("<IIII", pre)
        if payload_size != 4:
            raise ValueError(f"Unexpected ASAR pickle payload size: {payload_size}")
        header_bytes = f.read(json_len)
        header = json.loads(header_bytes.decode("utf-8"))
        data_offset = 8 + header_size
        f.seek(data_offset)
        blob = f.read()
    return header, blob, data_offset


def write_asar_with_replacement(src_asar: Path, dst_asar: Path, target_rel: str, new_bytes: bytes) -> dict:
    header, blob, _ = read_asar(src_asar)
    new_header = copy.deepcopy(header)

    packed_entries = []

    def collect(node: dict, prefix: str = ""):
        for name, meta in node.get("files", {}).items():
            rel = f"{prefix}/{name}" if prefix else name
            if "files" in meta:
                collect(meta, rel)
            elif not meta.get("unpacked") and "link" not in meta and "offset" in meta and "size" in meta:
                packed_entries.append((int(meta["offset"]), rel, meta))

    collect(new_header)
    packed_entries.sort(key=lambda x: x[0])

    found = False
    chunks = []
    cur_off = 0
    for old_off, rel, meta in packed_entries:
        if rel == target_rel:
            found = True
            file_bytes = new_bytes
            meta["size"] = len(file_bytes)
            meta["offset"] = str(cur_off)
            if "integrity" in meta:
                bs = int(meta["integrity"].get("blockSize", BLOCK_SIZE))
                meta["integrity"] = compute_asar_integrity(file_bytes, bs)
        else:
            sz = int(meta["size"])
            file_bytes = blob[old_off : old_off + sz]
            meta["offset"] = str(cur_off)
        chunks.append(file_bytes)
        cur_off += len(file_bytes)

    if not found:
        raise KeyError(f"Target file not found in ASAR: {target_rel}")

    header_json = json.dumps(new_header, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    json_len = len(header_json)
    pad = (4 - (json_len % 4)) % 4
    aligned_size = json_len + pad
    header_size = aligned_size + 8
    inner_pickle_size = aligned_size + 4

    dst_asar.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(dir=str(dst_asar.parent), prefix=f".{dst_asar.name}.", suffix=".tmp")
    tmp_asar = Path(tmp_name)
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(struct.pack("<IIII", 4, header_size, inner_pickle_size, json_len))
            f.write(header_json)
            if pad:
                f.write(b"\x00" * pad)
            for c in chunks:
                f.write(c)
            f.flush()

        v_hdr, v_blob, _ = read_asar(tmp_asar)
        cur = v_hdr
        for part in target_rel.split("/"):
            cur = cur["files"][part]
        v_off, v_sz = int(cur["offset"]), int(cur["size"])
        v_bytes = v_blob[v_off : v_off + v_sz]
        if v_bytes != new_bytes:
            raise RuntimeError("ASAR round-trip verification failed: replaced bytes mismatch!")
        if "integrity" in cur and cur["integrity"]["hash"] != sha256_bytes(new_bytes):
            raise RuntimeError("ASAR integrity hash verification failed!")

        os.replace(tmp_asar, dst_asar)
    except BaseException:
        try:
            tmp_asar.unlink(missing_ok=True)
        except OSError:
            pass
        raise

    return {
        "packed_files": len(packed_entries),
        "target": target_rel,
        "target_size": len(new_bytes),
        "asar_size": dst_asar.stat().st_size,
    }


def extract_entry(asar_path: Path, target_rel: str) -> bytes:
    header, blob, _ = read_asar(asar_path)
    cur = header
    for part in target_rel.split("/"):
        cur = cur["files"][part]
    off, sz = int(cur["offset"]), int(cur["size"])
    return blob[off : off + sz]


def build_host_gradient_css(intensity: str = "standard", theme: str = "aurora") -> str:
    """
    V31 TRUE FULL-WINDOW GPU-ISOLATED THEME BUILDER (Antigravity 2.43.0 Full Polish + #66CCFF Accent Sync + Zero-Seam Mask).
    Supports both 'aurora' (Nebula Blue-Pink-Violet) and 'prism' (Gemini Prism Catgirl Sky Blue x White Silk x Pastel Rainbow).
    Full 2.43.0 coverage: built-in --primary/#66CCFF & --primary-foreground tokens + one-click config.json accent sync,
    seamless .agy-split-send capsule, satin holiday-hat-card, crystal auto-locale-butter-bar, inline-audio-player,
    inline-video-player, running-action-bar & running-subagent-group, suppresses .agy-user-bubble-tinted::before double ring,
    neutralizes autoscroll-top-fade, zero-seam autoscroll-viewport mask-image, iridescent context-usage-panel & rainbow arc.
    """
    tkey = theme if theme in THEME_PALETTES else "aurora"
    pal = THEME_PALETTES[tkey]
    c = pal["common"]
    p = pal["presets"].get(intensity, pal["presets"]["standard"])

    return f"""/* ==========================================================================
 * {pal["title"]} — V31 (AGY 2.43.0 Full Polish + #66CCFF Accent + Zero-Seam Mask + Zero-Jank)
 * Theme: {tkey} | Mode: {intensity} | Isolated fixed GPU backdrop · 0 :has() · 0 blur · 0 [class*=] · 120 FPS
 * ========================================================================== */

:root[data-gm-host-theme="dark"] {{
  --gm-base-bg: {c["d_base_bg"]};
  --gm-canvas: {p["d_canvas"]};
  --gm-pane: {p["d_pane"]};
  --gm-popover: {c["d_popover"]};
  --gm-pop-shadow: 0 12px 38px rgba(8, 10, 32, 0.52);
  --gm-dlg-side: {c["d_dlg_side"]};
  --gm-grp-hdr: {c["d_grp_hdr"]};
  --gm-card-soft: {c["d_card_soft"]};
  --gm-bubble-satin: {c["d_bubble_satin"]};
  --gm-comp-satin: {c["d_comp_satin"]};
  --gm-seg-track: {c["d_seg_track"]};
  --gm-row-act: {c["d_row_act"]};
  --gm-row-act-fg: {c["d_row_act_fg"]};
  --gm-row-act-hv: {c["d_row_act_hv"]};
  --gm-pill: {p["d_pill"]};
  --gm-pill-hv: {p["d_pill_hv"]};
  --gm-nav-on: {p["d_nav_on"]};
  --gm-bubble: {p["d_bubble"]};
  --gm-comp: {p["d_comp"]};
  --gm-code: {p["d_code"]};
  --gm-halo: {p["d_halo"]};
  --gm-hair: {p["d_hair"]};
  --gm-soft-hv: {c["d_soft_hv"]};
  --gm-bar: {c["d_bar"]};
  --gm-bar-v: {c["d_bar_v"]};
  --gm-ring: {c["d_ring"]};
  --gm-pill-fg: {c["d_pill_fg"]};
  --gm-sel-bg: {c["d_sel_bg"]};
  --gm-scroll: {c["d_scroll"]};
  --gm-ctx-head-bg: {c["d_ctx_head_bg"]};
  --gm-ctx-track: {c["d_ctx_track"]};
  --gm-ctx-sys: {c["d_ctx_sys"]};
  --gm-ctx-conv: {c["d_ctx_conv"]};
  --gm-ctx-sys-dot: {c["d_ctx_sys_dot"]};
  --gm-ctx-sys-glow: {c["d_ctx_sys_glow"]};
  --gm-ctx-conv-dot: {c["d_ctx_conv_dot"]};
  --gm-ctx-conv-glow: {c["d_ctx_conv_glow"]};
  --gm-ctx-free-bg: {c["d_ctx_free_bg"]};
  --gm-ctx-free-bd: {c["d_ctx_free_bd"]};
  --gm-ctx-ring: {c["d_ctx_ring"]};
  --gm-ctx-warn: {c["d_ctx_warn"]};
  --gm-quota-ok: {c["d_quota_ok"]};
  --gm-quota-warn: {c["d_quota_warn"]};
  --gm-quota-crit: {c["d_quota_crit"]};
  --gm-ctx-g1: {c["d_ctx_g1"]};
  --gm-ctx-g2: {c["d_ctx_g2"]};
  --gm-ctx-g3: {c["d_ctx_g3"]};
  --gm-ctx-g4: {c["d_ctx_g4"]};
  --gm-ctx-g5: {c["d_ctx_g5"]};

  /* Keep --background opaque so text-background icons (voice/send) stay 100% crisp! */
  --background: {c["d_bg"]} !important;
  --card: {c["d_card"]} !important;
  --popover: {c["d_pop_hex"]} !important;
  --secondary: {c["d_sec"]} !important;
  --muted: {c["d_muted"]} !important;
  --border: {p["d_hair"]} !important;
  --card-border: {p["d_hair"]} !important;
  --card-edge: {p["d_hair"]} !important;
  --foreground: {c["d_fg"]} !important;
  --primary: {c["d_primary"]} !important;
  --primary-foreground: {c["d_primary_fg"]} !important;

  /* Antigravity 2.35.0 Onyx / Inset-Sheet theme tokens */
  --shell: transparent !important;
  --shell-canvas: transparent !important;
  --sidebar: transparent !important;
  --sidebar-muted: {c["d_muted"]} !important;
  --sidebar-secondary: {c["d_sec"]} !important;
  --glass: {c["d_pop_hex"]} !important;
  --glass-border: {p["d_halo"]} !important;
  --glass-highlight: rgba(255, 255, 255, 0.16) !important;
  --onyx-frame: transparent !important;
  --onyx-well: {c["d_muted"]} !important;
  --onyx-raised: {c["d_pop_hex"]} !important;
  --onyx-selected: {c["d_sec"]} !important;
  --onyx-key: {c["d_sec"]} !important;
  --sash-line: {p["d_halo"]} !important;
  --sash-glow: {p["d_hair"]} !important;
  --home-glow: {c["d_home_glow"]} !important;
  --focus-ring-color: {p["d_halo"]} !important;
  --nux-focus-ring: {p["d_halo"]} !important;
}}

:root[data-gm-host-theme="light"] {{
  --gm-base-bg: {c["l_base_bg"]};
  --gm-canvas: {p["l_canvas"]};
  --gm-pane: {p["l_pane"]};
  --gm-popover: {c["l_popover"]};
  --gm-pop-shadow: 0 12px 32px rgba(48, 72, 136, 0.16), 0 2px 8px rgba(48, 72, 136, 0.08);
  --gm-dlg-side: {c["l_dlg_side"]};
  --gm-grp-hdr: {c["l_grp_hdr"]};
  --gm-card-soft: {c["l_card_soft"]};
  --gm-bubble-satin: {c["l_bubble_satin"]};
  --gm-comp-satin: {c["l_comp_satin"]};
  --gm-seg-track: {c["l_seg_track"]};
  --gm-row-act: {c["l_row_act"]};
  --gm-row-act-fg: {c["l_row_act_fg"]};
  --gm-row-act-hv: {c["l_row_act_hv"]};
  --gm-pill: {p["l_pill"]};
  --gm-pill-hv: {p["l_pill_hv"]};
  --gm-nav-on: {p["l_nav_on"]};
  --gm-bubble: {p["l_bubble"]};
  --gm-comp: {p["l_comp"]};
  --gm-code: {p["l_code"]};
  --gm-halo: {p["l_halo"]};
  --gm-hair: {p["l_hair"]};
  --gm-soft-hv: {c["l_soft_hv"]};
  --gm-bar: {c["l_bar"]};
  --gm-bar-v: {c["l_bar_v"]};
  --gm-ring: {c["l_ring"]};
  --gm-pill-fg: {c["l_pill_fg"]};
  --gm-sel-bg: {c["l_sel_bg"]};
  --gm-scroll: {c["l_scroll"]};
  --gm-ctx-head-bg: {c["l_ctx_head_bg"]};
  --gm-ctx-track: {c["l_ctx_track"]};
  --gm-ctx-sys: {c["l_ctx_sys"]};
  --gm-ctx-conv: {c["l_ctx_conv"]};
  --gm-ctx-sys-dot: {c["l_ctx_sys_dot"]};
  --gm-ctx-sys-glow: {c["l_ctx_sys_glow"]};
  --gm-ctx-conv-dot: {c["l_ctx_conv_dot"]};
  --gm-ctx-conv-glow: {c["l_ctx_conv_glow"]};
  --gm-ctx-free-bg: {c["l_ctx_free_bg"]};
  --gm-ctx-free-bd: {c["l_ctx_free_bd"]};
  --gm-ctx-ring: {c["l_ctx_ring"]};
  --gm-ctx-warn: {c["l_ctx_warn"]};
  --gm-quota-ok: {c["l_quota_ok"]};
  --gm-quota-warn: {c["l_quota_warn"]};
  --gm-quota-crit: {c["l_quota_crit"]};
  --gm-ctx-g1: {c["l_ctx_g1"]};
  --gm-ctx-g2: {c["l_ctx_g2"]};
  --gm-ctx-g3: {c["l_ctx_g3"]};
  --gm-ctx-g4: {c["l_ctx_g4"]};
  --gm-ctx-g5: {c["l_ctx_g5"]};

  --background: {c["l_bg"]} !important;
  --card: {c["l_card"]} !important;
  --popover: {c["l_pop_hex"]} !important;
  --secondary: {c["l_sec"]} !important;
  --muted: {c["l_muted"]} !important;
  --border: {p["l_hair"]} !important;
  --card-border: {p["l_hair"]} !important;
  --card-edge: {p["l_hair"]} !important;
  --foreground: {c["l_fg"]} !important;
  --primary: {c["l_primary"]} !important;
  --primary-foreground: {c["l_primary_fg"]} !important;

  /* Antigravity 2.35.0 Onyx / Inset-Sheet theme tokens */
  --shell: transparent !important;
  --shell-canvas: transparent !important;
  --sidebar: transparent !important;
  --sidebar-muted: {c["l_muted"]} !important;
  --sidebar-secondary: {c["l_sec"]} !important;
  --glass: {c["l_pop_hex"]} !important;
  --glass-border: {p["l_halo"]} !important;
  --glass-highlight: rgba(255, 255, 255, 0.55) !important;
  --onyx-frame: transparent !important;
  --onyx-well: {c["l_muted"]} !important;
  --onyx-raised: {c["l_pop_hex"]} !important;
  --onyx-selected: {c["l_sec"]} !important;
  --onyx-key: {c["l_sec"]} !important;
  --sash-line: {p["l_halo"]} !important;
  --sash-glow: {p["l_hair"]} !important;
  --home-glow: {c["l_home_glow"]} !important;
  --focus-ring-color: {p["l_halo"]} !important;
  --nux-focus-ring: {p["l_halo"]} !important;
}}

/* Sync native 2.35.1 body[data-agy-theme] focus ring with Gemini halo */
:root[data-gm-host-theme] body[data-agy-theme] {{
  --focus-ring-color: var(--gm-halo) !important;
  --nux-focus-ring: var(--gm-halo) !important;
}}

/* 1. Isolated static GPU compositor backdrop layer (NO gradient shaders re-evaluated on scroll/typing/spinners!) */
:root[data-gm-host-theme] {{
  background: var(--gm-base-bg) !important;
}}
:root[data-gm-host-theme]::before {{
  content: "" !important;
  position: fixed !important;
  inset: 0 !important;
  z-index: -1 !important;
  pointer-events: none !important;
  background-color: var(--gm-base-bg) !important;
  background-image: var(--gm-canvas) !important;
  background-size: 100% 100% !important;
  background-repeat: no-repeat !important;
  transform: translateZ(0) !important;
  will-change: transform !important;
  contain: strict !important;
}}
:root[data-gm-host-theme] body {{
  background: transparent !important;
  background-image: none !important;
}}

/* 2. Pure-CSS O(1) neutralization of Tailwind bg-background shells & fade masks (ZERO [class*=] universal scans!) */
:root[data-gm-host-theme] .bg-background:not(button):not([role="tab"]):not([role="dialog"]):not([role="menu"]):not([role="listbox"]):not([role="tooltip"]) {{
  background-color: transparent !important;
}}
:root[data-gm-host-theme] [data-testid="conversation-list-sidebar"] {{
  background-color: transparent !important;
}}
:root[data-gm-host-theme] .from-card,
:root[data-gm-host-theme] [data-main-content-body] .bg-gradient-to-t,
:root[data-gm-host-theme] [data-main-content-body] .bg-linear-to-t,
:root[data-gm-host-theme] [data-gm-role="chat-pane"] .bg-gradient-to-t,
:root[data-gm-host-theme] [data-gm-role="chat-pane"] .bg-linear-to-t,
:root[data-gm-host-theme] [data-gm-role="chat-pane"] .pointer-events-none.bottom-0,
:root[data-gm-host-theme] [data-gm-role="topbar"] .bg-gradient-to-l,
:root[data-gm-host-theme] [data-gm-role="topbar"] .bg-gradient-to-r,
:root[data-gm-host-theme] [data-gm-role="topbar"] .bg-gradient-to-t,
:root[data-gm-host-theme] [data-gm-role="topbar"] .bg-gradient-to-b,
:root[data-gm-host-theme] [data-gm-role="topbar"] .bg-linear-to-l,
:root[data-gm-host-theme] [data-gm-role="topbar"] .bg-linear-to-r,
:root[data-gm-host-theme] [data-gm-role="topbar"] .bg-linear-to-t,
:root[data-gm-host-theme] [data-gm-role="topbar"] .bg-linear-to-b {{
  --tw-gradient-from: transparent !important;
  --tw-gradient-via: transparent !important;
  --tw-gradient-to: transparent !important;
  background: transparent !important;
  background-image: none !important;
}}

/* 3. Seamless 3-column + double-topbar architecture — ZERO opaque walls, ZERO black strips, ZERO double borders! */
html:root[data-gm-host-theme][data-gm-host-theme] #root,
html:root[data-gm-host-theme][data-gm-host-theme] [data-gm-role="clear-bg"],
html:root[data-gm-host-theme][data-gm-host-theme] [data-gm-role="topbar"],
html:root[data-gm-host-theme][data-gm-host-theme] [data-gm-role="sidebar"],
html:root[data-gm-host-theme][data-gm-host-theme] [data-gm-role="right-pane"] {{
  background: transparent !important;
  background-color: transparent !important;
  background-image: none !important;
  border-color: transparent !important;
  box-shadow: none !important;
}}
html:root[data-gm-host-theme][data-gm-host-theme] [data-gm-role="clear-bg"]::before,
html:root[data-gm-host-theme][data-gm-host-theme] [data-gm-role="clear-bg"]::after,
html:root[data-gm-host-theme][data-gm-host-theme] [data-gm-role="sidebar"]::before,
html:root[data-gm-host-theme][data-gm-host-theme] [data-gm-role="sidebar"]::after {{
  background: transparent !important;
  background-color: transparent !important;
  background-image: none !important;
  box-shadow: none !important;
}}
/* Clear structural sidebar shells without erasing conversation row active backgrounds before detection */
html:root[data-gm-host-theme][data-gm-host-theme] [data-gm-role="sidebar"] > div:not([data-gm-role="new-chat-btn"]):not([data-gm-role="active-nav"]):not([data-gm-role="group-hdr"]),
html:root[data-gm-host-theme][data-gm-host-theme] [data-gm-role="sidebar"] aside,
html:root[data-gm-host-theme][data-gm-host-theme] [data-gm-role="sidebar"] nav,
html:root[data-gm-host-theme][data-gm-host-theme] [data-gm-role="sidebar"] header,
html:root[data-gm-host-theme][data-gm-host-theme] [data-gm-role="sidebar"] footer,
html:root[data-gm-host-theme][data-gm-host-theme] [data-gm-role="sidebar"] section,
html:root[data-gm-host-theme][data-gm-host-theme] [data-gm-role="sidebar"] ul {{
  background-color: transparent !important;
  background-image: none !important;
}}
:root[data-gm-host-theme] [data-panel-resize-handle-id],
:root[data-gm-host-theme] [data-resize-handle] {{
  background: transparent !important;
  border-color: transparent !important;
}}
:root[data-gm-host-theme] [data-panel-resize-handle-id]:hover,
:root[data-gm-host-theme] [data-resize-handle]:hover {{
  background: var(--gm-halo) !important;
}}

/* Ultra-sheer crystal sheet ONLY for the center chat pane & 2.35.1 inset-sheet bodies (ZERO double-border, browser-hole safe!) */
html:root[data-gm-host-theme][data-gm-host-theme] body .agy-shell,
html:root[data-gm-host-theme][data-gm-host-theme] body .agy-inset-shell,
html:root[data-gm-host-theme][data-gm-host-theme] body .agy-sheet,
html:root[data-gm-host-theme][data-gm-host-theme] body .agy-sheet[data-sheet-inset],
html:root[data-gm-host-theme][data-gm-host-theme] body .agy-sheet[data-sheet-inset] [data-main-content-header],
html:root[data-gm-host-theme][data-gm-host-theme] body .agy-inset-shell [data-side-panel-strip],
html:root[data-gm-host-theme][data-gm-host-theme] body [data-testid="computer-live-pane"],
html:root[data-gm-host-theme][data-gm-host-theme] body [data-testid="computer-live-window-strip"],
html:root[data-gm-host-theme][data-gm-host-theme] body [data-autoscroll-overlay-host] ~ div.absolute.bottom-0.z-10.pointer-events-none,
html:root[data-gm-host-theme][data-gm-host-theme] body [data-testid="autoscroll-top-fade"],
html:root[data-gm-host-theme][data-gm-host-theme] body [data-testid="right-cluster-fade"],
html:root[data-gm-host-theme][data-gm-host-theme] body [data-main-content-header] div.absolute.inset-y-0.right-full.pointer-events-none {{
  background: transparent !important;
  background-color: transparent !important;
  background-image: none !important;
}}
/* Zero-seam true-alpha mask-image bottom fade (mirrors official hasChatWallpaper 48px bottom + dynamic 28px top fade!) */
html:root[data-gm-host-theme][data-gm-host-theme] body [data-testid="autoscroll-viewport"] {{
  -webkit-mask-image: linear-gradient(to bottom, #000 0px, #000 calc(100% - 48px), transparent 100%) !important;
  mask-image: linear-gradient(to bottom, #000 0px, #000 calc(100% - 48px), transparent 100%) !important;
}}
html:root[data-gm-host-theme][data-gm-host-theme] body [data-testid="autoscroll-viewport"][style*="mask-image"] {{
  -webkit-mask-image: linear-gradient(to bottom, transparent 0px, #000 28px, #000 calc(100% - 48px), transparent 100%) !important;
  mask-image: linear-gradient(to bottom, transparent 0px, #000 28px, #000 calc(100% - 48px), transparent 100%) !important;
}}
html:root[data-gm-host-theme][data-gm-host-theme] [data-gm-role="chat-pane"]:not([data-main-content-body]):not([data-has-browser-hole="true"]) {{
  background: var(--gm-pane) !important;
  background-image: none !important;
  border: 1px solid var(--gm-hair) !important;
  box-shadow: none !important;
  contain: style !important;
}}
/* Native 2.35.1 inset-sheet panes: let native ::after draw the single crisp hairline so docked & split seams stay pixel-perfect! */
html:root[data-gm-host-theme][data-gm-host-theme] body .agy-sheet[data-sheet-inset] [data-main-content-body]:not([data-has-browser-hole="true"]),
html:root[data-gm-host-theme][data-gm-host-theme] body .agy-inset-shell [data-side-panel-body]:not([data-has-browser-hole="true"]) {{
  background: var(--gm-pane) !important;
  background-image: none !important;
  border: none !important;
  box-shadow: none !important;
  contain: style !important;
}}
html:root[data-gm-host-theme][data-gm-host-theme] body .agy-sheet[data-sheet-inset] [data-main-content-body]::after,
html:root[data-gm-host-theme][data-gm-host-theme] body .agy-inset-shell [data-side-panel-body]::after {{
  box-shadow: inset 0 0 0 1px var(--gm-hair) !important;
}}
html:root[data-gm-host-theme][data-gm-host-theme] body [data-split-panes] .agy-sheet[data-sheet-inset] [data-main-content-body] {{
  background: transparent !important;
  border: none !important;
}}
html:root[data-gm-host-theme][data-gm-host-theme] body [data-split-panes] .agy-sheet[data-sheet-inset] [data-tiling-pane]:not([data-has-browser-hole="true"]) {{
  background-color: transparent !important;
  background-image: linear-gradient(transparent var(--split-card-top, 40px), var(--gm-pane) var(--split-card-top, 40px)) !important;
}}
html:root[data-gm-host-theme][data-gm-host-theme] body [data-split-panes] .agy-sheet[data-sheet-inset] [data-tiling-pane]::after {{
  box-shadow: inset 0 0 0 1px var(--gm-hair) !important;
}}
/* Browser-hole mode: keep non-hole sibling panes translucent while keeping true browser holes 100% transparent! */
html:root[data-gm-host-theme][data-gm-host-theme] body[data-has-browser-hole="true"] [data-pane-id]:not([data-has-browser-hole="true"]) {{
  background-color: var(--gm-pane) !important;
}}
html:root[data-gm-host-theme][data-gm-host-theme] body[data-has-browser-hole="true"] .browser-hole-opaque:not([data-has-browser-hole="true"]):not([data-main-content-body]):not([data-side-panel-body]) {{
  background-color: transparent !important;
}}
html:root[data-gm-host-theme][data-gm-host-theme] body [data-has-browser-hole="true"],
html:root[data-gm-host-theme][data-gm-host-theme] body .browser-hole-ancestor[data-has-browser-hole="true"] {{
  background: transparent !important;
  background-color: transparent !important;
  background-image: none !important;
}}
/* 2.35.1 Collapsed Sidebar Peek Drawer -> crisp 98% opaque satin panel so hovered sidebar NEVER bleeds over chat text! */
html:root[data-gm-host-theme][data-gm-host-theme] body .agy-inset-shell [data-peek-surface="open"] > * {{
  background: var(--gm-popover) !important;
  border-right: 1px solid var(--gm-halo) !important;
  box-shadow: var(--gm-pop-shadow) !important;
}}
html:root[data-gm-host-theme][data-gm-host-theme] body [data-testid="bottom-terminal-panel"] {{
  background: var(--gm-pane) !important;
  border-top: 1px solid var(--gm-hair) !important;
}}
html:root[data-gm-host-theme][data-gm-host-theme] body [data-testid="tiling-splitter"]:hover::after,
html:root[data-gm-host-theme][data-gm-host-theme] body [data-testid="tiling-splitter"][data-dragging]::after,
html:root[data-gm-host-theme][data-gm-host-theme] body .agy-sheet[data-sheet-inset] > [data-split-root] > [data-split-sash] [data-sash-handle]:hover::before,
html:root[data-gm-host-theme][data-gm-host-theme] body .agy-sheet[data-sheet-inset] > [data-split-root] > [data-split-sash] [data-sash-handle][data-dragging]::before {{
  background: var(--gm-bar-v) !important;
  box-shadow: 0 0 8px var(--gm-halo) !important;
}}

/* 4. Floating popovers, FastPick, Toasts, Selection Pill, Voice Dock, Side Question, Hover Cards & Settings modal — 98% crisp opaque satin, ZERO blur! */
html:root[data-gm-host-theme][data-gm-host-theme] [data-radix-popper-content-wrapper],
html:root[data-gm-host-theme][data-gm-host-theme] [data-floating-ui-portal] {{
  background: transparent !important;
  border: none !important;
  box-shadow: none !important;
}}
html:root[data-gm-host-theme][data-gm-host-theme] [role="dialog"],
html:root[data-gm-host-theme][data-gm-host-theme] [data-mention-menu],
html:root[data-gm-host-theme][data-gm-host-theme] [data-chat-mention-menu],
html:root[data-gm-host-theme][data-gm-host-theme] [data-popover-popup],
html:root[data-gm-host-theme][data-gm-host-theme] [data-select-popup],
html:root[data-gm-host-theme][data-gm-host-theme] body .agy-overlay,
html:root[data-gm-host-theme][data-gm-host-theme] body .agy-dialog,
html:root[data-gm-host-theme][data-gm-host-theme] body .agy-fastpick,
html:root[data-gm-host-theme][data-gm-host-theme] body .agy-fastpick.surface-glass,
html:root[data-gm-host-theme][data-gm-host-theme] body .quick-input-widget.surface-glass,
html:root[data-gm-host-theme][data-gm-host-theme] body .agy-toast,
html:root[data-gm-host-theme][data-gm-host-theme] body .agy-selection-pill,
html:root[data-gm-host-theme][data-gm-host-theme] body .compact-tooltip,
html:root[data-gm-host-theme][data-gm-host-theme] body .surface-glass,
html:root[data-gm-host-theme][data-gm-host-theme] body .surface-opaque:not(button),
html:root[data-gm-host-theme][data-gm-host-theme] body .animate-overview-panel:not(.bg-transparent):not([data-cards-overlay="true"]),
html:root[data-gm-host-theme][data-gm-host-theme] body [data-testid="overview-panel-overview-card"],
html:root[data-gm-host-theme][data-gm-host-theme] body .animate-overview-panel.bg-transparent section.bg-card,
html:root[data-gm-host-theme][data-gm-host-theme] body .animate-overview-panel[data-cards-overlay="true"] section.bg-card,
html:root[data-gm-host-theme][data-gm-host-theme] body .aux-drawer-popup:not([data-has-browser-hole="true"]),
html:root[data-gm-host-theme][data-gm-host-theme] body [data-testid="bottom-sheet"]:not([data-has-browser-hole="true"]),
html:root[data-gm-host-theme][data-gm-host-theme] body [data-testid="browser-autocomplete-dropdown"],
html:root[data-gm-host-theme][data-gm-host-theme] body [data-testid="lsp-peek-references-panel"],
html:root[data-gm-host-theme][data-gm-host-theme] body [data-testid="context-menu-popup"],
html:root[data-gm-host-theme][data-gm-host-theme] body [data-testid="context-menu-submenu-popup"],
html:root[data-gm-host-theme][data-gm-host-theme] body [data-testid="side-question-panel"],
html:root[data-gm-host-theme][data-gm-host-theme] body [data-testid="voice-dock"],
html:root[data-gm-host-theme][data-gm-host-theme] body [data-testid="voice-dock-composer"],
html:root[data-gm-host-theme][data-gm-host-theme] body [data-testid="voice-speed-panel"],
html:root[data-gm-host-theme][data-gm-host-theme] body [data-testid="voice-picker"],
html:root[data-gm-host-theme][data-gm-host-theme] body [data-testid="live-docked"],
html:root[data-gm-host-theme][data-gm-host-theme] body [data-testid="webview-download-drawer"],
html:root[data-gm-host-theme][data-gm-host-theme] body [data-testid="webview-prompt-card"],
html:root[data-gm-host-theme][data-gm-host-theme] body [data-testid="url-security-popover"],
html:root[data-gm-host-theme][data-gm-host-theme] body [data-testid="dictation-languages-popover"],
html:root[data-gm-host-theme][data-gm-host-theme] body [data-testid="scrollbar-markers-popover"],
html:root[data-gm-host-theme][data-gm-host-theme] body [data-testid="lsp-symbol-hover-card"],
html:root[data-gm-host-theme][data-gm-host-theme] body [data-testid="sidebar-agent-hover-card"],
html:root[data-gm-host-theme][data-gm-host-theme] body [data-testid="coordinator-hover-card"],
html:root[data-gm-host-theme][data-gm-host-theme] body [data-testid="ask-question-option-hover-card"],
html:root[data-gm-host-theme][data-gm-host-theme] [role="listbox"].bg-card,
html:root[data-gm-host-theme][data-gm-host-theme] [role="menu"].bg-card,
html:root[data-gm-host-theme][data-gm-host-theme] [data-gm-role="float-card"] {{
  background: var(--gm-popover) !important;
  border: 1px solid var(--gm-halo) !important;
  box-shadow: var(--gm-pop-shadow) !important;
  -webkit-backdrop-filter: none !important;
  backdrop-filter: none !important;
}}
html:root[data-gm-host-theme][data-gm-host-theme] body [data-testid="live-docked"] {{
  border-bottom: none !important;
}}
/* 2.36.0 Cards-Overlay Overview host stays transparent so individual overview cards float cleanly without an outer box! */
html:root[data-gm-host-theme][data-gm-host-theme] body .animate-overview-panel.bg-transparent,
html:root[data-gm-host-theme][data-gm-host-theme] body .animate-overview-panel[data-cards-overlay="true"] {{
  background: transparent !important;
  border: none !important;
  box-shadow: none !important;
}}
/* 2.35.1 AskQuestion & Takeover Cards -> dual-layer iridescent satin rim matching Composer & User Bubbles! */
html:root[data-gm-host-theme][data-gm-host-theme] body .agy-takeover-frame {{
  background: transparent !important;
  background-color: transparent !important;
  padding: 0 !important;
}}
html:root[data-gm-host-theme][data-gm-host-theme] body .agy-takeover-card {{
  background: var(--gm-popover) padding-box, var(--gm-bar) border-box !important;
  border: 1.5px solid transparent !important;
  box-shadow: inset 0 1px 0 rgba(255, 255, 255, 0.22), var(--gm-pop-shadow) !important;
  -webkit-backdrop-filter: none !important;
  backdrop-filter: none !important;
}}
html:root[data-gm-host-theme][data-gm-host-theme] body [data-testid="inline-permission-card"],
html:root[data-gm-host-theme][data-gm-host-theme] body [data-testid="computer-permissions-card"],
html:root[data-gm-host-theme][data-gm-host-theme] body [data-testid="computer-browser-use-prompt"],
html:root[data-gm-host-theme][data-gm-host-theme] body [data-testid="holiday-hat-card"],
html:root[data-gm-host-theme][data-gm-host-theme] body [data-testid="input-box-notification-card"],
html:root[data-gm-host-theme][data-gm-host-theme] [data-testid="comment-box"].bg-card,
html:root[data-gm-host-theme][data-gm-host-theme] [data-testid="media-modal-zoom-controls"],
html:root[data-gm-host-theme][data-gm-host-theme] [data-testid="media-zoom-controls"] {{
  background: var(--gm-popover) !important;
  border: 1px solid var(--gm-halo) !important;
  box-shadow: var(--gm-pop-shadow) !important;
  -webkit-backdrop-filter: none !important;
  backdrop-filter: none !important;
}}
html:root[data-gm-host-theme][data-gm-host-theme] body [data-testid="holiday-hat-card"] {{
  border-bottom: none !important;
}}
html:root[data-gm-host-theme][data-gm-host-theme] body [data-testid="media-modal-side-panel"] {{
  background: var(--gm-popover) !important;
  border-color: var(--gm-hair) !important;
}}
html:root[data-gm-host-theme][data-gm-host-theme] body button.surface-opaque {{
  background: var(--gm-card-soft) !important;
  border: 1px solid var(--gm-hair) !important;
}}
html:root[data-gm-host-theme][data-gm-host-theme] body button.surface-opaque:hover {{
  background: var(--gm-nav-on) !important;
  border-color: var(--gm-halo) !important;
}}
/* Crisp keyboard-active & hover row inside "/", "@" mention menus, 2.36.0 chat-mention-menu & FastPick command palette */
html:root[data-gm-host-theme][data-gm-host-theme] [data-mention-menu] [role="option"][aria-selected="true"],
html:root[data-gm-host-theme][data-gm-host-theme] [data-mention-menu] [role="option"][aria-selected="true"] > div,
html:root[data-gm-host-theme][data-gm-host-theme] [data-chat-mention-menu] [role="option"][aria-selected="true"],
html:root[data-gm-host-theme][data-gm-host-theme] [data-chat-mention-menu] [role="option"]:hover,
html:root[data-gm-host-theme][data-gm-host-theme] body .agy-fastpick [aria-selected="true"],
html:root[data-gm-host-theme][data-gm-host-theme] body .agy-fastpick [data-highlighted],
html:root[data-gm-host-theme][data-gm-host-theme] body .agy-overlay .agy-overlay-item:hover,
html:root[data-gm-host-theme][data-gm-host-theme] body .agy-overlay .agy-overlay-item[data-highlighted],
html:root[data-gm-host-theme][data-gm-host-theme] body .agy-overlay .agy-overlay-item[aria-selected="true"] {{
  background: var(--gm-nav-on) !important;
  border-radius: 10px !important;
}}
/* Floating Scroll-to-Bottom pearl button & 2.36.0 unread badge */
html:root[data-gm-host-theme][data-gm-host-theme] body .agy-scroll-bottom {{
  background: var(--gm-popover) !important;
  border: 1px solid var(--gm-halo) !important;
  box-shadow: var(--gm-pop-shadow) !important;
}}
html:root[data-gm-host-theme][data-gm-host-theme] body .agy-scroll-bottom:hover {{
  background: var(--gm-pill) !important;
  color: var(--gm-pill-fg) !important;
  box-shadow: var(--gm-ring) !important;
}}
html:root[data-gm-host-theme][data-gm-host-theme] body [data-testid="scroll-to-bottom-unread-badge"] {{
  background: var(--gm-pill) !important;
  color: var(--gm-pill-fg) !important;
  border: 1px solid var(--gm-halo) !important;
}}

/* Settings modal left sidebar -> 0ms pure-CSS silky frosted aurora glass (both native [data-testid="settings-sidebar"] & legacy role!) */
html:root[data-gm-host-theme][data-gm-host-theme] [data-gm-role="dialog-sidebar"],
html:root[data-gm-host-theme][data-gm-host-theme] body [data-testid="settings-sidebar"] {{
  background: var(--gm-dlg-side) !important;
  background-color: transparent !important;
  border-right: 1px solid var(--gm-hair) !important;
}}
html:root[data-gm-host-theme][data-gm-host-theme] [data-gm-role="dialog-sidebar"] > div,
html:root[data-gm-host-theme][data-gm-host-theme] [data-gm-role="dialog-sidebar"] aside,
html:root[data-gm-host-theme][data-gm-host-theme] [data-gm-role="dialog-sidebar"] nav,
html:root[data-gm-host-theme][data-gm-host-theme] [data-gm-role="dialog-sidebar"] footer,
html:root[data-gm-host-theme][data-gm-host-theme] [data-gm-role="dialog-sidebar"] section,
html:root[data-gm-host-theme][data-gm-host-theme] body [data-testid="settings-sidebar"] > div {{
  background: transparent !important;
  background-color: transparent !important;
  background-image: none !important;
}}
html:root[data-gm-host-theme][data-gm-host-theme] [data-gm-role="dialog-sidebar"] button:not([data-gm-role="active-nav"]):hover,
html:root[data-gm-host-theme][data-gm-host-theme] [data-gm-role="dialog-sidebar"] a:not([data-gm-role="active-nav"]):hover,
html:root[data-gm-host-theme][data-gm-host-theme] body [data-testid="settings-sidebar"] button:not(.bg-sidebar-secondary):hover {{
  background: var(--gm-soft-hv) !important;
}}

/* Settings compact segmented toggle pills ONLY ("默认/详细", "主题", "对比度", "排队消息", "发送消息") */
html:root[data-gm-host-theme][data-gm-host-theme] [data-gm-role="seg-track"] {{
  background: var(--gm-seg-track) !important;
  border: 1px solid var(--gm-hair) !important;
}}
html:root[data-gm-host-theme][data-gm-host-theme] [data-gm-role="seg-active"] {{
  background: var(--gm-pill) !important;
  color: var(--gm-pill-fg) !important;
  border: 1px solid var(--gm-halo) !important;
  box-shadow: 0 2px 10px rgba(104, 132, 248, 0.30) !important;
}}

/* Settings large multi-line selected cards ("软件工程" / "知识工作") -> refined translucent aurora glass, NOT loud solid neon! */
html:root[data-gm-host-theme][data-gm-host-theme] [data-gm-role="card-active"] {{
  background: var(--gm-nav-on) !important;
  border: 1px solid var(--gm-halo) !important;
  box-shadow: inset 0 1px 0 rgba(255, 255, 255, 0.12), 0 4px 18px rgba(104, 128, 248, 0.18) !important;
}}

/* Seamless borderless plugin iframe (Swarm panel blends right into the aurora canvas!) */
html:root[data-gm-host-theme][data-gm-host-theme] [data-gm-role="right-pane"] iframe {{
  border: none !important;
  outline: none !important;
}}

/* Sidebar sticky headers ("置顶对话", "对话") & native-seamless hover actions — ZERO boxed pill, ZERO gray ::before slab, ZERO :has()! */
html:root[data-gm-host-theme][data-gm-host-theme] [data-gm-role="sidebar"] .sticky,
html:root[data-gm-host-theme][data-gm-host-theme] [data-gm-role="active-nav"] > div,
html:root[data-gm-host-theme][data-gm-host-theme] [data-gm-role="active-nav"] > div > div,
html:root[data-gm-host-theme][data-gm-host-theme] [data-gm-row] > div:not([data-gm-role="active-nav"]):not([data-gm-role="new-chat-btn"]):not([data-gm-role="group-hdr"]),
html:root[data-gm-host-theme][data-gm-host-theme] [data-gm-row] > div > div:not([data-gm-role="active-nav"]):not([data-gm-role="new-chat-btn"]):not([data-gm-role="group-hdr"]),
html:root[data-gm-host-theme][data-gm-host-theme] [data-gm-role="sidebar"] .group > div:not([data-gm-role="active-nav"]):not([data-gm-role="new-chat-btn"]):not([data-gm-role="group-hdr"]),
html:root[data-gm-host-theme][data-gm-host-theme] [data-gm-role="sidebar"] .group > div > div:not([data-gm-role="active-nav"]):not([data-gm-role="new-chat-btn"]):not([data-gm-role="group-hdr"]),
html:root[data-gm-host-theme][data-gm-host-theme] [data-gm-role="sidebar"] .bg-gradient-to-l,
html:root[data-gm-host-theme][data-gm-host-theme] [data-gm-role="sidebar"] .bg-linear-to-l,
html:root[data-gm-host-theme][data-gm-host-theme] [data-gm-role="sidebar"] .from-muted,
html:root[data-gm-host-theme][data-gm-host-theme] [data-gm-role="sidebar"] .from-secondary,
html:root[data-gm-host-theme][data-gm-host-theme] [data-gm-role="sidebar"] .from-sidebar,
html:root[data-gm-host-theme][data-gm-host-theme] [data-gm-role="sidebar"] .from-accent {{
  background: transparent !important;
  background-color: transparent !important;
  background-image: none !important;
}}
/* Neutralize native .agy-row-actions & .agy-row-shortcut-badge opaque gray ::before mask so buttons float seamlessly on live gradient! */
html:root[data-gm-host-theme][data-gm-host-theme] body .agy-sidebar-row .agy-row-actions,
html:root[data-gm-host-theme][data-gm-host-theme] body [data-testid="conversation-row-history"] .agy-row-actions,
html:root[data-gm-host-theme][data-gm-host-theme] body .agy-sidebar-row .agy-row-shortcut-badge {{
  background: transparent !important;
  background-color: transparent !important;
  background-image: none !important;
  border: none !important;
  box-shadow: none !important;
  border-radius: 0 !important;
}}
html:root[data-gm-host-theme][data-gm-host-theme] body .agy-sidebar-row .agy-row-actions::before,
html:root[data-gm-host-theme][data-gm-host-theme] body [data-testid="conversation-row-history"] .agy-row-actions::before,
html:root[data-gm-host-theme][data-gm-host-theme] body .agy-sidebar-row .agy-row-shortcut-badge::before {{
  content: none !important;
  display: none !important;
  background: transparent !important;
  background-image: none !important;
}}
html:root[data-gm-host-theme][data-gm-host-theme] body .agy-status-overflow {{
  background: var(--gm-grp-hdr) !important;
  box-shadow: none !important;
}}
/* Original-style silky 22px right-edge gradient title dissolve right before the first action icon (skipped on 2.38.0 [data-flow-actions="true"] rows!) */
html:root[data-gm-host-theme][data-gm-host-theme] body :is(.agy-sidebar-row, [data-testid="conversation-row-history"]):not([data-gm-flow-actions="1"]):is(:hover, :focus-within, [data-gm-menu-open="1"]) > div:first-of-type > div > span.truncate {{
  -webkit-mask-image: linear-gradient(to right, #000 0px, #000 var(--gm-fade-s, calc(100% - 68px)), transparent var(--gm-fade-e, calc(100% - 46px))) !important;
  mask-image: linear-gradient(to right, #000 0px, #000 var(--gm-fade-s, calc(100% - 68px)), transparent var(--gm-fade-e, calc(100% - 46px))) !important;
}}
html:root[data-gm-host-theme][data-gm-host-theme] [data-sidebar-modifier-held="true"] .agy-sidebar-row > div:first-of-type > div > span.truncate {{
  -webkit-mask-image: linear-gradient(to right, #000 0px, #000 calc(100% - 56px), transparent calc(100% - 34px)) !important;
  mask-image: linear-gradient(to right, #000 0px, #000 calc(100% - 56px), transparent calc(100% - 34px)) !important;
}}
/* Native full-breathing 24x24px icon buttons with silky theme-gradient hover glow */
html:root[data-gm-host-theme][data-gm-host-theme] body :is(.agy-sidebar-row, [data-testid="conversation-row-history"]) .agy-row-actions button {{
  color: var(--gm-row-act-fg) !important;
  opacity: 0.82 !important;
  border-radius: 6px !important;
  background: transparent !important;
  transition: background-color 120ms ease, opacity 120ms ease !important;
}}
html:root[data-gm-host-theme][data-gm-host-theme] body :is(.agy-sidebar-row, [data-testid="conversation-row-history"]) .agy-row-actions button:hover,
html:root[data-gm-host-theme][data-gm-host-theme] body :is(.agy-sidebar-row, [data-testid="conversation-row-history"]) .agy-row-actions button[data-state="open"],
html:root[data-gm-host-theme][data-gm-host-theme] body :is(.agy-sidebar-row, [data-testid="conversation-row-history"]) .agy-row-actions button[aria-expanded="true"] {{
  background: var(--gm-row-act-hv) !important;
  opacity: 1 !important;
}}
/* Seamless full-row gradient hover highlight on unselected rows (zero flicker on icon hover, zero double-paint on overlay <a>) */
html:root[data-gm-host-theme][data-gm-host-theme] body .agy-sidebar-row > a,
html:root[data-gm-host-theme][data-gm-host-theme] body .agy-sidebar-row > a:hover,
html:root[data-gm-host-theme][data-gm-host-theme] body [data-testid="conversation-row-history"] > a,
html:root[data-gm-host-theme][data-gm-host-theme] body [data-testid="conversation-row-history"] > a:hover {{
  background: transparent !important;
  background-image: none !important;
}}
html:root[data-gm-host-theme][data-gm-host-theme] body .agy-sidebar-row:not([data-selected="true"]):not([data-gm-role="active-nav"]):is(:hover, [data-gm-menu-open="1"]),
html:root[data-gm-host-theme][data-gm-host-theme] body [data-testid="conversation-row-history"]:not([data-selected="true"]):is(:hover, [data-gm-menu-open="1"]) {{
  background: var(--gm-soft-hv) !important;
}}

/* Iridescent translucent crystal group headers ("本机"/"Local" & project cards "CODE"/"云端02"/"Daily") — ZERO native flat-gray bar! */
html:root[data-gm-host-theme][data-gm-host-theme] body [data-sidebar-section-drop-id],
html:root[data-gm-host-theme][data-gm-host-theme] body [data-sidebar-section-drop-id].bg-sidebar,
html:root[data-gm-host-theme][data-gm-host-theme] body [data-sidebar-section-drop-id] > div:not([data-testid="project-header"]):not([data-gm-role="group-hdr"]) {{
  background: transparent !important;
  background-color: transparent !important;
  background-image: none !important;
}}
html:root[data-gm-host-theme][data-gm-host-theme] [data-gm-role="group-hdr"],
html:root[data-gm-host-theme][data-gm-host-theme] body button[data-project-card="true"],
html:root[data-gm-host-theme][data-gm-host-theme] body [data-testid="project-header"],
html:root[data-gm-host-theme][data-gm-host-theme] body [data-sidebar-section-drop-id] > div.bg-sidebar {{
  background: var(--gm-grp-hdr) !important;
  background-color: transparent !important;
  border-radius: 8px !important;
  border: 1px solid var(--gm-hair) !important;
  box-shadow: inset 0 1px 0 rgba(255, 255, 255, 0.30) !important;
  transition: background 150ms ease, border-color 150ms ease, box-shadow 150ms ease !important;
}}
html:root[data-gm-host-theme][data-gm-host-theme] body button[data-project-card="true"] > div,
html:root[data-gm-host-theme][data-gm-host-theme] body [data-testid="project-header"] > div {{
  background: transparent !important;
  background-color: transparent !important;
  background-image: none !important;
}}
html:root[data-gm-host-theme][data-gm-host-theme] [data-gm-role="group-hdr"]:hover,
html:root[data-gm-host-theme][data-gm-host-theme] body button[data-project-card="true"]:hover,
html:root[data-gm-host-theme][data-gm-host-theme] body [data-testid="project-header"]:hover,
html:root[data-gm-host-theme][data-gm-host-theme] body [data-sidebar-section-drop-id] > div.bg-sidebar:hover {{
  background: var(--gm-nav-on) !important;
  border-color: var(--gm-halo) !important;
  box-shadow: inset 0 1px 0 rgba(255, 255, 255, 0.38), 0 2px 10px -4px rgba(92, 146, 232, 0.24) !important;
}}

/* 5. Hero "+ 新建对话" misty pill & 2.35.0 .agy-sidebar-raised / [data-testid="new-conversation-button"] — 0ms pure CSS */
html:root[data-gm-host-theme][data-gm-host-theme] [data-gm-role="new-chat-btn"],
html:root[data-gm-host-theme][data-gm-host-theme] body [data-testid="new-conversation-button"],
html:root[data-gm-host-theme][data-gm-host-theme] body .agy-sidebar-raised {{
  background: var(--gm-pill) !important;
  border: 1px solid var(--gm-halo) !important;
  color: var(--gm-pill-fg) !important;
  box-shadow: inset 0 1px 0 rgba(255, 255, 255, 0.16), 0 4px 16px rgba(24, 34, 82, 0.22) !important;
}}
html:root[data-gm-host-theme][data-gm-host-theme] [data-gm-role="new-chat-btn"]:hover,
html:root[data-gm-host-theme][data-gm-host-theme] body [data-testid="new-conversation-button"]:hover,
html:root[data-gm-host-theme][data-gm-host-theme] body .agy-sidebar-raised:hover {{
  background: var(--gm-pill-hv) !important;
  box-shadow: var(--gm-ring) !important;
}}

/* 6. Active sidebar conversation & Settings active tab — soft crystal gradient glow + 3px vertical aurora/rainbow accent (0ms pure CSS!) */
html:root[data-gm-host-theme][data-gm-host-theme] [data-gm-role="active-nav"],
html:root[data-gm-host-theme][data-gm-host-theme] body .agy-sidebar-row[data-selected="true"],
html:root[data-gm-host-theme][data-gm-host-theme] body [data-testid="settings-sidebar"] button.bg-sidebar-secondary {{
  position: relative !important;
  background: var(--gm-nav-on) !important;
  border: 1px solid var(--gm-halo) !important;
  box-shadow: inset 0 1px 0 rgba(255, 255, 255, 0.14) !important;
}}
html:root[data-gm-host-theme][data-gm-host-theme] [data-gm-role="active-nav"]::before,
html:root[data-gm-host-theme][data-gm-host-theme] body .agy-sidebar-row[data-selected="true"]::before,
html:root[data-gm-host-theme][data-gm-host-theme] body [data-testid="settings-sidebar"] button.bg-sidebar-secondary::before {{
  content: "" !important;
  position: absolute !important;
  left: 3px !important;
  top: 20% !important;
  bottom: 20% !important;
  width: 3px !important;
  border-radius: 999px !important;
  background: var(--gm-bar-v) !important;
  pointer-events: none !important;
}}
/* 2.38.0 rounded-full pill rail: inset accent bar so semicircular cap never clips it */
html:root[data-gm-host-theme][data-gm-host-theme] body .agy-sidebar-row[data-selected="true"][data-pill-rail="true"]::before {{
  left: 7px !important;
  top: 26% !important;
  bottom: 26% !important;
}}

:root[data-gm-host-theme] [data-gm-role="sidebar"] button:not([data-gm-role="new-chat-btn"]):not([data-gm-role="active-nav"]):not([data-gm-role="group-hdr"]):not([data-project-card="true"]):not([data-testid="project-header"]):hover,
:root[data-gm-host-theme] [data-gm-role="sidebar"] a:not([data-gm-role="active-nav"]):hover,
:root[data-gm-host-theme] [data-gm-role="right-pane"] button:hover,
:root[data-gm-host-theme] [data-gm-role="right-pane"] a:hover,
:root[data-gm-host-theme] [role="menuitem"]:hover,
:root[data-gm-host-theme] [role="option"]:hover {{
  background: var(--gm-soft-hv) !important;
}}

/* 7. 2.35.0 Dual-Layer Iridescent Composer, Omnibox, Search Box & Native Send Gem Button (ZERO blur -> 120 FPS!) */
html:root[data-gm-host-theme][data-gm-host-theme] body .surface-composer {{
  background: transparent !important;
  background-color: transparent !important;
  border: none !important;
  box-shadow: none !important;
}}
html:root[data-gm-host-theme][data-gm-host-theme] body .surface-composer > .surface-composer-card {{
  background: var(--gm-comp-satin) padding-box, var(--gm-bar) border-box !important;
  border: 1.5px solid transparent !important;
  box-shadow: inset 0 1px 0 rgba(255, 255, 255, 0.22), 0 8px 26px rgba(18, 28, 72, 0.16) !important;
  -webkit-backdrop-filter: none !important;
  backdrop-filter: none !important;
}}
html:root[data-gm-host-theme][data-gm-host-theme] body .surface-composer:focus-within > .surface-composer-card {{
  box-shadow: var(--gm-ring) !important;
}}
/* 2.36.0 Floating Aux-Pane Composer Pill & Expanded Mode (floating satin elevation + crisp status shelf backing) */
html:root[data-gm-host-theme][data-gm-host-theme] body .agy-floating-composer-pill.surface-composer:not([data-has-status="true"]) > .surface-composer-card,
html:root[data-gm-host-theme][data-gm-host-theme] body .agy-floating-composer-expanded .surface-composer > .surface-composer-card {{
  box-shadow: inset 0 1px 0 rgba(255, 255, 255, 0.24), var(--gm-pop-shadow) !important;
}}
html:root[data-gm-host-theme][data-gm-host-theme] body .agy-floating-composer-pill.surface-composer[data-has-status="true"] {{
  background: var(--gm-popover) padding-box, var(--gm-bar) border-box !important;
  border: 1.5px solid transparent !important;
  box-shadow: inset 0 1px 0 rgba(255, 255, 255, 0.24), var(--gm-pop-shadow) !important;
}}
html:root[data-gm-host-theme][data-gm-host-theme] body .agy-floating-composer-pill.surface-composer[data-has-status="true"] > .surface-composer-card {{
  background: var(--gm-comp-satin) !important;
  border: 1px solid var(--gm-hair) !important;
  box-shadow: inset 0 1px 0 rgba(255, 255, 255, 0.18) !important;
}}
html:root[data-gm-host-theme][data-gm-host-theme] body .agy-floating-composer-pill.surface-composer[data-has-status="true"]:focus-within {{
  box-shadow: var(--gm-ring) !important;
}}
html:root[data-gm-host-theme][data-gm-host-theme] body .agy-floating-composer-expanded .agy-floating-composer-shelf-wrap[data-open="true"] {{
  margin-bottom: 6px !important;
  border-radius: 12px !important;
  background: var(--gm-popover) !important;
  border: 1px solid var(--gm-halo) !important;
  box-shadow: var(--gm-pop-shadow) !important;
}}
:root[data-gm-host-theme] [data-gm-role="composer-box"]:not(.surface-composer):not(.surface-composer-card),
:root[data-gm-host-theme] [data-gm-role="search-box"],
html:root[data-gm-host-theme][data-gm-host-theme] body [data-testid="browser-omnibox-pill"] {{
  background: var(--gm-comp) !important;
  border: 1px solid var(--gm-halo) !important;
  box-shadow: inset 0 1px 0 rgba(255, 255, 255, 0.08), 0 8px 28px rgba(8, 12, 34, 0.18) !important;
}}
:root[data-gm-host-theme] [data-gm-role="composer-box"]:not(.surface-composer):focus-within,
:root[data-gm-host-theme] [data-gm-role="search-box"]:focus-within,
html:root[data-gm-host-theme][data-gm-host-theme] body [data-testid="browser-omnibox-pill"]:focus-within,
:root[data-gm-host-theme] [data-gm-role="right-pane"] input:focus {{
  box-shadow: var(--gm-ring) !important;
}}

:root[data-gm-host-theme] [data-gm-role="send-btn"],
html:root[data-gm-host-theme][data-gm-host-theme] body .agy-split-send,
html:root[data-gm-host-theme][data-gm-host-theme] body .agy-send-button:not(:disabled):not([data-testid="input-cancel-button"]) {{
  background: var(--gm-pill) !important;
  border: 1px solid var(--gm-halo) !important;
  color: var(--gm-pill-fg) !important;
  box-shadow: inset 0 1px 0 rgba(255, 255, 255, 0.32), inset 0 -1.5px 0 rgba(0, 0, 0, 0.14), 0 3px 12px rgba(104, 132, 248, 0.34) !important;
}}
:root[data-gm-host-theme] [data-gm-role="send-btn"]:hover,
html:root[data-gm-host-theme][data-gm-host-theme] body .agy-split-send:hover,
html:root[data-gm-host-theme][data-gm-host-theme] body .agy-send-button:not(:disabled):not([data-testid="input-cancel-button"]):hover {{
  background: var(--gm-pill-hv) !important;
  box-shadow: var(--gm-ring) !important;
}}
:root[data-gm-host-theme] [data-gm-role="send-btn"] svg,
html:root[data-gm-host-theme][data-gm-host-theme] body .agy-split-send svg,
html:root[data-gm-host-theme][data-gm-host-theme] body .agy-send-button:not(:disabled):not([data-testid="input-cancel-button"]) svg {{
  color: var(--gm-pill-fg) !important;
}}
/* 2.43.0 split send capsule: inner .agy-send-button stays transparent so the outer .agy-split-send renders one seamless gem pill */
html:root[data-gm-host-theme][data-gm-host-theme] body .agy-split-send > .agy-send-button,
html:root[data-gm-host-theme][data-gm-host-theme] body .agy-split-send > .agy-send-button:hover {{
  background: transparent !important;
  border: none !important;
  box-shadow: none !important;
}}
html:root[data-gm-host-theme][data-gm-host-theme] body .agy-stop-and-send-button:not(:disabled) {{
  background: var(--gm-nav-on) !important;
  border: 1px solid var(--gm-halo) !important;
  box-shadow: inset 0 1px 0 rgba(255, 255, 255, 0.18) !important;
}}
html:root[data-gm-host-theme][data-gm-host-theme] body .agy-stop-and-send-button:not(:disabled):hover {{
  background: var(--gm-pill) !important;
  color: var(--gm-pill-fg) !important;
  box-shadow: var(--gm-ring) !important;
}}

:root[data-gm-host-theme] button[data-variant="primary"],
:root[data-gm-host-theme] button[type="submit"]:not(:disabled) {{
  background: var(--gm-pill) !important;
  border: 1px solid var(--gm-halo) !important;
  color: var(--gm-pill-fg) !important;
}}

/* 8. 2.35.0 Iridescent User Bubbles, Crystal Feature Cards, Aux Tabs, Toggle Groups, Switches & Custom Window Controls */
html:root[data-gm-host-theme][data-gm-host-theme] body .agy-user-bubble-frame {{
  background: transparent !important;
  padding: 0 !important;
}}
html:root[data-gm-host-theme][data-gm-host-theme] body .agy-user-bubble {{
  background: var(--gm-bubble-satin) padding-box, var(--gm-bar) border-box !important;
  border: 1.25px solid transparent !important;
  box-shadow: inset 0 1px 0 rgba(255, 255, 255, 0.24), 0 4px 16px rgba(36, 52, 118, 0.12) !important;
}}
/* 2.42.0 suppresses native ::before 1px gray bubble ring on tinted user bubbles so iridescent border-box stays crisp */
html:root[data-gm-host-theme][data-gm-host-theme] body .agy-user-bubble.agy-user-bubble-tinted::before {{
  content: none !important;
  display: none !important;
}}
:root[data-gm-host-theme] [data-gm-role="user-bubble"]:not(.agy-user-bubble),
:root[data-gm-host-theme] .user-message {{
  background: var(--gm-bubble) !important;
  border: 1px solid var(--gm-halo) !important;
}}
/* Crystal feature cards: artifacts, changed files, queued messages, running tasks, step plan, coordinator workers, feeds, credentials & tips */
html:root[data-gm-host-theme][data-gm-host-theme] body .artifact-card,
html:root[data-gm-host-theme][data-gm-host-theme] body [data-testid="artifact-card"],
html:root[data-gm-host-theme][data-gm-host-theme] body [data-testid="bubble-artifact-card"],
html:root[data-gm-host-theme][data-gm-host-theme] body [data-testid="changed-files-card-header"],
html:root[data-gm-host-theme][data-gm-host-theme] body .files-changed-header,
html:root[data-gm-host-theme][data-gm-host-theme] body [data-testid="queued-messages-card"],
html:root[data-gm-host-theme][data-gm-host-theme] body [data-testid="running-items-panel"] > div > div,
html:root[data-gm-host-theme][data-gm-host-theme] body [data-testid="step-plan-chip"],
html:root[data-gm-host-theme][data-gm-host-theme] body [data-testid="coordinator-worker-card"],
html:root[data-gm-host-theme][data-gm-host-theme] body [data-testid="customization-card"],
html:root[data-gm-host-theme][data-gm-host-theme] body [data-testid="plugin-suggestion-card"],
html:root[data-gm-host-theme][data-gm-host-theme] body [data-testid="feed-card"],
html:root[data-gm-host-theme][data-gm-host-theme] body [data-testid="feed-details"],
html:root[data-gm-host-theme][data-gm-host-theme] body [data-testid="chat-credential-card"],
html:root[data-gm-host-theme][data-gm-host-theme] body [data-testid="chat-automation-card"],
html:root[data-gm-host-theme][data-gm-host-theme] body [data-testid="teammate-message-bubble"]:not(.agy-teammate-bubble),
html:root[data-gm-host-theme][data-gm-host-theme] body [data-testid="archived-chat-banner"],
html:root[data-gm-host-theme][data-gm-host-theme] body [data-testid="computer-stop-all-notice"],
html:root[data-gm-host-theme][data-gm-host-theme] body [data-testid="read-only-conversation-notice"],
html:root[data-gm-host-theme][data-gm-host-theme] body [data-testid="customizations-offline-state"],
html:root[data-gm-host-theme][data-gm-host-theme] body [data-testid="file-viewer-reconnecting-banner"],
html:root[data-gm-host-theme][data-gm-host-theme] body [data-testid="auto-locale-butter-bar"],
html:root[data-gm-host-theme][data-gm-host-theme] body [data-testid="inline-audio-player"],
html:root[data-gm-host-theme][data-gm-host-theme] body [data-testid="inline-video-player"],
html:root[data-gm-host-theme][data-gm-host-theme] body [data-testid="running-action-bar"],
html:root[data-gm-host-theme][data-gm-host-theme] body [data-testid="select-plan-card"]:not(.ring-1),
html:root[data-gm-host-theme][data-gm-host-theme] body .agy-card,
html:root[data-gm-host-theme][data-gm-host-theme] body .agy-tip-card,
html:root[data-gm-host-theme][data-gm-host-theme] body .agy-spotlight-card,
html:root[data-gm-host-theme][data-gm-host-theme] body .agy-callout:not([role="alert"]) {{
  background: var(--gm-card-soft) !important;
  border: 1px solid var(--gm-hair) !important;
  box-shadow: inset 0 1px 0 rgba(255, 255, 255, 0.14) !important;
  transition: border-color 120ms ease !important;
}}
html:root[data-gm-host-theme][data-gm-host-theme] body .artifact-card:hover,
html:root[data-gm-host-theme][data-gm-host-theme] body [data-testid="changed-files-card-header"]:hover,
html:root[data-gm-host-theme][data-gm-host-theme] body [data-testid="coordinator-worker-card"]:hover,
html:root[data-gm-host-theme][data-gm-host-theme] body [data-testid="customization-card"]:hover,
html:root[data-gm-host-theme][data-gm-host-theme] body [data-testid="plugin-suggestion-card"]:hover,
html:root[data-gm-host-theme][data-gm-host-theme] body [data-testid="feed-card"]:not([data-selected="true"]):hover,
html:root[data-gm-host-theme][data-gm-host-theme] body [data-testid="chat-credential-card"]:hover,
html:root[data-gm-host-theme][data-gm-host-theme] body [data-testid="chat-automation-card"]:hover,
html:root[data-gm-host-theme][data-gm-host-theme] body [data-testid="select-plan-card"]:not(.ring-1):hover,
html:root[data-gm-host-theme][data-gm-host-theme] body .agy-spotlight-card:hover {{
  background: var(--gm-grp-hdr) !important;
  border-color: var(--gm-halo) !important;
}}
/* 2.36.0 Feeds active card, Feeds reply input, Session reference cards (preserving left semantic accent bar) & Remote session search */
html:root[data-gm-host-theme][data-gm-host-theme] body [data-testid="feed-card"][data-selected="true"] {{
  background: var(--gm-nav-on) !important;
  border-color: var(--gm-halo) !important;
  box-shadow: var(--gm-ring) !important;
}}
html:root[data-gm-host-theme][data-gm-host-theme] body [data-testid="feed-reply"] > div.focus-within-ring {{
  background: var(--gm-comp) !important;
  border-color: var(--gm-hair) !important;
}}
html:root[data-gm-host-theme][data-gm-host-theme] body [data-testid="feed-reply"] > div.focus-within-ring:focus-within {{
  border-color: var(--gm-halo) !important;
  box-shadow: var(--gm-ring) !important;
}}
html:root[data-gm-host-theme][data-gm-host-theme] body [data-testid="session-ref-card"] {{
  background: var(--gm-card-soft) !important;
  border-top-color: var(--gm-hair) !important;
  border-right-color: var(--gm-hair) !important;
  border-bottom-color: var(--gm-hair) !important;
}}
html:root[data-gm-host-theme][data-gm-host-theme] body [data-testid="session-ref-card"]:hover {{
  background: var(--gm-grp-hdr) !important;
  border-top-color: var(--gm-halo) !important;
  border-right-color: var(--gm-halo) !important;
  border-bottom-color: var(--gm-halo) !important;
}}
/* 2.38.0 Computer Use confirmation card (preserve !border-warning/60 semantic warning border) */
html:root[data-gm-host-theme][data-gm-host-theme] body [data-testid="computer-confirmation-card"] {{
  background: var(--gm-popover) !important;
  box-shadow: var(--gm-pop-shadow) !important;
}}
/* 2.39.0 Computer Use live window tabs, deleted-parent fork banner, select-plan active card & new team agents pill */
html:root[data-gm-host-theme][data-gm-host-theme] body [data-testid="computer-live-window-strip"] {{
  border-bottom-color: var(--gm-hair) !important;
}}
html:root[data-gm-host-theme][data-gm-host-theme] body [data-testid="computer-live-window-tab"]:not([data-selected="true"]):hover {{
  background: var(--gm-soft-hv) !important;
}}
html:root[data-gm-host-theme][data-gm-host-theme] body [data-testid="computer-live-window-tab"][data-selected="true"] {{
  background: var(--gm-nav-on) !important;
  border: 1px solid var(--gm-halo) !important;
  box-shadow: inset 0 1px 0 rgba(255, 255, 255, 0.16) !important;
}}
html:root[data-gm-host-theme][data-gm-host-theme] body [data-testid="fork-banner-deleted-parent"],
html:root[data-gm-host-theme][data-gm-host-theme] body [data-testid="preview-slow-guard-banner"] {{
  background: var(--gm-card-soft) !important;
  border-bottom-color: var(--gm-hair) !important;
}}
html:root[data-gm-host-theme][data-gm-host-theme] body [data-testid="running-subagent-group"] > div:first-child {{
  background: var(--gm-grp-hdr) !important;
}}
html:root[data-gm-host-theme][data-gm-host-theme] body [data-testid="read-only-conversation-notice"] {{
  border-radius: 12px !important;
}}
html:root[data-gm-host-theme][data-gm-host-theme] body [data-testid="select-plan-card"].ring-1 {{
  background: var(--gm-nav-on) !important;
  border-color: var(--gm-halo) !important;
  box-shadow: var(--gm-ring) !important;
}}
html:root[data-gm-host-theme][data-gm-host-theme] body [data-testid="new-team-agents-pill"] {{
  background: var(--gm-nav-on) !important;
  border-color: var(--gm-halo) !important;
}}
html:root[data-gm-host-theme][data-gm-host-theme] body [data-testid="new-team-agents-pill"]:hover {{
  background: var(--gm-pill) !important;
  color: var(--gm-pill-fg) !important;
}}
/* 2.38.0 Context Window & Model Quota Indicator + Popover (0ms pure CSS · zero :has() · clean native outer button + persistent SVG rainbow inner arc) */
html:root[data-gm-host-theme][data-gm-host-theme] body [data-testid="context-usage-indicator"] svg circle:first-child {{
  stroke: var(--gm-ctx-free-bd) !important;
  opacity: 0.42 !important;
}}
html:root[data-gm-host-theme][data-gm-host-theme] body [data-testid="context-usage-indicator"] svg circle:last-child {{
  stroke: url(#gm-ctx-arc-grad) !important;
  stroke-width: 2.35 !important;
}}
html:root[data-gm-host-theme][data-gm-host-theme] body [data-testid="context-usage-panel"] {{
  position: relative !important;
  overflow: hidden !important;
  border-radius: calc(var(--nux-radius-md, 12px) - 1px) calc(var(--nux-radius-md, 12px) - 1px) 0 0 !important;
  background: linear-gradient(180deg, var(--gm-ctx-head-bg) 0%, transparent 100%) !important;
}}
html:root[data-gm-host-theme][data-gm-host-theme] body [data-testid="context-usage-panel"]::before {{
  content: "" !important;
  position: absolute !important;
  top: 0 !important;
  left: 0 !important;
  right: 0 !important;
  height: 2.5px !important;
  background: var(--gm-bar) !important;
  pointer-events: none !important;
}}
html:root[data-gm-host-theme][data-gm-host-theme] body [data-testid="context-usage-panel"] > div:nth-child(2) > span:first-child {{
  font-weight: 600 !important;
  color: var(--gm-ctx-ring) !important;
}}
html:root[data-gm-host-theme][data-gm-host-theme] body [data-testid="context-usage-panel"] [role="img"] {{
  height: 7px !important;
  background: var(--gm-ctx-track) !important;
  box-shadow: inset 0 1px 2px rgba(24, 34, 82, 0.14) !important;
}}
html:root[data-gm-host-theme][data-gm-host-theme] body [data-testid="context-usage-panel"] [role="img"] > div:first-child {{
  background: var(--gm-ctx-sys) !important;
}}
html:root[data-gm-host-theme][data-gm-host-theme] body [data-testid="context-usage-panel"] [role="img"] > div:nth-child(2) {{
  background: var(--gm-ctx-conv) !important;
}}
html:root[data-gm-host-theme][data-gm-host-theme] body [data-testid="context-usage-panel"] dl > span:nth-of-type(1) {{
  width: 9px !important;
  height: 9px !important;
  background: var(--gm-ctx-sys-dot) !important;
  box-shadow: 0 0 0 2px var(--gm-ctx-sys-glow) !important;
}}
html:root[data-gm-host-theme][data-gm-host-theme] body [data-testid="context-usage-panel"] dl > span:nth-of-type(2) {{
  width: 9px !important;
  height: 9px !important;
  background: var(--gm-ctx-conv-dot) !important;
  box-shadow: 0 0 0 2px var(--gm-ctx-conv-glow) !important;
}}
html:root[data-gm-host-theme][data-gm-host-theme] body [data-testid="context-usage-panel"] dl > span:nth-of-type(3) {{
  width: 9px !important;
  height: 9px !important;
  background: var(--gm-ctx-free-bg) !important;
  border: 1.5px solid var(--gm-ctx-free-bd) !important;
}}
html:root[data-gm-host-theme][data-gm-host-theme] body [data-testid="context-usage-panel"] + div {{
  border-top-color: var(--gm-hair) !important;
  background: var(--gm-card-soft) !important;
  border-radius: 0 0 calc(var(--nux-radius-md, 12px) - 1px) calc(var(--nux-radius-md, 12px) - 1px) !important;
  overflow: hidden !important;
}}
html:root[data-gm-host-theme][data-gm-host-theme] body [data-testid="model-quota-panel"] .grid {{
  transition: background 120ms ease !important;
}}
html:root[data-gm-host-theme][data-gm-host-theme] body [data-testid="model-quota-panel"] .grid:hover {{
  background: var(--gm-soft-hv) !important;
}}
html:root[data-gm-host-theme][data-gm-host-theme] body [data-testid="model-quota-panel"] svg[viewBox="0 0 32 32"] circle:first-child {{
  stroke: var(--gm-ctx-free-bd) !important;
  stroke-opacity: 0.42 !important;
}}
html:root[data-gm-host-theme][data-gm-host-theme] body [data-testid="quota-progress-circle"] {{
  stroke-linecap: round !important;
}}
html:root[data-gm-host-theme][data-gm-host-theme] body [data-testid="quota-progress-circle"].stroke-green-500 {{
  stroke: var(--gm-quota-ok) !important;
}}
html:root[data-gm-host-theme][data-gm-host-theme] body [data-testid="quota-progress-circle"].stroke-yellow-500 {{
  stroke: var(--gm-quota-warn) !important;
}}
html:root[data-gm-host-theme][data-gm-host-theme] body [data-testid="quota-progress-circle"].stroke-red-500 {{
  stroke: var(--gm-quota-crit) !important;
}}
html:root[data-gm-host-theme][data-gm-host-theme] body [data-testid="agent-remote-session-search"] {{
  background: var(--gm-grp-hdr) !important;
  border-bottom: 1px solid var(--gm-hair) !important;
}}
html:root[data-gm-host-theme][data-gm-host-theme] body .agy-card-deck-edge {{
  background: var(--gm-soft-hv) !important;
  border-color: var(--gm-hair) !important;
}}
html:root[data-gm-host-theme][data-gm-host-theme] body [data-testid="ask-question-option"]:hover,
html:root[data-gm-host-theme][data-gm-host-theme] body [data-testid="conversation-navigator-card"]:hover,
html:root[data-gm-host-theme][data-gm-host-theme] body [data-testid="conversation-navigator-group-card-header"]:hover,
html:root[data-gm-host-theme][data-gm-host-theme] body .agy-hover-row:not(.bg-secondary):hover {{
  background: var(--gm-soft-hv) !important;
}}
html:root[data-gm-host-theme][data-gm-host-theme] body .agy-hover-row.bg-secondary,
html:root[data-gm-host-theme][data-gm-host-theme] body .agy-hover-row[data-selected="true"],
html:root[data-gm-host-theme][data-gm-host-theme] body .agy-hover-row[aria-selected="true"] {{
  background: var(--gm-nav-on) !important;
  border: 1px solid var(--gm-halo) !important;
}}
/* 2.35.1 Unified Controls: Fields, Textareas, Select Triggers, Pills & Shortcut Keycaps */
html:root[data-gm-host-theme][data-gm-host-theme] body .agy-field,
html:root[data-gm-host-theme][data-gm-host-theme] body textarea.agy-textarea {{
  background: var(--gm-comp) !important;
  border-color: var(--gm-hair) !important;
}}
html:root[data-gm-host-theme][data-gm-host-theme] body .agy-field:focus-within,
html:root[data-gm-host-theme][data-gm-host-theme] body input.agy-field:focus,
html:root[data-gm-host-theme][data-gm-host-theme] body textarea.agy-textarea:focus {{
  border-color: var(--gm-halo) !important;
  box-shadow: var(--gm-ring) !important;
}}
html:root[data-gm-host-theme][data-gm-host-theme] body .agy-select-trigger,
html:root[data-gm-host-theme][data-gm-host-theme] body .agy-pill {{
  background: var(--gm-card-soft) !important;
  border-color: var(--gm-hair) !important;
}}
html:root[data-gm-host-theme][data-gm-host-theme] body .agy-select-trigger:hover,
html:root[data-gm-host-theme][data-gm-host-theme] body .agy-pill:hover {{
  background: var(--gm-soft-hv) !important;
  border-color: var(--gm-halo) !important;
}}
html:root[data-gm-host-theme][data-gm-host-theme] body .agy-shortcut-keycap {{
  background: var(--gm-grp-hdr) !important;
  border: 1px solid var(--gm-hair) !important;
}}
/* 2.35.0 Right-pane Aux Tabs & Toggle Groups */
html:root[data-gm-host-theme][data-gm-host-theme] body .agy-aux-tab:hover {{
  background: var(--gm-soft-hv) !important;
}}
html:root[data-gm-host-theme][data-gm-host-theme] body .agy-aux-tab.bg-secondary,
html:root[data-gm-host-theme][data-gm-host-theme] body .agy-aux-tab[aria-selected="true"],
html:root[data-gm-host-theme][data-gm-host-theme] body .agy-aux-tab[data-active="true"] {{
  background: var(--gm-nav-on) !important;
  border: 1px solid var(--gm-halo) !important;
  box-shadow: inset 0 1px 0 rgba(255, 255, 255, 0.16) !important;
}}
html:root[data-gm-host-theme][data-gm-host-theme] body [data-slot="toggle-group"] {{
  background: var(--gm-seg-track) !important;
  border: 1px solid var(--gm-hair) !important;
}}
html:root[data-gm-host-theme][data-gm-host-theme] body [data-slot="toggle-group"] [data-pressed],
html:root[data-gm-host-theme][data-gm-host-theme] body [data-slot="toggle-group"] [aria-pressed="true"],
html:root[data-gm-host-theme][data-gm-host-theme] body [data-slot="toggle-group"] [data-state="on"] {{
  background: var(--gm-pill) !important;
  color: var(--gm-pill-fg) !important;
  border: 1px solid var(--gm-halo) !important;
}}
/* 2.35.0 Custom Window Controls (when enabled via --custom-window-controls / Insiders) */
html:root[data-gm-host-theme][data-gm-host-theme] body [data-testid="custom-window-controls"] {{
  background: transparent !important;
}}
html:root[data-gm-host-theme][data-gm-host-theme] body [data-testid="window-control-minimize"]:hover,
html:root[data-gm-host-theme][data-gm-host-theme] body [data-testid="window-control-maximize"]:hover {{
  background: var(--gm-soft-hv) !important;
}}
:root[data-gm-host-theme] [data-gm-role="review-bar"] {{
  background: var(--gm-soft-hv) !important;
  border: 1px solid var(--gm-hair) !important;
}}
:root[data-gm-host-theme] [data-gm-role="code-card"]:not([data-markdown-root]),
html:root[data-gm-host-theme][data-gm-host-theme] body .md-code-surface,
html:root[data-gm-host-theme][data-gm-host-theme] body [data-testid="setup-script-output"],
html:root[data-gm-host-theme][data-gm-host-theme] body .agy-md-table {{
  background: var(--gm-code) !important;
  border: 1px solid var(--gm-hair) !important;
}}
:root[data-gm-host-theme] pre[data-gm-role="code-card"] {{
  border-radius: 10px !important;
}}
:root[data-gm-host-theme] [role="switch"][aria-checked="true"],
:root[data-gm-host-theme] [role="switch"][data-state="checked"] {{
  background: var(--gm-bar) !important;
  border-color: var(--gm-halo) !important;
}}
:root[data-gm-host-theme] [role="tab"][aria-selected="true"] {{
  background: var(--gm-pill) !important;
  color: var(--gm-pill-fg) !important;
  border-color: var(--gm-halo) !important;
}}

/* 9. Selection & aurora scrollbar */
:root[data-gm-host-theme] ::selection {{
  background: var(--gm-sel-bg) !important;
}}
:root[data-gm-host-theme] ::-webkit-scrollbar-thumb {{
  background: var(--gm-scroll) !important;
  border-radius: 999px !important;
}}
"""


def build_preload_snippet(css_text: str, intensity: str, theme: str = "aurora") -> str:
    safe_css = css_text.replace(START_MARKER, "/* GEMINI_HOST_GRADIENT_THEME_START */").replace(
        END_MARKER, "/* GEMINI_HOST_GRADIENT_THEME_END */"
    )
    css_json = json.dumps(safe_css, ensure_ascii=False)
    meta_json = json.dumps({"version": VERSION_TAG, "intensity": intensity, "theme": theme}, ensure_ascii=False)
    return f"""
{START_MARKER}
;(function() {{
  try {{
    const g = globalThis;
    if (!g || !g.document || (g.top && g.self && g.top !== g.self)) return;
    const META = {meta_json};
    const CSS_TEXT = {css_json};
    const STYLE_ID = 'gemini-host-gradient-theme-style';
    const SVG_DEFS_ID = 'gemini-host-gradient-svg-defs';
    const ENABLE_KEY = 'gemini_host_gradient_enabled';

    // Universal CSS Color 4 alpha parser: handles rgb/rgba, oklch, oklab, color(srgb ...), hsl, #hex!
    function getColorAlpha(str) {{
      if (!str) return 0;
      const s = String(str).trim().toLowerCase();
      if (!s || s === 'transparent' || s === 'none' || s === 'rgba(0, 0, 0, 0)') return 0;
      const slash = /\\/\\s*([0-9]*\\.?[0-9]+)(%?)\\s*\\)$/.exec(s);
      if (slash) {{
        const v = parseFloat(slash[1]);
        return slash[2] === '%' ? v / 100 : v;
      }}
      const legacy4 = /^(?:rgba|hsla)\\([^,]+,[^,]+,[^,]+,\\s*([0-9]*\\.?[0-9]+)(%?)\\s*\\)$/.exec(s);
      if (legacy4) {{
        const v = parseFloat(legacy4[1]);
        return legacy4[2] === '%' ? v / 100 : v;
      }}
      const hexA = /^#([0-9a-f]{{4}}|[0-9a-f]{{8}})$/.exec(s);
      if (hexA) {{
        const h = hexA[1];
        const aHex = h.length === 4 ? h[3] + h[3] : h.slice(6, 8);
        return parseInt(aHex, 16) / 255;
      }}
      return 1;
    }}

    // Accurate sRGB decoder via 1x1 canvas for ANY CSS Color 4 format (oklch/oklab/color/rgb/hex)
    let _cCtx = null;
    function colorToRgba(str) {{
      if (!str) return null;
      const s = String(str).trim();
      if (!s || s === 'transparent') return [0, 0, 0, 0];
      const hex = /^#([0-9a-f]{{3}}|[0-9a-f]{{6}})$/i.exec(s);
      if (hex) {{
        const h = hex[1].length === 3 ? hex[1].split('').map(c => c + c).join('') : hex[1];
        return [parseInt(h.slice(0, 2), 16), parseInt(h.slice(2, 4), 16), parseInt(h.slice(4, 6), 16), 1];
      }}
      const rgb = /^rgba?\\(\\s*(\\d+(?:\\.\\d+)?)[,\\s]+(\\d+(?:\\.\\d+)?)[,\\s]+(\\d+(?:\\.\\d+)?)(?:[,\\s/]+(\\d*(?:\\.\\d+)?)(%?))?\\s*\\)/i.exec(s);
      if (rgb) {{
        const a = rgb[4] !== undefined && rgb[4] !== '' ? (rgb[5] === '%' ? Number(rgb[4]) / 100 : Number(rgb[4])) : 1;
        return [Number(rgb[1]), Number(rgb[2]), Number(rgb[3]), a];
      }}
      try {{
        if (!_cCtx) {{
          const c = g.document.createElement('canvas');
          c.width = 1;
          c.height = 1;
          _cCtx = c.getContext('2d', {{ willReadFrequently: true }});
        }}
        if (_cCtx) {{
          _cCtx.clearRect(0, 0, 1, 1);
          _cCtx.fillStyle = 'rgba(0,0,0,0)';
          _cCtx.fillStyle = s;
          _cCtx.fillRect(0, 0, 1, 1);
          const d = _cCtx.getImageData(0, 0, 1, 1).data;
          return [d[0], d[1], d[2], d[3] / 255];
        }}
      }} catch (_) {{}}
      return null;
    }}

    function detectHostMode() {{
      const root = g.document.documentElement;
      if (!root) return 'dark';
      const dt = (root.getAttribute('data-theme') || '').toLowerCase();
      if (dt === 'light' || dt === 'dark') return dt;
      if (root.classList.contains('light')) return 'light';
      if (root.classList.contains('dark')) return 'dark';
      const inlineBg = root.style ? root.style.getPropertyValue('--background') : '';
      const rgb = colorToRgba(inlineBg);
      if (rgb && rgb[3] > 0.1) {{
        const lum = 0.299 * rgb[0] + 0.587 * rgb[1] + 0.114 * rgb[2];
        return lum >= 140 ? 'light' : 'dark';
      }}
      return g.matchMedia && g.matchMedia('(prefers-color-scheme: light)').matches ? 'light' : 'dark';
    }}

    function isEnabled() {{
      try {{ return g.localStorage.getItem(ENABLE_KEY) !== 'off'; }} catch (_) {{ return true; }}
    }}

    function inspectStyle(el) {{
      try {{
        const cs = g.getComputedStyle(el);
        const bi = cs.backgroundImage;
        return {{
          cs,
          alpha: getColorAlpha(cs.backgroundColor),
          hasGrad: !!(bi && bi !== 'none' && bi.indexOf('gradient') !== -1),
        }};
      }} catch (_) {{ return {{ cs: null, alpha: 0, hasGrad: false }}; }}
    }}

    function getAlpha(el) {{
      return inspectStyle(el).alpha;
    }}

    function hasBgGradient(el) {{
      return inspectStyle(el).hasGrad;
    }}

    function inFloatingLayer(el) {{
      return !!(el.closest && el.closest('[role="dialog"], [role="menu"], [role="listbox"], [role="tooltip"], [data-mention-menu], [data-popover-popup], [data-select-popup], [data-peek-surface="open"], .agy-overlay, .agy-dialog, .agy-fastpick, .agy-toast, .agy-selection-pill, .compact-tooltip, .surface-opaque, .aux-drawer-popup, .agy-takeover-card, .animate-overview-panel, [data-testid="bottom-sheet"], [data-testid="live-docked"], [data-testid="lsp-peek-references-panel"], [data-testid="browser-autocomplete-dropdown"], [data-testid="context-menu-popup"], [data-testid="context-menu-submenu-popup"], [data-testid="side-question-panel"], [data-testid="voice-dock"], [data-testid="voice-dock-composer"], [data-testid="voice-speed-panel"], [data-testid="voice-picker"], [data-testid="webview-download-drawer"], [data-testid="webview-prompt-card"], [data-testid="inline-permission-card"], [data-testid="computer-permissions-card"], [data-radix-popper-content-wrapper], [aria-modal="true"]'));
    }}

    function isInteractiveRole(el) {{
      const t = el.tagName;
      if (t === 'BUTTON' || t === 'A' || t === 'INPUT' || t === 'TEXTAREA' || t === 'SELECT' || t === 'PRE' || t === 'CODE') return true;
      const r = el.getAttribute && el.getAttribute('role');
      return r === 'button' || r === 'tab' || r === 'switch' || r === 'menuitem' || r === 'option' || r === 'textbox';
    }}

    // Diff-only role updater -> ZERO flicker!
    function syncRoles(nextMap) {{
      g.document.querySelectorAll('[data-gm-role]').forEach(el => {{
        const wanted = nextMap.get(el);
        if (!wanted) el.removeAttribute('data-gm-role');
        else if (el.getAttribute('data-gm-role') !== wanted) el.setAttribute('data-gm-role', wanted);
      }});
      nextMap.forEach((role, el) => {{
        if (el.getAttribute('data-gm-role') !== role) el.setAttribute('data-gm-role', role);
      }});
    }}

    const STRUCT_TAGS = new Set(['DIV', 'MAIN', 'ASIDE', 'NAV', 'HEADER', 'FOOTER', 'SECTION', 'ARTICLE', 'UL']);
    const SKIP_DESCEND_TAGS = new Set(['PRE', 'CODE', 'SVG', 'IFRAME', 'CANVAS', 'TEXTAREA', 'VIDEO', 'IMG', 'SCRIPT', 'STYLE']);
    const GROUP_HDR_RE = /^(?:本机|Local|Remote|远程|置顶对话|Pinned|对话|Conversations|项目|Projects|设置|Settings|自定义|Customizations|自动化|Automations|显示全部|Show All)$/i;
    const GROUP_PILL_RE = /^(?:本机|Local|Remote|远程)$/i;
    const NEW_CHAT_RE = /^(?:\\+\\s*)?(?:新建对话|New Conversation|New Chat)$/i;
    const TIME_SUFFIX_RE = /(?:\\d+\\s*[smhdw](?=[^a-zA-Z]|$)|刚刚|分钟|小时|天前)/i;
    const ACTIVE_BG_TOKEN_RE = /^(?:bg-secondary|bg-accent|bg-muted|bg-card|bg-surface|bg-selected|bg-active|bg-sidebar-accent|bg-white\\/|bg-foreground\\/|bg-primary\\/)/;

    function isRedStopColor(el) {{
      try {{
        const rgb = colorToRgba(g.getComputedStyle(el).backgroundColor);
        return !!(rgb && rgb[3] > 0.5 && rgb[0] > 175 && rgb[1] < 95 && rgb[2] < 95);
      }} catch (_) {{ return false; }}
    }}

    // Ultra-fast structural BFS: handles display:contents, skips heavy transcript/sidebar trees BEFORE layout reads!
    function collectStructuralNodes(rootEl, maxNodes, maxDepth, vw) {{
      const out = [];
      if (!rootEl) return out;
      const q = [];
      let qi = 0;
      for (let c = rootEl.firstElementChild; c; c = c.nextElementSibling) {{
        q.push([c, 1]);
      }}
      while (qi < q.length && out.length < maxNodes) {{
        const [el, depth] = q[qi++];
        if (!el || SKIP_DESCEND_TAGS.has(el.tagName)) continue;
        const tid = el.getAttribute && el.getAttribute('data-testid');
        if (tid === 'conversation-view' || tid === 'conversation-list-sidebar' || tid === 'settings-sidebar') continue;
        if (el.hasAttribute && (el.hasAttribute('data-sidebar-scroll-container') || el.hasAttribute('data-mention-menu') || el.hasAttribute('data-popover-popup') || el.hasAttribute('data-select-popup'))) continue;
        const roleAttr = el.getAttribute && el.getAttribute('role');
        if (roleAttr === 'dialog' || roleAttr === 'menu' || roleAttr === 'listbox' || roleAttr === 'tooltip') continue;
        const r = el.getBoundingClientRect();
        const isZeroWrap = (r.width === 0 && r.height === 0);
        if (!isZeroWrap && (r.width < 4 || r.height < 12)) continue;
        if (!isZeroWrap && r.width < 24 && r.top > 92) continue;
        if (!isZeroWrap && STRUCT_TAGS.has(el.tagName)) {{
          out.push({{ el, r }});
          if (el.hasAttribute && (el.hasAttribute('data-main-content-body') || el.hasAttribute('data-side-panel-body'))) continue;
          if (r.top >= 80 && r.left >= 150 && r.width >= vw * 0.28 && el.scrollHeight > el.clientHeight + 240 && el.childElementCount >= 6) {{
            continue;
          }}
        }}
        if (depth < maxDepth) {{
          for (let c = el.firstElementChild; c; c = c.nextElementSibling) {{
            q.push([c, depth + 1]);
          }}
        }}
      }}
      return out;
    }}

    const clickState = {{ dlgEl: null, dlgTs: 0, segEl: null, segTs: 0 }};
    const refs = {{ sb: null, rp: null, panes: [], cbs: [], topbars: [], activeNavEl: null, lastHdrTitle: '', isNative235: false }};
    const hitTestCleared = new Set();
    const _donePre = new WeakSet();
    const _doneBubble = new WeakSet();
    const _chatCardCache = new Map(); // live chat card el -> role ('code-card' | 'clear-bg' | 'user-bubble')
    const _fadeWidthCache = new WeakMap();
    let _fadeRaf = 0;
    let _pendingFadeRow = null;

    // Fast O(1) rAF-coalesced helper: measure exact pixel boundary where title text dissolves before first action icon
    let _hasOpenRowMenu = false;
    function measureRowFade(row, force) {{
      if (!row || !row.isConnected) return;
      const rw = row.clientWidth || 0;
      if (!force && rw > 0 && _fadeWidthCache.get(row) === rw) return;
      const titleEl = row.querySelector('span.truncate');
      const actEl = row.querySelector('.agy-row-actions');
      if (!titleEl || !actEl) return;
      if (actEl.getAttribute('data-flow-actions') === 'true') {{
        if (row.getAttribute('data-gm-flow-actions') !== '1') row.setAttribute('data-gm-flow-actions', '1');
        if (rw > 0) _fadeWidthCache.set(row, rw);
        return;
      }}
      if (row.hasAttribute('data-gm-flow-actions')) row.removeAttribute('data-gm-flow-actions');
      let firstLeft = Infinity;
      const btns = actEl.querySelectorAll('button, [role="button"]');
      for (let i = 0; i < btns.length; i++) {{
        const br = btns[i].getBoundingClientRect();
        if (br.width > 4 && br.left < firstLeft) firstLeft = br.left;
      }}
      if (!isFinite(firstLeft)) return;
      const tr = titleEl.getBoundingClientRect();
      if (tr.width < 12) return;
      if (rw > 0) _fadeWidthCache.set(row, rw);
      const fadeEnd = Math.max(0, Math.floor(firstLeft - tr.left - 3));
      const fadeStart = Math.max(0, fadeEnd - 22);
      const sVal = fadeStart + 'px';
      const eVal = fadeEnd + 'px';
      if (row.style.getPropertyValue('--gm-fade-s') !== sVal) row.style.setProperty('--gm-fade-s', sVal);
      if (row.style.getPropertyValue('--gm-fade-e') !== eVal) row.style.setProperty('--gm-fade-e', eVal);
    }}
    function scheduleRowFade(row) {{
      _pendingFadeRow = row;
      if (_fadeRaf) return;
      _fadeRaf = g.requestAnimationFrame(() => {{
        _fadeRaf = 0;
        const r = _pendingFadeRow;
        _pendingFadeRow = null;
        if (r && r.isConnected) measureRowFade(r, false);
      }});
    }}
    function syncOpenRowMenus() {{
      const doc = g.document;
      const openBtns = doc.querySelectorAll('.agy-row-actions [data-state="open"], .agy-row-actions [aria-expanded="true"]');
      const openSet = new Set();
      for (let i = 0; i < openBtns.length; i++) {{
        const r = openBtns[i].closest('.agy-sidebar-row, [data-testid="conversation-row-history"]');
        if (r) {{ openSet.add(r); measureRowFade(r); }}
      }}
      doc.querySelectorAll('[data-gm-menu-open="1"]').forEach(r => {{
        if (!openSet.has(r)) r.removeAttribute('data-gm-menu-open');
      }});
      openSet.forEach(r => {{
        if (r.getAttribute('data-gm-menu-open') !== '1') r.setAttribute('data-gm-menu-open', '1');
      }});
      _hasOpenRowMenu = openSet.size > 0;
    }}

    // Fast active conversation title lookup from top header breadcrumb ("代码 / <title>")
    function readActiveHeaderTitle() {{
      const doc = g.document;
      try {{
        const scanList = (nodes, limit) => {{
          for (let i = 0; i < nodes.length && i < limit; i++) {{
            const el = nodes[i];
            const r = el.getBoundingClientRect();
            if (r.top < 24 || r.top > 82 || r.left < 160 || r.height < 14 || r.height > 44 || r.width < 120) continue;
            const t = (el.textContent || '').replace(/\\s+/g, ' ').trim();
            const slashIdx = t.indexOf(' / ');
            if (slashIdx !== -1 && t.length > slashIdx + 5 && t.length < 220) {{
              const after = t.slice(slashIdx + 3).replace(/[.…]+$/, '').trim();
              if (after.length >= 4) return after.toLowerCase();
            }}
          }}
          return '';
        }};
        for (const tb of refs.topbars) {{
          if (tb && tb.isConnected) {{
            const hit = scanList(tb.querySelectorAll('div, span, h1, h2'), 80);
            if (hit) return hit;
          }}
        }}
        const hdrHit = scanList(doc.querySelectorAll('header div, header span, header h1, header h2'), 80);
        if (hdrHit) return hdrHit;
        return scanList(doc.querySelectorAll('header, div, span, h1, h2'), 220);
      }} catch (_) {{ return ''; }}
    }}

    // Micro-pass: sync circular Send/Voice action button inside a composer box (0ms skip on 2.35.0 .agy-send-button!)
    function syncSendBtnInBox(box, targetMap) {{
      if (!box || !box.isConnected) return;
      if (box.querySelector('.agy-send-button')) return;
      const br = box.getBoundingClientRect();
      const cbtns = [...box.querySelectorAll('button, [role="button"]')].filter(cb => {{
        const cr = cb.getBoundingClientRect();
        if (cr.width < 24 || cr.width > 48 || Math.abs(cr.width - cr.height) > 6 || cr.bottom < br.bottom - 44) return false;
        if (isRedStopColor(cb)) return false;
        const innerRed = cb.querySelector('div, span');
        if (innerRed && isRedStopColor(innerRed)) return false;
        return getAlpha(cb) > 0.5 || cb.getAttribute('data-gm-role') === 'send-btn' || !!cb.querySelector('[data-gm-role="send-btn"]') || (innerRed && getAlpha(innerRed) > 0.5);
      }});
      cbtns.sort((a, b) => b.getBoundingClientRect().right - a.getBoundingClientRect().right);
      let targetBtn = null;
      if (cbtns[0]) {{
        const btn = cbtns[0];
        const br0 = btn.getBoundingClientRect();
        targetBtn = btn;
        if (getAlpha(btn) <= 0.5 && btn.getAttribute('data-gm-role') !== 'send-btn') {{
          const innerCircle = [...btn.querySelectorAll('div, span')].find(ch => {{
            const chR = ch.getBoundingClientRect();
            return chR.width >= br0.width * 0.72 && chR.height >= br0.height * 0.72 && (getAlpha(ch) > 0.5 || ch.getAttribute('data-gm-role') === 'send-btn');
          }});
          if (innerCircle) targetBtn = innerCircle;
        }}
      }}
      if (targetMap) {{
        if (targetBtn) targetMap.set(targetBtn, 'send-btn');
      }} else {{
        box.querySelectorAll('[data-gm-role="send-btn"]').forEach(el => {{
          if (el !== targetBtn) el.removeAttribute('data-gm-role');
        }});
        if (targetBtn && targetBtn.getAttribute('data-gm-role') !== 'send-btn') {{
          targetBtn.setAttribute('data-gm-role', 'send-btn');
        }}
      }}
    }}

    // Micro-pass: 2.35.0 0-reflow fast path + legacy fallback (NEVER crawls 1,500 sidebar divs on 2.35.0!)
    function syncSidebarInto(sidebarEl, targetMap) {{
      if (!sidebarEl || !sidebarEl.isConnected) return;
      const isNative235 = !!sidebarEl.querySelector('.agy-sidebar-row, [data-testid="new-conversation-button"], [data-testid="conversation-list-sidebar"]');
      if (isNative235) {{
        refs.isNative235 = true;
        // 2.35.x styles active rows (.agy-sidebar-row[data-selected="true"]), new-chat-btn, and project cards in 0ms pure CSS!
        // Only tag lightweight "本机/Local/Remote" group pills (< 20 buttons) — ZERO div crawl, ZERO getBoundingClientRect!
        const sbBtns = sidebarEl.querySelectorAll('button:not([data-project-card]):not([data-testid="new-conversation-button"])');
        const writes = [];
        for (let i = 0; i < sbBtns.length && i < 40; i++) {{
          const b = sbBtns[i];
          if (b.closest && b.closest('.agy-sidebar-row')) continue;
          const txt = (b.textContent || '').trim();
          if (txt.length >= 2 && txt.length <= 12 && GROUP_PILL_RE.test(txt)) {{
            if (targetMap) targetMap.set(b, 'group-hdr');
            else writes.push([b, 'group-hdr']);
          }}
        }}
        if (!targetMap) {{
          for (let i = 0; i < writes.length; i++) {{
            if (writes[i][0].getAttribute('data-gm-role') !== writes[i][1]) writes[i][0].setAttribute('data-gm-role', writes[i][1]);
          }}
        }}
        refs.activeNavEl = sidebarEl.querySelector('.agy-sidebar-row[data-selected="true"]');
        return;
      }}
      const activeHeaderTitle = readActiveHeaderTitle();
      refs.lastHdrTitle = activeHeaderTitle;
      const sbOwned = targetMap ? null : new Map();
      const sbClear = targetMap ? null : new Set();
      const rowMarks = [];
      const putOwned = (el, role) => {{
        if (targetMap) targetMap.set(el, role);
        else sbOwned.set(el, role);
      }};
      const putClear = (el) => {{
        if (targetMap) targetMap.set(el, 'clear-bg');
        else sbClear.add(el);
      }};

      // Phase 1: Pure READ pass (NO DOM writes inside loop -> zero layout thrash!)
      const navs = sidebarEl.querySelectorAll('button, a, [role="button"], [role="listitem"], div');
      const candRows = [];
      for (let i = 0; i < navs.length; i++) {{
        const b = navs[i];
        if (b === sidebarEl) continue;
        const r = b.getBoundingClientRect();
        if (r.width < 60 || r.width > 360 || r.height < 16 || r.height > 86) continue;
        candRows.push([b, r]);
      }}
      const convRows = [];
      for (let i = 0; i < candRows.length; i++) {{
        const [b, r] = candRows[i];
        const txt = (b.textContent || '').replace(/\\s+/g, ' ').trim();
        if (!txt) continue;
        if (NEW_CHAT_RE.test(txt) && (b.tagName === 'BUTTON' || b.getAttribute('role') === 'button' || b.tagName === 'A')) {{
          putOwned(b, 'new-chat-btn');
          continue;
        }}
        if (b.matches && b.matches('button[data-project-card="true"], [data-testid="project-header"]')) {{
          putOwned(b, 'group-hdr');
          const dropWrap = b.closest && b.closest('[data-sidebar-section-drop-id]');
          if (dropWrap && dropWrap !== b) putClear(dropWrap);
          continue;
        }}
        if (GROUP_PILL_RE.test(txt) && r.height <= 42) {{
          const isActualBtn = (b.tagName === 'BUTTON' || b.getAttribute('role') === 'button');
          const hasInnerBtn = !isActualBtn && !!b.querySelector('button, [role="button"]');
          if (isActualBtn || (!hasInnerBtn && (parseFloat(g.getComputedStyle(b).borderRadius) || 0) >= 4)) {{
            putOwned(b, 'group-hdr');
          }} else if (hasInnerBtn) {{
            putClear(b);
          }}
          continue;
        }}
        if (GROUP_HDR_RE.test(txt) && r.height <= 38) {{
          if (!isInteractiveRole(b)) putClear(b);
          const par = b.parentElement;
          if (par && par !== sidebarEl && !isInteractiveRole(par) && par.getBoundingClientRect().height <= 38) {{
            putClear(par);
          }}
          continue;
        }}
        if (GROUP_HDR_RE.test(txt) || NEW_CHAT_RE.test(txt) || txt.length <= 2 || r.height < 38) continue;
        const st = inspectStyle(b);
        const rad = st.cs ? (parseFloat(st.cs.borderRadius) || 0) : 0;
        const a = st.alpha;
        const cls = typeof b.className === 'string' ? b.className : '';
        const isClickableRow = (b.tagName === 'BUTTON' || b.tagName === 'A' || b.getAttribute('role') === 'button' || rad >= 4);
        if (isClickableRow && r.width >= 110) rowMarks.push(b);
        const already = b.getAttribute('data-gm-role') === 'active-nav';
        const hasAria = b.getAttribute('aria-current') === 'page' || b.getAttribute('aria-selected') === 'true' || b.getAttribute('data-active') === 'true' || b.getAttribute('data-state') === 'active' || b.getAttribute('data-selected') === 'true';
        const clsHit = cls.split(/\\s+/).some(tok => tok && !tok.includes(':') && ACTIVE_BG_TOKEN_RE.test(tok));
        const hovered = b.matches && b.matches(':hover');
        const normTxt = txt.toLowerCase();
        const titleKey = activeHeaderTitle.slice(0, Math.min(10, activeHeaderTitle.length));
        const titleMatch = !!(titleKey.length >= 4 && normTxt.startsWith(titleKey));
        if (isClickableRow && (titleMatch || hasAria || already || clsHit || a > 0.015)) {{
          const isBtn = (b.tagName === 'BUTTON' || b.tagName === 'A' || b.getAttribute('role') === 'button') ? 6 : 0;
          const hasTime = TIME_SUFFIX_RE.test(txt) ? 2 : 0;
          const score = (titleMatch ? 60 : 0) + (hasAria ? 30 : 0) + (clsHit ? 20 : 0) + (a > 0.015 ? (hovered ? 4 : 12) : 0) + isBtn + hasTime + (already ? 2 : 0);
          convRows.push({{ el: b, score, width: r.width }});
        }}
      }}
      convRows.sort((a, b) => (b.score - a.score) || (b.width - a.width));
      let activeRow = null;
      for (const item of convRows) {{
        if (item.el.closest('[data-gm-role="new-chat-btn"]') || item.el.closest('[data-gm-role="group-hdr"]')) continue;
        activeRow = item.el;
        putOwned(item.el, 'active-nav');
        break;
      }}
      refs.activeNavEl = activeRow;

      // Phase 2: Pure WRITE pass (after ALL reads!)
      for (let i = 0; i < rowMarks.length; i++) {{
        if (rowMarks[i].getAttribute('data-gm-row') !== '1') rowMarks[i].setAttribute('data-gm-row', '1');
      }}
      if (!targetMap) {{
        sidebarEl.querySelectorAll('[data-gm-role="active-nav"], [data-gm-role="new-chat-btn"], [data-gm-role="group-hdr"]').forEach(el => {{
          const want = sbOwned.get(el);
          if (!want) el.removeAttribute('data-gm-role');
          else if (el.getAttribute('data-gm-role') !== want) el.setAttribute('data-gm-role', want);
        }});
        sbOwned.forEach((role, el) => {{
          if (el.getAttribute('data-gm-role') !== role) el.setAttribute('data-gm-role', role);
        }});
        sbClear.forEach(el => {{
          if (!sbOwned.has(el) && el.getAttribute('data-gm-role') !== 'clear-bg') el.setAttribute('data-gm-role', 'clear-bg');
        }});
      }}
    }}

    // Micro-pass: Time-sliced idle <pre> pass ONLY (ZERO [class*="border"] scan, ZERO 2.35.0 user-bubble crawl!)
    function syncChatCardsInPane(pane, targetMap, deadline) {{
      if (!pane || !pane.isConnected) return;
      // Prune detached cache entries lazily & replay live entries in O(k)
      if (_chatCardCache.size > 0) {{
        _chatCardCache.forEach((role, el) => {{
          if (!el || !el.isConnected) {{ _chatCardCache.delete(el); return; }}
          if (targetMap && !targetMap.has(el)) targetMap.set(el, role);
        }});
      }}

      const writes = [];
      const queueWrite = (el, role) => {{
        if (!el || el === pane) return;
        if (targetMap) {{
          if (!targetMap.has(el)) targetMap.set(el, role);
        }} else {{
          writes.push([el, role]);
        }}
        _chatCardCache.set(el, role);
      }};
      const hasRole = (el) => (targetMap ? targetMap.has(el) : _chatCardCache.has(el));

      // 1) Time-sliced incremental <pre> scan (max 12 new blocks per idle frame -> ZERO switch freeze!)
      const hasStandaloneClassPrefix = (el, prefixes) => {{
        const cls = el && typeof el.className === 'string' ? el.className : '';
        if (!cls) return false;
        const toks = cls.trim().split(/\s+/);
        for (let i = 0; i < toks.length; i++) {{
          const t = toks[i];
          if (t.indexOf('[') !== -1 || t.indexOf(':') !== -1) continue;
          for (let j = 0; j < prefixes.length; j++) {{
            if (t === prefixes[j] || t.startsWith(prefixes[j])) return true;
          }}
        }}
        return false;
      }};
      const isCodeWrapperDiv = (el) => {{
        if (!el || el.tagName !== 'DIV' || el === pane) return false;
        if (el.hasAttribute('data-markdown-root') || el.hasAttribute('data-testid')) return false;
        if (el.childElementCount > 3) return false;
        if (el.querySelector('p, ul, ol, h1, h2, h3, h4, h5, h6, blockquote, table')) return false;
        return hasStandaloneClassPrefix(el, ['rounded']) && hasStandaloneClassPrefix(el, ['border', 'bg-']);
      }};
      const pres = pane.querySelectorAll('pre');
      let processed = 0;
      let hasMore = false;
      for (let pi = 0; pi < pres.length; pi++) {{
        const pre = pres[pi];
        if (_donePre.has(pre)) continue;
        if (!targetMap && (processed >= 12 || (deadline && typeof deadline.timeRemaining === 'function' && deadline.timeRemaining() < 3))) {{
          hasMore = true;
          break;
        }}
        processed++;
        _donePre.add(pre);
        if (pre.getAttribute('data-testid') === 'setup-script-output' || pre.getAttribute('aria-hidden') === 'true') continue;
        const firstChild = pre.firstElementChild;
        if (firstChild && firstChild.tagName === 'DIV') {{
          if ((firstChild.classList && firstChild.classList.contains('md-code-surface')) || hasStandaloneClassPrefix(firstChild, ['rounded'])) {{
            queueWrite(pre, 'clear-bg');
            queueWrite(firstChild, 'code-card');
            continue;
          }}
        }}
        const par = pre.parentElement;
        if (isCodeWrapperDiv(par)) {{
          queueWrite(pre, 'clear-bg');
          queueWrite(par, 'code-card');
          continue;
        }}
        queueWrite(pre, 'code-card');
      }}

      // 2) Legacy user bubbles ONLY when 2.35.0 native .agy-user-bubble theme is NOT active
      const hasNativeTheme = !!(g.document.body && g.document.body.hasAttribute('data-agy-theme'));
      if (!hasNativeTheme) {{
        const pRect = pane.getBoundingClientRect();
        const bubbleCands = pane.querySelectorAll('.user-message');
        for (let bi = 0; bi < bubbleCands.length; bi++) {{
          const el = bubbleCands[bi];
          if (_doneBubble.has(el) || hasRole(el) || isInteractiveRole(el)) continue;
          _doneBubble.add(el);
          const r = el.getBoundingClientRect();
          if (r.width >= 48 && r.width <= pRect.width * 0.84 && r.height >= 28 && r.height <= 420) {{
            queueWrite(el, 'user-bubble');
          }}
        }}
      }}

      // Pure batch write phase after ALL reads
      for (let i = 0; i < writes.length; i++) {{
        const [el, role] = writes[i];
        if (el.getAttribute('data-gm-role') !== role) el.setAttribute('data-gm-role', role);
      }}
      if (hasMore) scheduleChatCards(180);
    }}

    // Micro-pass: Settings modal & Create Project dialogs (< 0.2ms, instant tab & pill switching!)
    function syncDialogsInto(targetMap) {{
      const doc = g.document;
      const dlgs = doc.querySelectorAll('[role="dialog"]');
      if (!dlgs.length) return;
      const nowMs = Date.now();
      dlgs.forEach(dlg => {{
        const dr = dlg.getBoundingClientRect();
        if (dr.width < 240 || dr.height < 140) return;
        const map = targetMap || new Map();
        let dlgSide = null;
        const nativeDlgSide = dlg.querySelector('[data-testid="settings-sidebar"]');
        const dNodes = dlg.querySelectorAll('aside, nav, div, section');
        if (nativeDlgSide) {{
          // 2.35.x native Settings sidebar is styled in 0ms pure CSS ([data-testid="settings-sidebar"] & button.bg-sidebar-secondary) -> skip 400-div geometric scan!
          dlgSide = nativeDlgSide;
          map.set(nativeDlgSide, 'dialog-sidebar');
        }} else {{
          for (let i = 0; i < dNodes.length && i < 400; i++) {{
            const el = dNodes[i];
            const r = el.getBoundingClientRect();
            if (!dlgSide && r.left <= dr.left + 28 && r.width >= 120 && r.width <= 300 && r.height >= dr.height * 0.58) {{
              dlgSide = el;
              map.set(el, 'dialog-sidebar');
              break;
            }}
          }}
        }}
        if (dlgSide && !nativeDlgSide) {{
          const dsRect = dlgSide.getBoundingClientRect();
          dlgSide.querySelectorAll('div, aside, nav, footer, section').forEach(el => {{
            if (map.has(el) || isInteractiveRole(el)) return;
            const r = el.getBoundingClientRect();
            if ((r.height > 64 || r.bottom >= dsRect.bottom - 72) && r.width >= dsRect.width * 0.65) {{
              if (getAlpha(el) > 0.12 || el.getAttribute('data-gm-role') === 'clear-bg') {{
                map.set(el, 'clear-bg');
              }}
            }}
          }});
          const dItems = dlgSide.querySelectorAll('button, a, [role="button"], div');
          const dActives = [];
          dItems.forEach(b => {{
            if (b === dlgSide || map.has(b)) return;
            const r = b.getBoundingClientRect();
            if (r.width < 80 || r.width > dsRect.width + 4 || r.height < 22 || r.height > 46) return;
            const txt = (b.textContent || '').trim();
            if (!txt || txt.length > 32) return;
            const isBtn = (b.tagName === 'BUTTON' || b.tagName === 'A' || b.getAttribute('role') === 'button');
            if (!isBtn && b.querySelector('button, a, [role="button"]')) return;
            const cls = typeof b.className === 'string' ? b.className : '';
            const a = getAlpha(b);
            const hasAria = b.getAttribute('aria-current') === 'page' || b.getAttribute('aria-selected') === 'true' || b.getAttribute('data-active') === 'true' || b.getAttribute('data-state') === 'active';
            const clsHit = cls.split(/\\s+/).some(tok => tok && !tok.includes(':') && ACTIVE_BG_TOKEN_RE.test(tok));
            const already = b.getAttribute('data-gm-role') === 'active-nav';
            const hovered = b.matches && b.matches(':hover');
            const justClicked = (clickState.dlgEl === b && (nowMs - clickState.dlgTs) < 1800);
            if (justClicked || hasAria || clsHit || already || a > 0.04) {{
              const sc = (justClicked ? 50 : 0) + (hasAria ? 35 : 0) + (clsHit ? 24 : 0) + (a > 0.04 ? (hovered ? 10 : 16) : 0) + (isBtn ? 4 : 0) + (already ? 1 : 0);
              dActives.push({{ el: b, score: sc }});
            }}
          }});
          dActives.sort((a, b) => b.score - a.score);
          if (dActives[0]) map.set(dActives[0].el, 'active-nav');
        }}
        // Restyle ALL segmented toggle pills inside dialogs (Settings toggles AND wide "本机 / 远程" bar in Create Project!)
        dlg.querySelectorAll('div, [role="radiogroup"], [role="tablist"]').forEach(tr => {{
          if (map.has(tr) || (dlgSide && dlgSide.contains(tr))) return;
          const r = tr.getBoundingClientRect();
          if (r.height < 24 || r.height > 52 || r.width < 56 || r.width > dr.width) return;
          const kids = [...tr.children];
          const btns = kids.filter(c => c.tagName === 'BUTTON' || c.tagName === 'LABEL' || c.getAttribute('role') === 'radio' || c.getAttribute('role') === 'tab' || c.getAttribute('role') === 'button');
          if (btns.length < 2 || btns.length > 4 || btns.length !== kids.length) return;
          if (!btns.every(b => b.getBoundingClientRect().height <= 46)) return;
          const cs = g.getComputedStyle(tr);
          if ((parseFloat(cs.borderRadius) || 0) < 6 && tr.getAttribute('role') !== 'radiogroup' && tr.getAttribute('role') !== 'tablist') return;
          map.set(tr, 'seg-track');
          let bestBtn = null;
          let bestSc = 0;
          for (const btn of btns) {{
            const ba = getAlpha(btn);
            const bcls = typeof btn.className === 'string' ? btn.className : '';
            const bAria = btn.getAttribute('aria-checked') === 'true' || btn.getAttribute('aria-pressed') === 'true' || btn.getAttribute('aria-selected') === 'true' || btn.getAttribute('data-state') === 'on' || btn.getAttribute('data-state') === 'checked' || btn.getAttribute('data-active') === 'true';
            const bCls = bcls.split(/\\s+/).some(tok => tok && !tok.includes(':') && ACTIVE_BG_TOKEN_RE.test(tok));
            const bAlready = btn.getAttribute('data-gm-role') === 'seg-active';
            const bClicked = (clickState.segEl === btn && (nowMs - clickState.segTs) < 1800);
            const sc = (bClicked ? 50 : 0) + (bAria ? 35 : 0) + (bCls ? 22 : 0) + (ba > 0.12 ? Math.round(ba * 20) : 0) + (bAlready ? 1 : 0);
            if (sc > bestSc) {{ bestSc = sc; bestBtn = btn; }}
          }}
          if (bestBtn && bestSc >= 4) map.set(bestBtn, 'seg-active');
        }});
        // Restyle large multi-line selected cards ("软件工程" / "知识工作") with refined translucent glass
        dlg.querySelectorAll('button, [role="radio"]').forEach(card => {{
          if (map.has(card) || (dlgSide && dlgSide.contains(card))) return;
          const r = card.getBoundingClientRect();
          if (r.height < 54 || r.width < 130) return;
          const isSel = card.getAttribute('aria-checked') === 'true' || card.getAttribute('aria-pressed') === 'true' || card.getAttribute('data-state') === 'checked' || card.getAttribute('data-state') === 'on' || card.getAttribute('data-active') === 'true';
          if (isSel) map.set(card, 'card-active');
        }});
        // Clear any opaque full-height right-content background inside the dialog so --gm-popover aurora shows cleanly
        for (let i = 0; i < dNodes.length && i < 400; i++) {{
          const el = dNodes[i];
          if (map.has(el) || isInteractiveRole(el) || (dlgSide && (el === dlgSide || dlgSide.contains(el)))) continue;
          const r = el.getBoundingClientRect();
          if (r.width >= dr.width * 0.45 && r.height >= dr.height * 0.45 && (getAlpha(el) > 0.20 || el.getAttribute('data-gm-role') === 'clear-bg')) {{
            map.set(el, 'clear-bg');
          }}
        }}
        if (!targetMap) {{
          dlg.querySelectorAll('[data-gm-role]').forEach(el => {{
            const want = map.get(el);
            if (!want) el.removeAttribute('data-gm-role');
            else if (el.getAttribute('data-gm-role') !== want) el.setAttribute('data-gm-role', want);
          }});
          map.forEach((role, el) => {{
            if (el.getAttribute('data-gm-role') !== role) el.setAttribute('data-gm-role', role);
          }});
        }}
      }});
    }}

    function tagHostElements(allowHitTest) {{
      const next = new Map();
      if (!isEnabled()) {{ syncRoles(next); return; }}

      const doc = g.document;
      const vw = g.innerWidth || 1280;
      const vh = g.innerHeight || 800;

      // 0. Anchor permanent 2.35.0 semantic landmarks FIRST in O(1) (NEVER unmount on conversation switch!)
      let sidebarEl = null;
      let rightEl = null;
      const chatPanes = [];
      const topbars = [];

      const nativeMain = doc.querySelector('[data-main-content-body]');
      if (nativeMain) {{
        next.set(nativeMain, 'chat-pane');
        chatPanes.push(nativeMain);
      }}
      const nativeSide = doc.querySelector('[data-side-panel-body]');
      if (nativeSide) {{
        rightEl = nativeSide;
        next.set(nativeSide, 'right-pane');
      }}

      const isAgy235 = !!nativeMain || !!(doc.body && doc.body.hasAttribute('data-agy-theme'));
      const structNodes = collectStructuralNodes(doc.body, isAgy235 ? 260 : 650, isAgy235 ? 18 : 24, vw);

      // 1. Identify Topbars (menu + toolbar rows), Left Sidebar, Right Pane, and fallback Center Chat Pane
      for (let i = 0; i < structNodes.length; i++) {{
        const {{ el, r }} = structNodes[i];
        if (r.top <= 68 && r.width >= vw * 0.72 && r.height >= 22 && r.height <= 64 && !next.has(el)) {{
          next.set(el, 'topbar');
          topbars.push(el);
          continue;
        }}
        if (!sidebarEl && r.left <= 8 && r.width >= 160 && r.width <= 380 && r.height >= vh * 0.58) {{
          sidebarEl = el;
          next.set(el, 'sidebar');
          continue;
        }}
        if (!rightEl && r.right >= vw - 16 && r.left >= vw * 0.50 && r.width >= 200 && r.width <= vw * 0.48 && r.height >= vh * 0.55 && r.top >= 20) {{
          rightEl = el;
          next.set(el, 'right-pane');
          continue;
        }}
        if (chatPanes.length < 1 && r.left >= 140 && r.width >= vw * 0.28 && r.height >= vh * 0.55 && r.top >= 20 && r.top <= 130) {{
          const cs = g.getComputedStyle(el);
          const rad = parseFloat(cs.borderTopLeftRadius) || 0;
          const bw = parseFloat(cs.borderTopWidth) || 0;
          if (rad >= 6 && (bw > 0 || getAlpha(el) > 0.15 || el.getAttribute('data-gm-role') === 'chat-pane')) {{
            if (!chatPanes.some(p => p.contains(el)) && el !== rightEl && el !== sidebarEl) {{
              next.set(el, 'chat-pane');
              chatPanes.push(el);
              continue;
            }}
          }}
        }}
      }}
      refs.topbars = topbars;

      // 2. Protected Interactive Cards FIRST (so clear-bg NEVER clears them!)
      // 2a. Left sidebar: hero "+ 新建对话", soft "本机" group header & ALWAYS-ON active conversation
      if (sidebarEl) syncSidebarInto(sidebarEl, next);

      // 2b. Right pane search input glass card
      if (rightEl) {{
        rightEl.querySelectorAll('input').forEach(inp => {{
          const ir = inp.getBoundingClientRect();
          if (ir.width < 120 || ir.height < 20) return;
          let wrap = inp.parentElement;
          let target = inp;
          for (let s = 0; s < 3 && wrap && wrap !== rightEl; s++) {{
            const wr = wrap.getBoundingClientRect();
            const wcs = g.getComputedStyle(wrap);
            if (wr.height <= 52 && (parseFloat(wcs.borderRadius) || 0) >= 8 && (parseFloat(wcs.borderTopWidth) || 0) > 0) {{
              target = wrap;
              break;
            }}
            wrap = wrap.parentElement;
          }}
          if (!next.has(target)) next.set(target, 'search-box');
        }});
      }}

      // 2c. Composer box & bottom-right circular Send/Voice action button (2.35.0 .surface-composer-card first!)
      const composerBoxes = [];
      const inputs = doc.querySelectorAll('textarea, [contenteditable="true"], [role="textbox"]');
      inputs.forEach(inp => {{
        const ir = inp.getBoundingClientRect();
        if (ir.width < 220 || ir.top < vh * 0.45) return;
        const nativeCard = inp.closest && inp.closest('.surface-composer-card');
        if (nativeCard) {{
          next.set(nativeCard, 'composer-box');
          composerBoxes.push(nativeCard);
          syncSendBtnInBox(nativeCard, next);
          return;
        }}
        let box = inp.parentElement;
        for (let step = 0; step < 7 && box && box !== doc.body; step++) {{
          const br = box.getBoundingClientRect();
          const cs = g.getComputedStyle(box);
          const rad = parseFloat(cs.borderRadius) || 0;
          const bw = parseFloat(cs.borderTopWidth) || 0;
          if (br.width >= 280 && br.height >= 54 && br.height <= 360 && rad >= 10 && (bw > 0 || getAlpha(box) > 0.35 || box.getAttribute('data-gm-role') === 'composer-box')) {{
            next.set(box, 'composer-box');
            composerBoxes.push(box);
            syncSendBtnInBox(box, next);
            break;
          }}
          box = box.parentElement;
        }}
      }});

      // Fallback: if chat-pane was not caught via borderRadius, derive from composerBox
      if (chatPanes.length === 0 && composerBoxes.length > 0) {{
        let cur = composerBoxes[0].parentElement;
        let best = null;
        while (cur && cur !== doc.body && cur !== doc.documentElement) {{
          const cr = cur.getBoundingClientRect();
          if (cr.width >= vw * 0.28 && cr.width <= vw * 0.96 && cr.height >= vh * 0.55 && cur !== sidebarEl && cur !== rightEl) {{
            best = cur;
          }}
          cur = cur.parentElement;
        }}
        if (best) {{
          next.set(best, 'chat-pane');
          chatPanes.push(best);
        }}
      }}

      // Cache landmarks for O(1) MutationObserver filtering & < 0.3ms micro-passes!
      refs.sb = sidebarEl;
      refs.rp = rightEl;
      refs.panes = chatPanes;
      refs.cbs = composerBoxes;

      // 2d. User bubbles, code blocks (inner-card-first!) & files-changed bar inside chat pane
      for (const pane of chatPanes) syncChatCardsInPane(pane, next);

      // 2e. Detect floating dropdown menus, topbar menus ("视图/工作区/窗口"), submenus & tooltips BEFORE clear-bg
      collectFloatingCards(next, vw, vh, null);

      // Collect protected cards so clear-bg never touches their internals (O(depth) ancestor walk instead of O(N*P) .contains!)
      const protectedSet = new Set();
      next.forEach((role, el) => {{
        if (role === 'composer-box' || role === 'search-box' || role === 'code-card' || role === 'user-bubble' || role === 'review-bar' || role === 'new-chat-btn' || role === 'active-nav' || role === 'send-btn' || role === 'group-hdr' || role === 'float-card') {{
          protectedSet.add(el);
        }}
      }});
      function insideProtected(el) {{
        let cur = el;
        for (let d = 0; d < 14 && cur && cur !== doc.body; d++, cur = cur.parentElement) {{
          if (protectedSet.has(cur)) return true;
        }}
        return false;
      }}

      function isFloatingPopupEl(el, stOpt, rOpt) {{
        try {{
          const cs = stOpt && stOpt.cs ? stOpt.cs : g.getComputedStyle(el);
          const pos = cs.position;
          const zi = parseInt(cs.zIndex, 10) || 0;
          if ((pos === 'fixed' || (pos === 'absolute' && zi >= 10)) && el.firstChild !== null) {{
            const r = rOpt || el.getBoundingClientRect();
            if (r.width <= vw * 0.65 && r.height <= vh * 0.80) return true;
          }}
        }} catch (_) {{}}
        return false;
      }}

      // 3. ZERO-MISS FAST STRUCTURAL TRANSPARENCY SWEEP
      const rootApp = doc.getElementById('root') || doc.body.firstElementChild;
      if (rootApp && rootApp !== doc.body && !next.has(rootApp)) next.set(rootApp, 'clear-bg');

      const anchorEls = [sidebarEl, rightEl, ...chatPanes, ...composerBoxes].filter(Boolean);
      for (const anchor of anchorEls) {{
        let cur = anchor.parentElement;
        while (cur && cur !== doc.body && cur !== doc.documentElement) {{
          if (!next.has(cur) && !inFloatingLayer(cur) && !insideProtected(cur)) {{
            next.set(cur, 'clear-bg');
          }}
          cur = cur.parentElement;
        }}
      }}

      const sbRect = sidebarEl ? sidebarEl.getBoundingClientRect() : null;
      const rpRect = rightEl ? rightEl.getBoundingClientRect() : null;
      const paneRects = chatPanes.map(p => [p, p.getBoundingClientRect()]);
      const cbRects = composerBoxes.map(cb => [cb, cb.getBoundingClientRect()]);

      function clearIfPainted(el, minAlpha, checkShadow, fromHitTest) {{
        if (!el || el === doc.body || el === doc.documentElement) return;
        if (next.has(el) || isInteractiveRole(el) || inFloatingLayer(el) || insideProtected(el) || isFloatingPopupEl(el)) return;
        const alreadyClear = el.getAttribute('data-gm-role') === 'clear-bg';
        const st = inspectStyle(el);
        let sh = false;
        if (checkShadow && st.cs) {{
          const bs = st.cs.boxShadow;
          sh = !!(bs && bs !== 'none');
        }}
        if (alreadyClear || st.alpha > minAlpha || st.hasGrad || sh) {{
          next.set(el, 'clear-bg');
          if (fromHitTest) hitTestCleared.add(el);
        }}
      }}

      function isMidSidebarRow(r) {{
        return r.height >= 36 && r.height <= 86 && r.top > 96 && r.bottom < vh - 56;
      }}

      for (let i = 0; i < structNodes.length; i++) {{
        const {{ el, r }} = structNodes[i];
        if (next.has(el) || isInteractiveRole(el) || inFloatingLayer(el) || insideProtected(el)) continue;

        const alreadyClear = el.getAttribute('data-gm-role') === 'clear-bg';
        const st = inspectStyle(el);
        if (isFloatingPopupEl(el, st, r)) continue;
        const alpha = st.alpha;
        const grad = st.hasGrad;

        if (r.top <= 90 && r.bottom <= 104 && r.width >= 4 && r.height >= 12) {{
          const rad = st.cs ? (parseFloat(st.cs.borderRadius) || 0) : 0;
          const txt = (el.textContent || '').trim();
          const isTopPill = rad >= 12 && r.width <= 190 && txt.length > 0;
          if (!isTopPill && (alreadyClear || grad || (!txt && alpha > 0.08) || (r.width >= 24 && alpha > 0.10))) {{
            next.set(el, 'clear-bg');
          }}
          continue;
        }}
        if (r.width >= vw * 0.70 && r.height >= 22) {{
          if (alreadyClear || alpha > 0.08 || grad) {{
            next.set(el, 'clear-bg');
          }}
          continue;
        }}
        if (r.left <= 16 && r.right <= 400 && r.width >= 100 && r.height >= 24 && !isMidSidebarRow(r)) {{
          if (alreadyClear || alpha > 0.14 || grad) {{
            next.set(el, 'clear-bg');
          }}
          continue;
        }}
        if (sidebarEl && sidebarEl.contains(el) && r.width >= sbRect.width * 0.65 && r.height >= 24 && !isMidSidebarRow(r)) {{
          if (alreadyClear || alpha > 0.14 || grad) {{
            next.set(el, 'clear-bg');
          }}
          continue;
        }}
        if (rightEl && rightEl.contains(el) && r.width >= rpRect.width * 0.65 && r.height >= 24) {{
          if (alreadyClear || alpha > 0.16 || grad) {{
            next.set(el, 'clear-bg');
          }}
          continue;
        }}
        let matchedPane = false;
        for (const [pane, pr] of paneRects) {{
          if (!pane.contains(el) || pane === el) continue;
          matchedPane = true;
          const isLargeChatWrapper = (r.width >= pr.width * 0.70 && r.height >= 100);
          const isChatHeader = (r.top <= pr.top + 68 && r.width >= pr.width * 0.65 && r.height >= 24 && r.height <= 80);
          const isComposerTray = composerBoxes.some(cb => el !== cb && el.contains(cb));
          const inComposerDockZone = cbRects.some(([, cr]) => r.bottom >= cr.top - 64 && r.top <= cr.bottom + 36 && r.width >= pr.width * 0.45);
          const isFadeMask = (grad && r.width >= pr.width * 0.45 && r.height >= 4 && r.height <= 220);
          if (isFadeMask || (inComposerDockZone && (alreadyClear || alpha > 0.03 || grad)) || (isComposerTray && (alreadyClear || alpha > 0.03 || grad)) || (isChatHeader && (alreadyClear || alpha > 0.12 || grad)) || (isLargeChatWrapper && (alreadyClear || alpha > 0.16))) {{
            next.set(el, 'clear-bg');
          }}
          break;
        }}
        if (!matchedPane && r.width >= vw * 0.24 && r.height >= vh * 0.35 && (alreadyClear || alpha > 0.22)) {{
          next.set(el, 'clear-bg');
        }}
      }}

      // 3c. Fast targeted sweep ONLY on composer dock ancestors/siblings
      for (const [cb, cr] of cbRects) {{
        let lvl = cb;
        for (let step = 0; step < 5 && lvl && lvl.parentElement && lvl.parentElement !== doc.body; step++) {{
          const par = lvl.parentElement;
          clearIfPainted(par, 0.03, true, false);
          for (let sib = par.firstElementChild; sib; sib = sib.nextElementSibling) {{
            if (sib === cb || sib.contains(cb)) continue;
            const sr = sib.getBoundingClientRect();
            if (sr.width >= cr.width * 0.42 && sr.height >= 4 && sr.height <= 250 && sr.bottom >= cr.top - 72 && sr.top <= cr.bottom + 36) {{
              clearIfPainted(sib, 0.03, true, false);
            }}
          }}
          lvl = par;
        }}
      }}

      // 3d. Surgical elementsFromPoint laser probes — ONLY on boot & window resize (ZERO runtime hit-test stalls!)
      if (allowHitTest && typeof doc.elementsFromPoint === 'function') {{
        const probePts = [
          [16, 48], [120, 48], [12, vh * 0.18], [12, vh * 0.94], [160, Math.max(40, vh - 22)],
          [vw - 14, 16], [vw - 84, 16], [vw - 14, 48], [vw - 44, 48], [vw - 72, 48], [vw - 92, 48],
        ];
        for (const [, cr] of cbRects) {{
          probePts.push(
            [cr.left + cr.width * 0.5, Math.max(80, cr.top - 10)],
            [cr.left + 24, Math.max(80, cr.top - 10)],
            [Math.max(4, cr.left - 8), Math.min(vh - 4, cr.bottom - 10)],
            [Math.min(vw - 4, cr.right + 8), Math.min(vh - 4, cr.bottom - 10)],
            [cr.left + cr.width * 0.5, Math.min(vh - 2, cr.bottom + 4)]
          );
        }}
        for (const [px, py] of probePts) {{
          if (px < 0 || py < 0 || px >= vw || py >= vh) continue;
          let stack = [];
          try {{ stack = doc.elementsFromPoint(px, py) || []; }} catch (_) {{}}
          for (const el of stack) {{
            if (!el || el === doc.body || el === doc.documentElement) continue;
            if (!STRUCT_TAGS.has(el.tagName)) continue;
            clearIfPainted(el, 0.05, true, true);
          }}
        }}
      }} else if (hitTestCleared.size > 0) {{
        // Replay cached boot/resize hit-test clears in 0.01ms with ZERO layout hit-tests!
        hitTestCleared.forEach(el => {{
          if (!el || !el.isConnected) {{ hitTestCleared.delete(el); return; }}
          if (!next.has(el) && !isInteractiveRole(el) && !inFloatingLayer(el) && !insideProtected(el) && !isFloatingPopupEl(el)) {{
            next.set(el, 'clear-bg');
          }}
        }});
      }}

      // 3e. Settings modal & dialogs
      syncDialogsInto(next);

      // Recompute title fade boundary on currently hovered row after structural/resize layout change
      if (_lastHoverRow && _lastHoverRow.isConnected) {{
        measureRowFade(_lastHoverRow, true);
      }}

      refs.hadSb = !!sidebarEl;
      refs.hadRp = !!rightEl;
      refs.lastFullTs = Date.now();
      syncRoles(next);
    }}

    function collectFloatingCards(nextMap, vw, vh, extraRoots) {{
      const doc = g.document;
      const rootApp = doc.getElementById('root');
      const candidates = new Set();

      // (a) Direct portal children of document.body (outside #root)
      for (let c = doc.body ? doc.body.firstElementChild : null; c; c = c.nextElementSibling) {{
        if (c === rootApp || c.tagName === 'SCRIPT' || c.tagName === 'STYLE' || c.tagName === 'LINK') continue;
        if (c.matches && c.matches('[role="dialog"]')) continue;
        candidates.add(c);
        const kids = c.querySelectorAll('div, [role="menu"], [role="listbox"], [role="tooltip"], [role="toolbar"]');
        for (let i = 0; i < kids.length && i < 60; i++) candidates.add(kids[i]);
      }}
      // (b) Targeted semantic popups/submenus/tooltips/toolbars & topbar dropdown menus (O(1) hashed classes!)
      doc.querySelectorAll('[role="menu"], [role="listbox"], [role="tooltip"], [role="toolbar"], [data-mention-menu], [data-popover-popup], [data-select-popup], .agy-overlay, .agy-fastpick, .agy-toast, .agy-selection-pill, .compact-tooltip, .animate-overview-panel, [data-testid="context-menu-popup"], [data-testid="context-menu-submenu-popup"], [data-testid="side-question-panel"], [data-testid="voice-dock"], [data-testid="webview-download-drawer"], [data-radix-popper-content-wrapper] div, [data-floating-ui-portal] div, [data-side], [data-gm-role="topbar"] .absolute, [data-gm-role="topbar"] .fixed, [data-gm-role="topbar"] [data-state="open"], header .absolute, header .fixed').forEach(el => {{
        candidates.add(el);
      }});
      // (c) Newly mounted DOM nodes (instantly catches text-selection pills & submenus!)
      if (extraRoots) {{
        for (const node of extraRoots) {{
          if (!node || node.nodeType !== 1) continue;
          candidates.add(node);
          if (node.querySelectorAll) {{
            const sub = node.querySelectorAll('div, [role="menu"], [role="listbox"], [role="tooltip"], [role="toolbar"]');
            for (let i = 0; i < sub.length && i < 24; i++) candidates.add(sub[i]);
          }}
        }}
      }}

      const taggedBoxes = [];
      const floatWrites = [];
      candidates.forEach(el => {{
        if (!el || el === doc.body || el === rootApp) return;
        if (nextMap && nextMap.has(el)) return;
        if (el.closest && el.closest('[role="dialog"]')) return;
        if (el.tagName === 'BUTTON' || el.tagName === 'A' || el.tagName === 'INPUT') return;
        const elRole = el.getAttribute && el.getAttribute('role');
        if (elRole === 'menuitem' || elRole === 'option' || elRole === 'button' || elRole === 'separator') return;
        const r = el.getBoundingClientRect();
        if (r.width < 32 || r.width > Math.min(920, vw * 0.85) || r.height < 18 || r.height > Math.min(560, vh * 0.80)) return;
        const st = inspectStyle(el);
        if (!st.cs) return;
        const rad = parseFloat(st.cs.borderRadius) || 0;
        if (rad < 4) return;
        const pos = st.cs.position;
        const zi = parseInt(st.cs.zIndex, 10) || 0;
        const inPortal = !rootApp || !rootApp.contains(el);
        const isSemanticPop = el.matches && el.matches('[role="menu"], [role="listbox"], [role="tooltip"], [role="toolbar"], [data-mention-menu], [data-popover-popup], [data-select-popup], .agy-overlay, .agy-fastpick, .agy-toast, .agy-selection-pill, .compact-tooltip, .animate-overview-panel, [data-testid="context-menu-popup"], [data-testid="context-menu-submenu-popup"], [data-testid="side-question-panel"], [data-testid="voice-dock"], [data-testid="webview-download-drawer"], [data-side]');
        if (!inPortal && !isSemanticPop && pos !== 'fixed' && !(pos === 'absolute' && zi >= 10)) return;
        const txt = (el.textContent || '').trim();
        const already = el.getAttribute('data-gm-role') === 'float-card';
        if (txt.length >= 1 && (st.alpha > 0.30 || already || isSemanticPop)) {{
          const sameBox = taggedBoxes.some(([tc, tr]) =>
            (tc.contains(el) || el.contains(tc)) &&
            Math.abs(tr.left - r.left) < 18 &&
            Math.abs(tr.top - r.top) < 18 &&
            Math.abs(tr.width - r.width) < 24
          );
          if (sameBox) return;
          taggedBoxes.push([el, r]);
          if (nextMap) nextMap.set(el, 'float-card');
          else floatWrites.push(el);
        }}
      }});
      for (let i = 0; i < floatWrites.length; i++) {{
        if (floatWrites[i].getAttribute('data-gm-role') !== 'float-card') {{
          floatWrites[i].setAttribute('data-gm-role', 'float-card');
        }}
      }}
    }}

    // Transparent native Windows titleBarOverlay (min/max/close buttons) via Electron IPC!
    let _origIpcInvoke = null;
    try {{
      if (typeof electron_1 !== 'undefined' && electron_1 && electron_1.ipcRenderer && typeof electron_1.ipcRenderer.invoke === 'function') {{
        _origIpcInvoke = electron_1.ipcRenderer.invoke.bind(electron_1.ipcRenderer);
        try {{
          electron_1.ipcRenderer.invoke = function(channel, ...args) {{
            if (channel === 'window:set-title-bar-overlay' && isEnabled() && args[0] && typeof args[0] === 'object') {{
              const m = detectHostMode();
              return _origIpcInvoke(channel, {{
                ...args[0],
                color: '#00000000',
                symbolColor: m === 'light' ? '#232948' : '#eef2ff',
              }});
            }}
            return _origIpcInvoke(channel, ...args);
          }};
        }} catch (_) {{}}
      }}
    }} catch (_) {{}}

    let _lastOverlayMode = null;
    function syncTitleBarOverlay(mode, force) {{
      if (!_origIpcInvoke || !isEnabled()) return;
      if (!force && mode === _lastOverlayMode) return;
      _lastOverlayMode = mode;
      try {{
        _origIpcInvoke('window:set-title-bar-overlay', {{
          color: '#00000000',
          symbolColor: mode === 'light' ? '#232948' : '#eef2ff',
        }}).catch(() => {{}});
      }} catch (_) {{}}
    }}

    const runIdle = (fn, timeoutMs) => {{
      if (typeof g.requestIdleCallback === 'function') {{
        g.requestIdleCallback((dl) => {{ try {{ fn(dl); }} catch (_) {{}} }}, {{ timeout: timeoutMs || 600 }});
      }} else {{
        g.setTimeout(() => {{ try {{ fn(null); }} catch (_) {{}} }}, 16);
      }}
    }};

    // Zero-jank micro-pass schedulers (rAF-coalesced & idle-throttled — ZERO synchronous layout inside MutationObserver!)
    let _lastHoverRow = null;
    let fullTimer = null;
    let fullWantHitTest = false;
    function scheduleFullTag(allowHitTest, delayMs) {{
      if (allowHitTest) fullWantHitTest = true;
      if (fullTimer || (g.document && g.document.hidden)) return;
      fullTimer = g.setTimeout(() => {{
        fullTimer = null;
        if (g.document && g.document.hidden) return;
        const doHit = fullWantHitTest;
        fullWantHitTest = false;
        if (doHit) {{
          try {{ tagHostElements(true); }} catch (_) {{}}
        }} else {{
          runIdle(() => tagHostElements(false), 500);
        }}
      }}, delayMs || 800);
    }}

    let popRaf = 0;
    let popFollowTimer = null;
    const pendingPopNodes = new Set();
    function schedulePopups(addedNodes) {{
      if (!isEnabled() || (g.document && g.document.hidden)) return;
      if (addedNodes) {{
        for (const n of addedNodes) {{
          if (pendingPopNodes.size < 32 && n && n.nodeType === 1) pendingPopNodes.add(n);
        }}
      }}
      if (!popRaf) {{
        popRaf = g.requestAnimationFrame(() => {{
          popRaf = 0;
          const batch = pendingPopNodes.size ? [...pendingPopNodes] : null;
          pendingPopNodes.clear();
          try {{ collectFloatingCards(null, g.innerWidth || 1280, g.innerHeight || 800, batch); }} catch (_) {{}}
          if (popFollowTimer) g.clearTimeout(popFollowTimer);
          popFollowTimer = g.setTimeout(() => {{
            popFollowTimer = null;
            try {{ collectFloatingCards(null, g.innerWidth || 1280, g.innerHeight || 800, batch); }} catch (_) {{}}
          }}, 55);
        }});
      }}
    }}

    let dlgRaf = 0;
    let dlgFollowTimer = null;
    function scheduleDialogs(immediate) {{
      if (!isEnabled() || (g.document && g.document.hidden)) return;
      if (!dlgRaf) {{
        dlgRaf = g.requestAnimationFrame(() => {{
          dlgRaf = 0;
          try {{ syncDialogsInto(null); }} catch (_) {{}}
        }});
      }}
      if (immediate) {{
        if (dlgFollowTimer) g.clearTimeout(dlgFollowTimer);
        dlgFollowTimer = g.setTimeout(() => {{
          dlgFollowTimer = null;
          try {{ syncDialogsInto(null); }} catch (_) {{}}
        }}, 55);
      }}
    }}

    let sbTimer = null;
    let sbRaf = 0;
    let sbFollowTimer = null;
    function scheduleSidebar(immediate) {{
      if (!isEnabled() || (g.document && g.document.hidden)) return;
      if (!refs.sb || !refs.sb.isConnected) {{ scheduleFullTag(false, 400); return; }}
      if (immediate) {{
        if (sbTimer) {{ g.clearTimeout(sbTimer); sbTimer = null; }}
        if (!sbRaf) {{
          sbRaf = g.requestAnimationFrame(() => {{
            sbRaf = 0;
            try {{ syncSidebarInto(refs.sb, null); }} catch (_) {{}}
          }});
        }}
        if (sbFollowTimer) g.clearTimeout(sbFollowTimer);
        sbFollowTimer = g.setTimeout(() => {{
          sbFollowTimer = null;
          try {{
            if (refs.sb && refs.sb.isConnected) syncSidebarInto(refs.sb, null);
            const hasLivePane = !!(refs.panes[0] && refs.panes[0].isConnected) || !!g.document.querySelector('[data-main-content-body]');
            if (!hasLivePane) {{
              scheduleFullTag(false, 450);
            }}
          }} catch (_) {{}}
        }}, 120);
        return;
      }}
      if (sbTimer) return;
      sbTimer = g.setTimeout(() => {{
        sbTimer = null;
        if (g.document && g.document.hidden) return;
        try {{ if (refs.sb && refs.sb.isConnected) syncSidebarInto(refs.sb, null); }} catch (_) {{}}
      }}, 420);
    }}

    let chatCardTimer = null;
    function scheduleChatCards(delayMs) {{
      if (!isEnabled() || chatCardTimer || (g.document && g.document.hidden)) return;
      chatCardTimer = g.setTimeout(() => {{
        chatCardTimer = null;
        if (g.document && g.document.hidden) return;
        runIdle((dl) => {{
          const panes = refs.panes.length ? refs.panes : [g.document.querySelector('[data-main-content-body]')].filter(Boolean);
          for (const pane of panes) {{
            if (pane && pane.isConnected) syncChatCardsInPane(pane, null, dl);
          }}
          for (const cb of refs.cbs) {{
            if (cb && cb.isConnected) syncSendBtnInBox(cb, null);
          }}
        }}, 700);
      }}, delayMs || 450);
    }}

    function isLikelyPopupNode(n) {{
      if (!n || n.nodeType !== 1) return false;
      const r = n.getAttribute && n.getAttribute('role');
      if (r === 'menu' || r === 'listbox' || r === 'tooltip' || r === 'toolbar' || r === 'dialog') return true;
      const tid = n.getAttribute && n.getAttribute('data-testid');
      if (tid === 'context-menu-popup' || tid === 'context-menu-submenu-popup' || tid === 'side-question-panel' || tid === 'voice-dock' || tid === 'webview-download-drawer') return true;
      return n.hasAttribute('data-mention-menu') || n.hasAttribute('data-popover-popup') || n.hasAttribute('data-select-popup') || n.hasAttribute('data-radix-popper-content-wrapper') || n.hasAttribute('data-floating-ui-portal') || n.hasAttribute('data-side') || (n.classList && (n.classList.contains('agy-overlay') || n.classList.contains('agy-fastpick') || n.classList.contains('agy-toast') || n.classList.contains('agy-selection-pill') || n.classList.contains('compact-tooltip') || n.classList.contains('animate-overview-panel')));
    }}

    function ensureSvgDefs() {{
      const doc = g.document;
      if (!doc || !doc.body || doc.getElementById(SVG_DEFS_ID)) return;
      const NS = 'http://www.w3.org/2000/svg';
      const svg = doc.createElementNS(NS, 'svg');
      svg.id = SVG_DEFS_ID;
      svg.setAttribute('aria-hidden', 'true');
      svg.setAttribute('focusable', 'false');
      svg.setAttribute('style', 'position:fixed;width:0;height:0;overflow:hidden;pointer-events:none;');
      const defs = doc.createElementNS(NS, 'defs');
      const lg = doc.createElementNS(NS, 'linearGradient');
      lg.id = 'gm-ctx-arc-grad';
      lg.setAttribute('gradientUnits', 'userSpaceOnUse');
      lg.setAttribute('x1', '14');
      lg.setAttribute('y1', '4');
      lg.setAttribute('x2', '2');
      lg.setAttribute('y2', '12');
      const stops = [
        ['0%', 'var(--gm-ctx-g1)'],
        ['26%', 'var(--gm-ctx-g2)'],
        ['52%', 'var(--gm-ctx-g3)'],
        ['76%', 'var(--gm-ctx-g4)'],
        ['100%', 'var(--gm-ctx-g5)'],
      ];
      for (let i = 0; i < stops.length; i++) {{
        const s = doc.createElementNS(NS, 'stop');
        s.setAttribute('offset', stops[i][0]);
        s.setAttribute('style', 'stop-color:' + stops[i][1]);
        lg.appendChild(s);
      }}
      defs.appendChild(lg);
      svg.appendChild(defs);
      doc.body.appendChild(svg);
    }}

    let _lastAppliedMode = null;
    function applyTheme() {{
      const root = g.document.documentElement;
      if (!root) return;
      let st = g.document.getElementById(STYLE_ID);
      if (!isEnabled()) {{
        root.removeAttribute('data-gm-host-theme');
        if (st) st.remove();
        const sd = g.document.getElementById(SVG_DEFS_ID);
        if (sd) sd.remove();
        syncRoles(new Map());
        _lastAppliedMode = null;
        return;
      }}
      const mode = detectHostMode();
      if (root.getAttribute('data-gm-host-theme') !== mode) {{
        root.setAttribute('data-gm-host-theme', mode);
      }}
      if (!st) {{
        st = g.document.createElement('style');
        st.id = STYLE_ID;
        st.setAttribute('data-version', META.version);
        st.textContent = CSS_TEXT;
        (g.document.head || root).appendChild(st);
      }}
      ensureSvgDefs();
      if (mode !== _lastAppliedMode) {{
        _lastAppliedMode = mode;
        syncTitleBarOverlay(mode, false);
        scheduleFullTag(false, 400);
      }}
    }}

    function start() {{
      applyTheme();
      g.setTimeout(() => {{ try {{ ensureSvgDefs(); syncTitleBarOverlay(detectHostMode(), true); tagHostElements(true); }} catch (_) {{}} }}, 320);
      g.setTimeout(() => {{ try {{ syncTitleBarOverlay(detectHostMode(), true); tagHostElements(false); }} catch (_) {{}} }}, 1400);
      const root = g.document.documentElement;
      if (root && typeof g.MutationObserver === 'function') {{
        new g.MutationObserver(() => applyTheme()).observe(root, {{
          attributes: true,
          attributeFilter: ['style', 'class', 'data-theme'],
        }});
      }}
      if (g.document.body && typeof g.MutationObserver === 'function') {{
        new g.MutationObserver((muts) => {{
          if (!isEnabled() || (g.document && g.document.hidden)) return;
          const popAdded = [];
          let needDialogs = false;
          let needSidebar = false;
          let needChatCards = false;
          let needFull = false;
          const body = g.document.body;
          const rootApp = g.document.getElementById('root') || body.firstElementChild;
          const sb = refs.sb && refs.sb.isConnected ? refs.sb : null;
          const rp = refs.rp && refs.rp.isConnected ? refs.rp : null;
          let panes = refs.panes.filter(p => p && p.isConnected);
          if (!panes.length) {{
            const nm = g.document.querySelector('[data-main-content-body]');
            if (nm) {{ refs.panes = [nm]; panes = [nm]; }}
          }}
          const cbs = refs.cbs.filter(cb => cb && cb.isConnected);
          const topbars = refs.topbars.filter(tb => tb && tb.isConnected);
          const nowTs = Date.now();

          // O(1) burst short-circuit: when React swaps a whole conversation inside main pane (>25 mutations),
          // NEVER loop 2,000 MutationRecords synchronously — defer lightweight idle <pre> pass and exit immediately!
          if (muts.length > 25 && panes.length > 0) {{
            const firstTgt = muts[0] && muts[0].target;
            if (firstTgt && firstTgt !== body && panes.some(p => p.contains(firstTgt))) {{
              scheduleChatCards(420);
              return;
            }}
          }}

          let needMenuSync = false;
          const maxMuts = Math.min(muts.length, 80);
          for (let i = 0; i < maxMuts; i++) {{
            const m = muts[i];
            const tgt = m.target;
            if (_hasOpenRowMenu && tgt === body && m.removedNodes && m.removedNodes.length) {{
              needMenuSync = true;
            }}
            const nodes = m.addedNodes;
            if (!nodes || !nodes.length) continue;

            // (1) Direct body portals (dropdowns, submenus, tooltips, modals)
            if (tgt === body) {{
              if (_hasOpenRowMenu) needMenuSync = true;
              for (let j = 0; j < nodes.length && popAdded.length < 16; j++) {{
                const n = nodes[j];
                if (n.nodeType !== 1) continue;
                popAdded.push(n);
                if ((n.matches && n.matches('[role="dialog"]')) || (n.querySelector && n.querySelector('[role="dialog"]'))) {{
                  needDialogs = true;
                }}
              }}
              continue;
            }}

            // (2) Inside chat pane -> IGNORE streamed text tokens & conversation mount storms!
            if (panes.some(p => p.contains(tgt))) {{
              for (let j = 0; j < nodes.length && j < 16; j++) {{
                const n = nodes[j];
                if (n.nodeType !== 1) continue;
                const tag = n.tagName;
                if (tag === 'SPAN' || tag === 'P' || tag === 'LI' || tag === 'CODE' || tag === 'STRONG' || tag === 'EM' || tag === 'A' || tag === 'BR' || tag === 'SVG') continue;
                if (isLikelyPopupNode(n)) {{
                  if (popAdded.length < 16) popAdded.push(n);
                  continue;
                }}
                if (tag === 'PRE' || tag === 'DIV' || tag === 'ARTICLE' || tag === 'SECTION') {{
                  needChatCards = true;
                }}
              }}
              continue;
            }}

            // (3) Inside composer box -> "/" / "@" typeahead menu mounted
            if (cbs.some(cb => cb.contains(tgt))) {{
              for (let j = 0; j < nodes.length && popAdded.length < 16; j++) {{
                const n = nodes[j];
                if (isLikelyPopupNode(n)) popAdded.push(n);
              }}
              continue;
            }}

            // (4) Inside left sidebar -> ZERO scheduling during streaming/status dots on 2.35.x!
            if (sb && sb.contains(tgt)) {{
              if (refs.isNative235) {{
                for (let j = 0; j < nodes.length && j < 8; j++) {{
                  const n = nodes[j];
                  if (n.nodeType === 1 && n.tagName === 'BUTTON' && !(n.closest && n.closest('.agy-sidebar-row'))) {{
                    needSidebar = true;
                    break;
                  }}
                }}
              }} else if (!refs.activeNavEl || !refs.activeNavEl.isConnected) {{
                needSidebar = true;
              }}
              continue;
            }}

            // (5) Inside an open dialog -> instant rAF dialog sync + nested select popups
            if (tgt && tgt.closest && tgt.closest('[role="dialog"]')) {{
              needDialogs = true;
              for (let j = 0; j < nodes.length && popAdded.length < 16; j++) {{
                if (isLikelyPopupNode(nodes[j])) popAdded.push(nodes[j]);
              }}
              continue;
            }}

            // (6) Inside topbar -> topbar menus ("视图/工作区/窗口")
            if (topbars.some(tb => tb.contains(tgt))) {{
              for (let j = 0; j < nodes.length && popAdded.length < 16; j++) {{
                if (nodes[j].nodeType === 1) popAdded.push(nodes[j]);
              }}
              continue;
            }}

            // (7) Right pane updates don't need global scans
            if (rp && rp.contains(tgt)) continue;

            // (8) External portals outside #root OR top-level shell toggles (NEVER synchronous elementsFromPoint!)
            if (rootApp && !rootApp.contains(tgt)) {{
              for (let j = 0; j < nodes.length && popAdded.length < 16; j++) {{
                const n = nodes[j];
                if (n.nodeType !== 1) continue;
                popAdded.push(n);
                if ((n.matches && n.matches('[role="dialog"]')) || (n.querySelector && n.querySelector('[role="dialog"]'))) {{
                  needDialogs = true;
                }}
              }}
            }} else {{
              for (let j = 0; j < nodes.length && popAdded.length < 16; j++) {{
                if (isLikelyPopupNode(nodes[j])) popAdded.push(nodes[j]);
              }}
              const isShellToggle = (tgt === rootApp || (tgt && tgt.parentElement === rootApp) || !panes.length || (refs.hadSb && !sb) || (refs.hadRp && !rp));
              if (isShellToggle && (!refs.lastFullTs || (nowTs - refs.lastFullTs) > 2200)) {{
                needFull = true;
              }}
            }}
          }}

          if (popAdded.length > 0) schedulePopups(popAdded);
          if (needDialogs) scheduleDialogs(false);
          if (needSidebar) scheduleSidebar(false);
          if (needChatCards) scheduleChatCards(450);
          if (needMenuSync) g.requestAnimationFrame(() => {{ try {{ syncOpenRowMenus(); }} catch (_) {{}} }});
          if (needFull) scheduleFullTag(false, 1100);
        }}).observe(g.document.body, {{
          childList: true,
          subtree: true,
        }});
      }}
      // O(1) rAF-coalesced hover tracker for sidebar & history rows (ZERO synchronous forced reflow while swiping!)
      g.document.addEventListener('pointerover', (ev) => {{
        try {{
          if (!isEnabled()) return;
          const row = ev.target && ev.target.closest ? ev.target.closest('.agy-sidebar-row, [data-testid="conversation-row-history"]') : null;
          if (!row || row === _lastHoverRow) return;
          _lastHoverRow = row;
          const actEl = row.querySelector('.agy-row-actions');
          if (actEl && actEl.getAttribute('data-flow-actions') === 'true') {{
            if (row.getAttribute('data-gm-flow-actions') !== '1') row.setAttribute('data-gm-flow-actions', '1');
            return;
          }}
          if (row.hasAttribute('data-gm-flow-actions')) row.removeAttribute('data-gm-flow-actions');
          scheduleRowFade(row);
        }} catch (_) {{}}
      }}, {{ passive: true, capture: true }});
      g.document.addEventListener('keydown', (ev) => {{
        if (_hasOpenRowMenu && ev.key === 'Escape') {{
          g.requestAnimationFrame(() => {{ try {{ syncOpenRowMenus(); }} catch (_) {{}} }});
        }}
      }}, {{ passive: true }});
      let resizeTimer = null;
      g.addEventListener('resize', () => {{
        if (resizeTimer) g.clearTimeout(resizeTimer);
        resizeTimer = g.setTimeout(() => {{
          resizeTimer = null;
          try {{ tagHostElements(true); }} catch (_) {{}}
        }}, 250);
      }}, {{ passive: true }});
      g.addEventListener('mouseup', () => {{
        if (!isEnabled()) return;
        const sel = g.getSelection ? String(g.getSelection() || '').trim() : '';
        if (sel.length > 0) schedulePopups(null);
      }}, {{ passive: true }});
      g.addEventListener('click', (ev) => {{
        try {{
          const t = ev.target && ev.target.closest ? ev.target.closest('button, a, [role="button"], [role="radio"], [role="tab"]') : null;
          if (_hasOpenRowMenu || (t && t.closest('.agy-row-actions'))) {{
            g.requestAnimationFrame(() => {{ try {{ syncOpenRowMenus(); }} catch (_) {{}} }});
            g.setTimeout(() => {{ try {{ syncOpenRowMenus(); }} catch (_) {{}} }}, 65);
          }}
          if (!t) return;
          if (t.closest('[data-gm-role="dialog-sidebar"]')) {{
            clickState.dlgEl = t;
            clickState.dlgTs = Date.now();
            scheduleDialogs(true);
            return;
          }}
          if (t.closest('[data-gm-role="seg-track"]') || t.closest('[role="radiogroup"]')) {{
            clickState.segEl = t;
            clickState.segTs = Date.now();
            scheduleDialogs(true);
            return;
          }}
          if (t.closest('[role="dialog"]')) {{
            scheduleDialogs(true);
            return;
          }}
          // 2.35.0 conversation switch (.agy-sidebar-row): 0ms pure CSS [data-selected="true"] handles highlight -> ZERO click-frame JS!
          if (t.closest('.agy-sidebar-row')) {{
            return;
          }}
          if (t.closest('[data-gm-role="sidebar"]')) {{
            scheduleSidebar(true);
            return;
          }}
          if (t.closest('[data-gm-role="topbar"]')) {{
            schedulePopups(null);
          }}
        }} catch (_) {{}}
      }}, {{ passive: true, capture: true }});
      g.addEventListener('focus', () => syncTitleBarOverlay(detectHostMode(), true), {{ passive: true }});
      g.document.addEventListener('visibilitychange', () => {{
        if (!g.document.hidden && isEnabled() && !refs.isNative235) scheduleSidebar(false);
      }}, {{ passive: true }});
      if (g.matchMedia) {{
        try {{ g.matchMedia('(prefers-color-scheme: dark)').addEventListener('change', applyTheme); }} catch (_) {{}}
      }}
    }}

    if (g.document.readyState === 'loading') {{
      g.document.addEventListener('DOMContentLoaded', start);
    }} else {{
      start();
    }}
    g.addEventListener('load', applyTheme);
  }} catch (_) {{}}
}})();
{END_MARKER}
"""


def strip_existing_injection(preload_text: str) -> str:
    # Greedy match from START_MARKER to the final END_MARKER so an accidental
    # END_MARKER literal inside legacy custom CSS cannot leave a dangling tail.
    pattern = re.compile(
        r"\r?\n?" + re.escape(START_MARKER) + r".*" + re.escape(END_MARKER) + r"\r?\n?",
        re.DOTALL,
    )
    return pattern.sub("", preload_text)


def verify_js_syntax(js_text: str) -> None:
    with tempfile.NamedTemporaryFile("w", suffix=".js", encoding="utf-8", delete=False) as tf:
        tf.write(js_text)
        tmp_path = tf.name
    try:
        res = subprocess.run(
            ["node", "--check", tmp_path],
            capture_output=True,
            text=True,
            timeout=15,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        if res.returncode != 0:
            raise RuntimeError(f"Injected preload.js failed node --check:\n{res.stderr}")
    finally:
        try:
            os.unlink(tmp_path)
        except OSError:
            pass


def get_asar_app_version(asar_path: Path) -> str:
    try:
        pkg = json.loads(extract_entry(asar_path, "package.json").decode("utf-8", "replace"))
        return str(pkg.get("version") or "unknown")
    except Exception:
        return "unknown"


def get_host_backup_info(asar_path: Path = ASAR_PATH) -> dict:
    info = {
        "exists": BACKUP_ASAR.exists() and BACKUP_ASAR_META.exists(),
        "backup_version": "unknown",
        "live_version": get_asar_app_version(asar_path) if asar_path.exists() else "missing",
        "version_matches": True,
        "backup_has_localization": False,
        "live_has_localization": False,
    }
    try:
        if BACKUP_ASAR_META.exists():
            meta = json.loads(BACKUP_ASAR_META.read_text(encoding="utf-8"))
            info["backup_version"] = meta.get("app_version") or get_asar_app_version(BACKUP_ASAR)
        elif BACKUP_ASAR.exists():
            info["backup_version"] = get_asar_app_version(BACKUP_ASAR)
        if BACKUP_ASAR.exists():
            bak_preload = extract_entry(BACKUP_ASAR, "dist/preload.js").decode("utf-8", "replace")
            info["backup_has_localization"] = len(strip_existing_injection(bak_preload)) > 100_000
        if asar_path.exists():
            live_preload = extract_entry(asar_path, "dist/preload.js").decode("utf-8", "replace")
            info["live_has_localization"] = len(strip_existing_injection(live_preload)) > 100_000
        if info["backup_version"] not in ("unknown", "missing") and info["live_version"] not in ("unknown", "missing"):
            info["version_matches"] = info["backup_version"] == info["live_version"]
    except Exception:
        pass
    return info


def _prune_host_asar_archives(keep: int = HOST_ARCHIVE_RETENTION_CAP) -> list[str]:
    """Keep the newest `keep` archived app.asar.pre_gemini_theme.<ver>.bak files (never touching the active .bak)."""
    parent = BACKUP_ASAR.parent
    if keep < 1 or not parent.exists():
        return []
    archives = [
        p for p in parent.glob("app.asar.pre_gemini_theme.*.bak")
        if p.is_file() and p.name != BACKUP_ASAR.name
    ]
    if len(archives) <= keep:
        return []
    archives.sort(key=lambda p: (p.stat().st_mtime_ns, p.name), reverse=True)
    removed: list[str] = []
    prefix = "app.asar.pre_gemini_theme."
    suffix = ".bak"
    for old_bak in archives[keep:]:
        ver_tag = old_bak.name[len(prefix) : -len(suffix)]
        try:
            old_bak.unlink()
        except OSError:
            pass
        old_meta = parent / f"host_asar_backup_meta.{ver_tag}.json"
        if old_meta.exists():
            try:
                old_meta.unlink()
            except OSError:
                pass
        removed.append(old_bak.name)
    return removed


def ensure_host_backup(asar_path: Path = ASAR_PATH) -> dict:
    cur_ver = get_asar_app_version(asar_path)
    preload_txt = extract_entry(asar_path, "dist/preload.js").decode("utf-8", "replace")
    is_live_injected = START_MARKER in preload_txt

    if BACKUP_ASAR.exists() and BACKUP_ASAR_META.exists():
        meta = json.loads(BACKUP_ASAR_META.read_text(encoding="utf-8"))
        bak_ver = meta.get("app_version") or get_asar_app_version(BACKUP_ASAR)
        # If Antigravity updated to a new version (clean live app.asar != backed-up version),
        # archive the older version's backup and capture a fresh pre-theme backup for the new version!
        if bak_ver != cur_ver and not is_live_injected:
            safe_ver = re.sub(r"[^0-9A-Za-z._-]", "_", bak_ver)
            arch_asar = BACKUP_ASAR.parent / f"app.asar.pre_gemini_theme.{safe_ver}.bak"
            arch_meta = BACKUP_ASAR.parent / f"host_asar_backup_meta.{safe_ver}.json"
            if not arch_asar.exists():
                atomic_copy(BACKUP_ASAR, arch_asar)
                atomic_copy(BACKUP_ASAR_META, arch_meta)
                _prune_host_asar_archives()
            atomic_copy(asar_path, BACKUP_ASAR)
            meta = {
                "created_at": datetime.now().isoformat(timespec="seconds"),
                "app_version": cur_ver,
                "archived_previous_version": bak_ver,
                "source": str(asar_path),
                "size": BACKUP_ASAR.stat().st_size,
                "sha256": sha256_file(BACKUP_ASAR),
                "preload_sha256": sha256_bytes(preload_txt.encode("utf-8")),
            }
            atomic_write_text(BACKUP_ASAR_META, json.dumps(meta, indent=2, ensure_ascii=False) + "\n", encoding="utf-8", newline="\n")
            return meta
        if "app_version" not in meta:
            meta["app_version"] = bak_ver
            atomic_write_text(BACKUP_ASAR_META, json.dumps(meta, indent=2, ensure_ascii=False) + "\n", encoding="utf-8", newline="\n")
        return meta

    if is_live_injected:
        raise RuntimeError("app.asar already contains Gemini host theme injection and no pre-injection backup exists!")

    BACKUP_ASAR.parent.mkdir(parents=True, exist_ok=True)
    atomic_copy(asar_path, BACKUP_ASAR)
    meta = {
        "created_at": datetime.now().isoformat(timespec="seconds"),
        "app_version": cur_ver,
        "source": str(asar_path),
        "size": BACKUP_ASAR.stat().st_size,
        "sha256": sha256_file(BACKUP_ASAR),
        "preload_sha256": sha256_bytes(preload_txt.encode("utf-8")),
    }
    atomic_write_text(BACKUP_ASAR_META, json.dumps(meta, indent=2, ensure_ascii=False) + "\n", encoding="utf-8", newline="\n")
    return meta


def verify_host_backup() -> tuple[bool, str]:
    if not BACKUP_ASAR.exists() or not BACKUP_ASAR_META.exists():
        return False, "尚未创建主程序注入前备份（首次注入时将自动创建）"
    try:
        meta = json.loads(BACKUP_ASAR_META.read_text(encoding="utf-8"))
        actual = sha256_file(BACKUP_ASAR)
        if actual != meta.get("sha256"):
            return False, "主程序备份 SHA-256 校验不匹配！"
        bver = meta.get("app_version") or get_asar_app_version(BACKUP_ASAR)
        return True, f"完整无损（AGY {bver} · {meta.get('size', 0) / (1024 * 1024):.2f} MB，SHA-256 通过，备份时间 {meta.get('created_at')}）"
    except Exception as e:
        return False, f"备份校验异常: {e}"


def inspect_host_status(asar_path: Path = ASAR_PATH) -> dict:
    b_ok, b_msg = verify_host_backup()
    if not asar_path.exists():
        return {
            "state": "missing",
            "detail": f"未找到 {asar_path}",
            "injected": False,
            "version": None,
            "theme": None,
            "intensity": None,
            "has_localization_patch": False,
            "asar_path": str(asar_path),
            "asar_size": 0,
            "backup_ok": b_ok,
            "backup_msg": b_msg,
        }

    try:
        preload_txt = extract_entry(asar_path, "dist/preload.js").decode("utf-8", "replace")
        asar_size = asar_path.stat().st_size
    except Exception as e:
        return {
            "state": "error",
            "detail": f"读取主程序 app.asar 异常（不影响 Swarm 独立操作）：{e}",
            "injected": False,
            "version": None,
            "theme": None,
            "intensity": None,
            "has_localization_patch": False,
            "asar_path": str(asar_path),
            "asar_size": 0,
            "backup_ok": b_ok,
            "backup_msg": b_msg,
        }

    injected = START_MARKER in preload_txt and END_MARKER in preload_txt
    intensity = None
    ver = None
    if injected:
        tail = preload_txt[preload_txt.find(START_MARKER):]
        m = re.search(r'"intensity"\s*:\s*"(subtle|standard|vivid)"', tail)
        intensity = m.group(1) if m else "standard"
        tm = re.search(r'"theme"\s*:\s*"(aurora|prism)"', tail)
        theme = tm.group(1) if tm else "aurora"
        vm = re.search(r'"version"\s*:\s*"([^"]+)"', tail)
        ver = vm.group(1) if vm else "V1"
    else:
        theme = None
    has_l10n = len(strip_existing_injection(preload_txt)) > 100_000
    t_label = THEME_NAMES.get(theme, theme) if theme else ""
    return {
        "state": "injected" if injected else "clean",
        "injected": injected,
        "version": ver,
        "theme": theme,
        "intensity": intensity,
        "has_localization_patch": has_l10n,
        "asar_path": str(asar_path),
        "asar_size": asar_size,
        "backup_ok": b_ok,
        "backup_msg": b_msg,
        "detail": (
            f"已注入 Gemini {t_label}主题（{ver} · 浓度：{intensity}，兼容汉化补丁）"
            if injected
            else f"未注入渐变（当前保持{'带汉化补丁的 ' if has_l10n else ''}原始主界面）"
        ),
    }


def is_antigravity_running() -> bool:
    if sys.platform == "win32":
        try:
            from ctypes import wintypes

            TH32CS_SNAPPROCESS = 0x00000002
            INVALID_HANDLE_VALUE = ctypes.c_void_p(-1).value

            class PROCESSENTRY32W(ctypes.Structure):
                _fields_ = [
                    ("dwSize", wintypes.DWORD),
                    ("cntUsage", wintypes.DWORD),
                    ("th32ProcessID", wintypes.DWORD),
                    ("th32DefaultHeapID", ctypes.POINTER(wintypes.ULONG)),
                    ("th32ModuleID", wintypes.DWORD),
                    ("cntThreads", wintypes.DWORD),
                    ("th32ParentProcessID", wintypes.DWORD),
                    ("pcPriClassBase", wintypes.LONG),
                    ("dwFlags", wintypes.DWORD),
                    ("szExeFile", wintypes.WCHAR * 260),
                ]

            k32 = ctypes.windll.kernel32
            k32.CreateToolhelp32Snapshot.argtypes = [wintypes.DWORD, wintypes.DWORD]
            k32.CreateToolhelp32Snapshot.restype = wintypes.HANDLE
            k32.Process32FirstW.argtypes = [wintypes.HANDLE, ctypes.POINTER(PROCESSENTRY32W)]
            k32.Process32FirstW.restype = wintypes.BOOL
            k32.Process32NextW.argtypes = [wintypes.HANDLE, ctypes.POINTER(PROCESSENTRY32W)]
            k32.Process32NextW.restype = wintypes.BOOL
            k32.CloseHandle.argtypes = [wintypes.HANDLE]
            k32.CloseHandle.restype = wintypes.BOOL

            snap = k32.CreateToolhelp32Snapshot(TH32CS_SNAPPROCESS, 0)
            if not snap or snap == INVALID_HANDLE_VALUE:
                return True  # fail-safe: assume running so we use the safe restart script
            try:
                pe = PROCESSENTRY32W()
                pe.dwSize = ctypes.sizeof(pe)
                if not k32.Process32FirstW(snap, ctypes.byref(pe)):
                    return True  # fail-safe
                while True:
                    if pe.szExeFile.lower() == "antigravity.exe":
                        return True
                    if not k32.Process32NextW(snap, ctypes.byref(pe)):
                        break
                return False
            finally:
                k32.CloseHandle(snap)
        except Exception:
            return True  # fail-safe: never overwrite a potentially locked app.asar in-place
    try:
        r = subprocess.run(["pgrep", "-if", "antigravity"], capture_output=True, timeout=5)
        return r.returncode == 0
    except Exception:
        return True


def export_all_theme_css(intensity: str = "standard") -> None:
    THEMES_DIR.mkdir(parents=True, exist_ok=True)
    atomic_write_text(HOST_GRADIENT_CSS, build_host_gradient_css(intensity, "aurora"), encoding="utf-8", newline="\n")
    atomic_write_text(HOST_PRISM_CSS, build_host_gradient_css(intensity, "prism"), encoding="utf-8", newline="\n")


def stage_injected_asar(intensity: str = "standard", src_asar: Path = ASAR_PATH, out_asar: Path = STAGED_ASAR, use_custom_css: bool = False, theme: str = "aurora") -> dict:
    tkey = theme if theme in THEME_PALETTES else "aurora"
    target_css = HOST_PRISM_CSS if tkey == "prism" else HOST_GRADIENT_CSS
    if use_custom_css:
        if not target_css.exists():
            raise FileNotFoundError(f"未找到自定义主题 CSS 文件：{target_css}")
        css_text = target_css.read_text(encoding="utf-8")
    else:
        css_text = build_host_gradient_css(intensity, tkey)
        # Only update the default CSS reference on disk for real staging runs (never during --self-test),
        # and only touch the active theme file so custom edits to the other theme remain intact.
        if out_asar.resolve() == STAGED_ASAR.resolve():
            THEMES_DIR.mkdir(parents=True, exist_ok=True)
            atomic_write_text(target_css, css_text, encoding="utf-8", newline="\n")

    raw_preload = extract_entry(src_asar, "dist/preload.js").decode("utf-8")
    clean_preload = strip_existing_injection(raw_preload)
    snippet = build_preload_snippet(css_text, intensity, tkey)
    new_preload = clean_preload.rstrip("\r\n") + "\n" + snippet

    verify_js_syntax(new_preload)
    info = write_asar_with_replacement(src_asar, out_asar, "dist/preload.js", new_preload.encode("utf-8"))
    info["theme"] = tkey
    info["intensity"] = intensity
    info["version"] = VERSION_TAG
    info["staged_path"] = str(out_asar)
    return info


def stage_clean_asar(src_asar: Path = ASAR_PATH, out_asar: Path = STAGED_ASAR) -> dict:
    raw_preload = extract_entry(src_asar, "dist/preload.js").decode("utf-8")
    clean_preload = strip_existing_injection(raw_preload)
    verify_js_syntax(clean_preload)
    info = write_asar_with_replacement(src_asar, out_asar, "dist/preload.js", clean_preload.encode("utf-8"))
    info["staged_path"] = str(out_asar)
    return info


def _normalize_hex_color(value: str | None) -> str | None:
    if not value:
        return None
    s = value.strip()
    if not s.startswith("#"):
        s = "#" + s
    if not re.fullmatch(r"#[0-9A-Fa-f]{6}", s):
        raise ValueError(f"无效的十六进制颜色值：{value!r}（需要 #RRGGBB 格式，例如 #66CCFF）")
    return s.upper()


def inspect_agy_accent_status(
    config_path: Path = AGY_CONFIG_JSON,
    backup_path: Path = BACKUP_ACCENT_JSON,
) -> dict:
    """Inspect current Antigravity ~/.gemini/config/config.json custom theme seeds & backup status."""
    out = {
        "config_exists": config_path.is_file(),
        "config_path": str(config_path),
        "backup_exists": backup_path.is_file(),
        "dark_primary": None,
        "light_primary": None,
        "dark_seeds": None,
        "light_seeds": None,
    }
    if not config_path.is_file():
        return out
    try:
        cfg = json.loads(config_path.read_text(encoding="utf-8"))
        us = cfg.get("userSettings") if isinstance(cfg, dict) else None
        if isinstance(us, dict):
            d_seeds = us.get("customThemeSeedsDark")
            l_seeds = us.get("customThemeSeedsLight")
            if isinstance(d_seeds, dict):
                out["dark_seeds"] = d_seeds
                out["dark_primary"] = d_seeds.get("primary")
            if isinstance(l_seeds, dict):
                out["light_seeds"] = l_seeds
                out["light_primary"] = l_seeds.get("primary")
    except Exception:
        pass
    return out


def sync_agy_accent_config(
    theme: str = "prism",
    accent_override: str | None = None,
    log=print,
    config_path: Path = AGY_CONFIG_JSON,
    backup_path: Path = BACKUP_ACCENT_JSON,
) -> dict:
    """
    One-click sync of recommended Appearance seeds (primary #66CCFF for Prism, plus matching bg/fg)
    into ~/.gemini/config/config.json -> userSettings.customThemeSeedsLight / customThemeSeedsDark.
    Creates an idempotent pre-change backup before modifying and preserves all other config keys untouched.
    """
    tkey = theme if theme in AGY_APPEARANCE_SEEDS else "prism"
    custom_accent = _normalize_hex_color(accent_override)
    seeds_def = copy.deepcopy(AGY_APPEARANCE_SEEDS[tkey])
    if custom_accent:
        seeds_def["dark"]["primary"] = custom_accent
        seeds_def["light"]["primary"] = custom_accent

    if config_path.is_file():
        try:
            cfg = json.loads(config_path.read_text(encoding="utf-8"))
            if not isinstance(cfg, dict):
                raise RuntimeError("config.json 根节点不是 JSON 对象")
        except Exception as exc:
            raise RuntimeError(f"无法解析 {config_path}，已中止强调色同步以免损坏原配置：{exc}") from exc
    else:
        cfg = {}

    us = cfg.get("userSettings")
    if us is None:
        us = {}
        cfg["userSettings"] = us
    elif not isinstance(us, dict):
        raise RuntimeError(f"{config_path} 的 userSettings 字段格式异常，已中止同步")

    backup_created = False
    if not backup_path.exists():
        backup_payload = {
            "created_at": datetime.now().isoformat(timespec="seconds"),
            "config_path": str(config_path),
            "had_dark": "customThemeSeedsDark" in us,
            "had_light": "customThemeSeedsLight" in us,
            "customThemeSeedsDark": copy.deepcopy(us.get("customThemeSeedsDark")),
            "customThemeSeedsLight": copy.deepcopy(us.get("customThemeSeedsLight")),
        }
        atomic_write_text(
            backup_path,
            json.dumps(backup_payload, indent=2, ensure_ascii=False) + "\n",
            encoding="utf-8",
            newline="\n",
        )
        backup_created = True

    for key, target_seeds in (
        ("customThemeSeedsDark", seeds_def["dark"]),
        ("customThemeSeedsLight", seeds_def["light"]),
    ):
        cur = dict(us.get(key)) if isinstance(us.get(key), dict) else {}
        cur["background"] = target_seeds["background"]
        cur["foregroundOverride"] = target_seeds["foregroundOverride"]
        cur["primary"] = target_seeds["primary"]
        us[key] = cur

    atomic_write_text(
        config_path,
        json.dumps(cfg, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
        newline="\n",
    )
    p_dark = seeds_def["dark"]["primary"]
    p_light = seeds_def["light"]["primary"]
    log(
        f"[强调色同步] 已将「{THEME_NAMES.get(tkey, tkey)}」官方外观色板一键写入 {config_path.name}"
        f"（深色强调色 {p_dark} · 浅色强调色 {p_light}，原配置已备份可无损还原）。"
    )
    return {
        "synced": True,
        "theme": tkey,
        "primary_dark": p_dark,
        "primary_light": p_light,
        "backup_created": backup_created,
        "config_path": str(config_path),
    }


def restore_agy_accent_config(
    log=print,
    config_path: Path = AGY_CONFIG_JSON,
    backup_path: Path = BACKUP_ACCENT_JSON,
) -> dict:
    """Restore ~/.gemini/config/config.json customThemeSeeds* from backup/agy_accent_backup.json."""
    if not backup_path.is_file():
        return {"restored": False, "reason": "no_backup"}
    if not config_path.is_file():
        return {"restored": False, "reason": "no_config"}

    bak = json.loads(backup_path.read_text(encoding="utf-8"))
    cfg = json.loads(config_path.read_text(encoding="utf-8"))
    if not isinstance(cfg, dict):
        raise RuntimeError(f"{config_path} 根节点格式异常，无法还原强调色配置")
    us = cfg.get("userSettings")
    if not isinstance(us, dict):
        us = {}
        cfg["userSettings"] = us

    for key, had_key in (("customThemeSeedsDark", "had_dark"), ("customThemeSeedsLight", "had_light")):
        if bak.get(had_key):
            us[key] = copy.deepcopy(bak.get(key))
        else:
            us.pop(key, None)

    atomic_write_text(
        config_path,
        json.dumps(cfg, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
        newline="\n",
    )
    try:
        backup_path.unlink()
    except OSError:
        pass
    log(f"[强调色还原] 已从备份无损恢复 {config_path.name} 中的原始外观色板设置。")
    return {"restored": True, "config_path": str(config_path)}


def write_restart_apply_script(staged_file: Path, mode_label: str) -> Path:
    STAGING_DIR.mkdir(parents=True, exist_ok=True)
    safe_label = re.sub(r'[&|<>^%"!\r\n]+', " ", str(mode_label)).strip() or "Gemini Host Theme"
    # Use classic goto retry loop (no delayed expansion issues with '!' in paths)
    bat_content = f"""@echo off
setlocal enableextensions
chcp 65001 >nul
echo [Gemini Theme V31] Preparing to apply: {safe_label}
echo [Gemini Theme V31] Closing Antigravity cleanly...
taskkill /IM Antigravity.exe /T /F >nul 2>&1
timeout /t 2 /nobreak >nul

set "SRC={staged_file}"
set "DST={ASAR_PATH}"
set "TMP={ASAR_PATH}.tmp"

if not exist "%SRC%" (
    echo [ERROR] Staged ASAR not found: %SRC%
    pause
    exit /b 1
)

echo [Gemini Theme V31] Updating app.asar atomically...
set /a ATTEMPT=0
:retry_replace
set /a ATTEMPT+=1
copy /Y "%SRC%" "%TMP%" >nul
if errorlevel 1 goto wait_retry
move /Y "%TMP%" "%DST%" >nul
if not errorlevel 1 goto replace_ok
:wait_retry
if exist "%TMP%" del /F /Q "%TMP%" >nul 2>&1
if %ATTEMPT% GEQ 10 (
    echo [ERROR] Failed to replace app.asar after %ATTEMPT% attempts. Please close all Antigravity windows and retry.
    pause
    exit /b 1
)
echo [RETRY %ATTEMPT%/10] File still busy, waiting 1s...
timeout /t 1 /nobreak >nul
goto retry_replace

:replace_ok
echo [Gemini Theme V31] Done! Relaunching Antigravity...
start "" "{ANTIGRAVITY_EXE}"
timeout /t 2 /nobreak >nul
exit /b 0
"""
    atomic_write_text(RESTART_BAT, bat_content, encoding="utf-8", newline="\r\n")
    return RESTART_BAT


def apply_host_gradient(
    intensity: str = "standard",
    allow_restart_script: bool = True,
    log=print,
    theme: str = "aurora",
    sync_accent: bool = True,
    accent_override: str | None = None,
) -> dict:
    tkey = theme if theme in THEME_PALETTES else "aurora"
    tname = THEME_NAMES.get(tkey, tkey)
    app_ver = get_asar_app_version(ASAR_PATH)
    log(f"[全屏渐变 V31 零卡顿极速版 · AGY {app_ver}] 正在准备「{tname} · {intensity}」AGY 2.43.0 全组件 + #66CCFF 强调色联动 + 零接缝透明渐隐...")
    meta = ensure_host_backup(ASAR_PATH)
    log(f"[主程序备份] AGY {meta.get('app_version', app_ver)} 注入前安全备份已锁定（SHA-256: {meta['sha256'][:12]}...）。")

    accent_res = None
    if sync_accent:
        accent_res = sync_agy_accent_config(theme=tkey, accent_override=accent_override, log=log)

    info = stage_injected_asar(intensity=intensity, src_asar=ASAR_PATH, out_asar=STAGED_ASAR, theme=tkey)
    log(f"[打包验真] 新 app.asar (V31 · {tkey}) 已验证通过（{info['packed_files']} 项，preload.js 语法与 SHA-256 完整度均通过）。")

    if not is_antigravity_running():
        atomic_copy(STAGED_ASAR, ASAR_PATH)
        log("[完成] 检测到 Antigravity 未运行，已原子完成原地 V31 注入！")
        return {"applied_immediately": True, "restart_bat": None, "accent_sync": accent_res, **info}

    bat = write_restart_apply_script(STAGED_ASAR, f"Gemini Host {tkey.title()} Theme V31 ({intensity})")
    log(f"[等待重启替换] Antigravity 正在运行，已生成一键无缝重启替换脚本：{bat}")
    return {"applied_immediately": False, "restart_bat": str(bat), "accent_sync": accent_res, **info}


def remove_host_gradient(
    use_full_backup: bool = False,
    log=print,
    allow_version_mismatch: bool = False,
    restore_accent: bool = True,
) -> dict:
    if use_full_backup:
        ok, msg = verify_host_backup()
        if not ok:
            raise RuntimeError(f"主程序备份校验未通过，无法整包还原：{msg}")
        binfo = get_host_backup_info(ASAR_PATH)
        if not binfo["version_matches"] and not allow_version_mismatch:
            raise RuntimeError(
                f"备份版本（AGY {binfo['backup_version']}）与当前主程序版本（AGY {binfo['live_version']}）不一致，"
                "拒绝整包覆盖以免破坏启动；请改用「无损移除渐变」或先确认版本一致。"
            )
        STAGING_DIR.mkdir(parents=True, exist_ok=True)
        atomic_copy(BACKUP_ASAR, STAGED_ASAR)
        label = "Restore Pre-Gemini Backup"
        log(f"[整包还原] 已准备从注入前完整备份恢复 app.asar（AGY {binfo['backup_version']}，100% 字节级一致）。")
    else:
        info = stage_clean_asar(src_asar=ASAR_PATH, out_asar=STAGED_ASAR)
        label = "Strip Gemini Host Gradient (Keep Localization)"
        log(f"[无损剥离] 已仅剥离 Gemini 渐变块并保留你的汉化补丁（校验通过，共 {info['packed_files']} 项）。")

    accent_res = restore_agy_accent_config(log=log) if restore_accent else None

    if not is_antigravity_running():
        atomic_copy(STAGED_ASAR, ASAR_PATH)
        log("[完成] Antigravity 未运行，已原子完成原地主界面渐变卸载！")
        return {"applied_immediately": True, "restart_bat": None, "accent_restore": accent_res}

    bat = write_restart_apply_script(STAGED_ASAR, label)
    log(f"[等待重启还原] Antigravity 正在运行，已生成一键无缝重启还原脚本：{bat}")
    return {"applied_immediately": False, "restart_bat": str(bat), "accent_restore": accent_res}


def run_sandbox_self_test() -> None:
    css_before = {
        p: (p.stat().st_mtime_ns, sha256_file(p))
        for p in (HOST_GRADIENT_CSS, HOST_PRISM_CSS)
        if p.exists()
    }
    with tempfile.TemporaryDirectory() as td:
        td_path = Path(td)
        orig_copy = td_path / "orig.asar"
        inj_asar = td_path / "injected.asar"
        clean_asar = td_path / "cleaned.asar"
        shutil.copy2(ASAR_PATH, orig_copy)

        orig_preload = extract_entry(orig_copy, "dist/preload.js").decode("utf-8")
        orig_clean_preload = strip_existing_injection(orig_preload)

        inj_info = stage_injected_asar(intensity="standard", src_asar=orig_copy, out_asar=inj_asar)
        st = inspect_host_status(inj_asar)
        assert st["injected"] is True and st["intensity"] == "standard" and st["version"] == VERSION_TAG, f"Unexpected status: {st}"

        # Unit-test getColorAlpha & colorToRgba parsers on CSS Color 4 formats via Node
        inj_preload = extract_entry(inj_asar, "dist/preload.js").decode("utf-8")
        m_fn = re.search(r"function getColorAlpha\(str\)\s*\{.*?\n    \}", inj_preload, re.DOTALL)
        m_rgb = re.search(r"let _cCtx = null;\s*\n\s*function colorToRgba\(str\)\s*\{.*?\n    \}", inj_preload, re.DOTALL)
        assert m_fn and m_rgb, "Color helper functions not found in injected preload!"
        node_test = td_path / "test_color.js"
        node_test.write_text(
            "const g = {};\n"
            + m_fn.group(0)
            + "\n"
            + m_rgb.group(0)
            + "\n"
            + """
const assert = require('assert');
assert.strictEqual(getColorAlpha('rgba(0, 0, 0, 0)'), 0);
assert.strictEqual(getColorAlpha('transparent'), 0);
assert.strictEqual(getColorAlpha('rgb(46, 49, 68)'), 1);
assert.strictEqual(getColorAlpha('rgba(46, 49, 68, 0.5)'), 0.5);
assert.strictEqual(getColorAlpha('oklch(0.305 0.028 276.4)'), 1);
assert.strictEqual(getColorAlpha('oklch(0.305 0.028 276.4 / 0)'), 0);
assert.strictEqual(getColorAlpha('oklch(0.305 0.028 276.4 / 0.12)'), 0.12);
assert.strictEqual(getColorAlpha('oklab(0.31 -0.01 -0.04 / 20%)'), 0.2);
assert.strictEqual(getColorAlpha('color(srgb 0.18 0.19 0.27)'), 1);
assert.strictEqual(getColorAlpha('color(srgb 0.18 0.19 0.27 / 50%)'), 0.5);
assert.deepStrictEqual(colorToRgba('rgb(255 255 255 / 50%)'), [255, 255, 255, 0.5]);
assert.deepStrictEqual(colorToRgba('rgba(10, 20, 30, 0.25)'), [10, 20, 30, 0.25]);
assert.deepStrictEqual(colorToRgba('rgb(10, 20, 30)'), [10, 20, 30, 1]);
console.log('[OK] getColorAlpha + colorToRgba passed all 13 CSS Color 4 assertions');
""",
            encoding="utf-8",
        )
        res = subprocess.run(
            ["node", str(node_test)],
            capture_output=True,
            text=True,
            timeout=15,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        if res.returncode != 0:
            raise RuntimeError(f"getColorAlpha/colorToRgba unit test failed:\n{res.stderr}\n{res.stdout}")
        print(res.stdout.strip(), flush=True)

        # Verify END_MARKER inside custom CSS cannot break strip_existing_injection
        tricky_snippet = build_preload_snippet(f"/* test {END_MARKER} */\nbody {{}}", "standard", "aurora")
        stripped_tricky = strip_existing_injection("const base = 1;\n" + tricky_snippet)
        assert stripped_tricky.strip() == "const base = 1;", f"END_MARKER guard failed: {stripped_tricky!r}"

        inj_asar2 = td_path / "injected2.asar"
        stage_injected_asar(intensity="vivid", src_asar=inj_asar, out_asar=inj_asar2, theme="prism")
        st2 = inspect_host_status(inj_asar2)
        assert st2["theme"] == "prism" and st2["intensity"] == "vivid", f"Prism status mismatch: {st2}"
        p2 = extract_entry(inj_asar2, "dist/preload.js").decode("utf-8")
        assert p2.count(START_MARKER) == 1 and p2.count(END_MARKER) == 1, "Idempotency failed!"
        assert 'button[data-project-card=\\"true\\"]' in p2 and '[data-testid=\\"project-header\\"]' in p2, "Missing V17 project card selectors!"
        assert "[data-mention-menu]" in p2 and ".agy-overlay" in p2 and "[data-popover-popup]" in p2 and "--gm-pop-shadow" in p2, "Missing V18 crisp opaque floating menu selectors!"
        for v19_tok in (
            "--shell-canvas",
            "--onyx-frame",
            "--home-glow",
            ".surface-composer-card",
            ".agy-user-bubble",
            ".agy-send-button",
            ".agy-fastpick",
            ".agy-toast",
            ".agy-selection-pill",
            ".agy-scroll-bottom",
            ".agy-sidebar-raised",
            ".agy-aux-tab",
            "inline-permission-card",
            "side-question-panel",
            "voice-dock",
            "custom-window-controls",
            "data-has-browser-hole",
        ):
            assert v19_tok in p2, f"Missing V19 2.35.0 token: {v19_tok}"

        # V20 performance regression guards: ensure zero universal [class*=] CSS scans & zero full-chat [class*="border"] scans!
        p2_gm = p2[p2.find(START_MARKER):]
        for forbidden_perf_bug in (
            'from-background"]',
            'via-background"]',
            'to-background"]',
            "querySelectorAll('[class*=\"border\"]')",
            "scheduleFullTag(!panes.length",
        ):
            assert forbidden_perf_bug not in p2_gm, f"Performance regression found in V20 snippet: {forbidden_perf_bug}"
        for v20_tok in (
            "isNative235",
            "refs.isNative235",
            "nativeDlgSide",
            "scheduleRowFade",
            "const maxMuts = Math.min(muts.length, 80)",
            "deadline.timeRemaining",
            "new-conversation-button",
            "settings-sidebar",
            "data-peek-surface",
            ".surface-opaque",
            "live-docked",
            ".agy-takeover-frame",
            ".agy-field",
            ".agy-select-trigger",
            ".agy-shortcut-keycap",
            "--nux-focus-ring",
            # V22 AGY 2.36.0 tokens
            ".agy-floating-composer-pill",
            ".agy-floating-composer-expanded",
            ".agy-floating-composer-shelf-wrap",
            "data-cards-overlay",
            "overview-panel-overview-card",
            "[data-chat-mention-menu]",
            "feed-card",
            "feed-details",
            "feed-reply",
            "chat-credential-card",
            "session-ref-card",
            "agent-remote-session-search",
            "scroll-to-bottom-unread-badge",
            # V23 Markdown code-card false-positive guards
            ":not([data-markdown-root])",
            ".md-code-surface",
            "hasStandaloneClassPrefix",
            "isCodeWrapperDiv",
            # V24 AGY 2.38.0 tokens
            ":not(.agy-teammate-bubble)",
            r'[data-pill-rail=\"true\"]::before',
            "data-gm-flow-actions",
            "data-flow-actions",
            "archived-chat-banner",
            "computer-confirmation-card",
            "computer-stop-all-notice",
            # V25 Context Window & Model Quota crystal gauge tokens
            "context-usage-indicator",
            "context-usage-panel",
            "model-quota-panel",
            "quota-progress-circle",
            "--gm-ctx-sys",
            "--gm-ctx-conv",
            "--gm-quota-ok",
            "gm-ctx-arc-grad",
            "ensureSvgDefs",
            "[data-autoscroll-overlay-host] ~ div.absolute.bottom-0.z-10.pointer-events-none",
            "right-cluster-fade",
            "autoscroll-viewport",
            # V26 AGY 2.39.0 new components
            "computer-live-pane",
            "computer-live-window-strip",
            "computer-live-window-tab",
            "fork-banner-deleted-parent",
            "read-only-conversation-notice",
            "select-plan-card",
            "new-team-agents-pill",
            # V27 AGY 2.40.0 new banner
            "preview-slow-guard-banner",
            # V28 AGY 2.41.1 new banner & offline card
            "file-viewer-reconnecting-banner",
            "customizations-offline-state",
            # V29 AGY 2.42.0 bubble-ring fix, top-fade guard & new components
            "autoscroll-top-fade",
            "agy-user-bubble-tinted",
            "computer-browser-use-prompt",
            "media-zoom-controls",
            "media-modal-side-panel",
            "chat-automation-card",
            "agy-stop-and-send-button",
            # V30 AGY 2.43.0 split-send capsule, holiday card, media players & running action bar
            "agy-split-send",
            "holiday-hat-card",
            "auto-locale-butter-bar",
            "inline-audio-player",
            "inline-video-player",
            "running-action-bar",
            "running-subagent-group",
            # V31 #66CCFF primary accent token built-in
            "--primary: #66CCFF",
            "--primary-foreground:",
        ):
            assert v20_tok in p2_gm, f"Missing V31 optimization/2.43.0 token: {v20_tok}"

        # Sandbox round-trip test for config.json #66CCFF accent sync & lossless restore (never touches live config!)
        fake_cfg = td_path / "config.json"
        fake_bak = td_path / "accent_backup.json"
        orig_cfg_obj = {
            "plugins": {"keep_me": True},
            "sidecars": {"keep_sidecar": 42},
            "userSettings": {
                "themeMode": "THEME_MODE_LIGHT",
                "customThemeSeedsLight": {"background": "#FFFFFF", "primary": "#112233"},
            },
        }
        fake_cfg.write_text(json.dumps(orig_cfg_obj, indent=2), encoding="utf-8")
        sres = sync_agy_accent_config(theme="prism", log=lambda *_: None, config_path=fake_cfg, backup_path=fake_bak)
        assert sres["synced"] and sres["primary_light"] == "#66CCFF" and sres["primary_dark"] == "#66CCFF"
        after_sync = json.loads(fake_cfg.read_text(encoding="utf-8"))
        assert after_sync["plugins"] == {"keep_me": True} and after_sync["sidecars"] == {"keep_sidecar": 42}
        assert after_sync["userSettings"]["themeMode"] == "THEME_MODE_LIGHT"
        assert after_sync["userSettings"]["customThemeSeedsLight"]["primary"] == "#66CCFF"
        assert after_sync["userSettings"]["customThemeSeedsDark"]["primary"] == "#66CCFF"
        rres = restore_agy_accent_config(log=lambda *_: None, config_path=fake_cfg, backup_path=fake_bak)
        assert rres["restored"] and not fake_bak.exists()
        after_restore = json.loads(fake_cfg.read_text(encoding="utf-8"))
        assert after_restore == orig_cfg_obj, f"Accent config restore mismatch: {after_restore}"

        stage_clean_asar(src_asar=inj_asar2, out_asar=clean_asar)
        restored_preload = extract_entry(clean_asar, "dist/preload.js").decode("utf-8")
        assert restored_preload.rstrip("\r\n") == orig_clean_preload.rstrip("\r\n"), "Clean strip mismatch!"

        # Verify --self-test did NOT touch real themes/*.css files on disk
        for p, (old_mtime, old_sha) in css_before.items():
            assert p.stat().st_mtime_ns == old_mtime and sha256_file(p) == old_sha, f"Sandbox self-test modified {p}!"

        app_ver = get_asar_app_version(orig_copy)
        print(
            f"[SELF-TEST V31 PASS] AGY {app_ver} Full Polish + #66CCFF Accent Sync + Zero-Seam Mask + Zero-Jank ALL PASSED!\n"
            f"  Version: {st['version']}, Packed files: {inj_info['packed_files']}\n"
            f"  Prism round-trip verified: theme={st2['theme']}, intensity={st2['intensity']}\n"
            f"  Config.json #66CCFF sync + lossless restore verified!\n"
            f"  Localization preserved: {st['has_localization_patch']}\n"
            f"  Restored preload matches original clean preload!",
            flush=True,
        )


def main():
    _configure_stdio_utf8()
    parser = argparse.ArgumentParser(description="Antigravity 2.43.0 真·全屏清透极光/虹彩星猫主题安全注入器 V31（零卡顿极速版）")
    parser.add_argument("--status", action="store_true", help="查看主程序 app.asar 注入与备份状态")
    parser.add_argument("--self-test", action="store_true", help="在临时沙盒副本上做无损往返自测")
    parser.add_argument("--theme", choices=["aurora", "prism"], default="prism", help="主题配色：prism（虹彩星猫 #66CCFF）或 aurora（星云极光蓝粉紫）")
    parser.add_argument("--stage-inject", choices=["subtle", "standard", "vivid"], help="只预构建并校验注入后的 app.asar")
    parser.add_argument("--apply", choices=["subtle", "standard", "vivid"], help="执行主界面渐变注入（默认同步推荐强调色到 AGY 设置）")
    parser.add_argument("--sync-accent", action="store_true", help="仅一键同步主题推荐强调色（Prism 为 #66CCFF）到 ~/.gemini/config/config.json")
    parser.add_argument("--no-sync-accent", action="store_true", help="注入主界面时不修改 ~/.gemini/config/config.json 的强调色")
    parser.add_argument("--restore-accent", action="store_true", help="从备份还原 ~/.gemini/config/config.json 中的原始强调色设置")
    parser.add_argument("--accent", help="自定义覆盖强调色（#RRGGBB，例如 #66CCFF）")
    parser.add_argument("--remove", action="store_true", help="无损剥离主界面渐变注入（保留汉化补丁并还原强调色）")
    parser.add_argument("--restore-backup", action="store_true", help="从注入前完整备份还原 app.asar")
    args = parser.parse_args()

    if args.status:
        st = inspect_host_status()
        st["accent_config"] = inspect_agy_accent_status()
        print(json.dumps(st, indent=2, ensure_ascii=False))
        return
    if args.self_test:
        run_sandbox_self_test()
        return
    if args.sync_accent:
        print(json.dumps(sync_agy_accent_config(theme=args.theme, accent_override=args.accent), indent=2, ensure_ascii=False))
        return
    if args.restore_accent:
        print(json.dumps(restore_agy_accent_config(), indent=2, ensure_ascii=False))
        return
    if args.stage_inject:
        ensure_host_backup(ASAR_PATH)
        print(json.dumps(stage_injected_asar(args.stage_inject, theme=args.theme), indent=2, ensure_ascii=False))
        return
    if args.apply:
        print(
            json.dumps(
                apply_host_gradient(
                    args.apply,
                    theme=args.theme,
                    sync_accent=not args.no_sync_accent,
                    accent_override=args.accent,
                ),
                indent=2,
                ensure_ascii=False,
            )
        )
        return
    if args.remove:
        print(json.dumps(remove_host_gradient(use_full_backup=False, restore_accent=not args.no_sync_accent), indent=2, ensure_ascii=False))
        return
    if args.restore_backup:
        print(json.dumps(remove_host_gradient(use_full_backup=True, restore_accent=not args.no_sync_accent), indent=2, ensure_ascii=False))
        return
    parser.print_help()


if __name__ == "__main__":
    main()
