"""Canonical single-source-of-truth palette tokens for Gemini Swarm Skin & Host Theme.

Shared by:
- `patch_hive.py` (Swarm Board `hive.css` custom properties & `hive.js` SVG gradients)
- `host_theme_injector.py` (Antigravity Host Workbench `THEME_PALETTES` & `THEME_LABELS`)

Exports:
    DEFAULT_PALETTE: str ("prism")
    PALETTE_KEYS: tuple[str, ...] (("aurora", "prism"))
    THEME_NAMES: dict[str, str]
    THEME_LABELS: dict[str, str]      # alias of THEME_NAMES
    THEME_PALETTES: dict[str, dict]   # Host workbench common + subtle/standard/vivid presets
    SWARM_PALETTES: dict[str, dict]   # Swarm Board dark/light CSS vars + SVG gradient stops
    normalize_palette(name, default=DEFAULT_PALETTE) -> str
    format_css_vars(tokens, indent="  ") -> str
    build_swarm_palette_css() -> str
"""

from __future__ import annotations

DEFAULT_PALETTE = "prism"
PALETTE_KEYS = ("aurora", "prism")

THEME_NAMES = {
    "aurora": "星云极光（深邃蓝粉紫）",
    "prism": "虹彩星猫（天蓝白缎×粉金虹尾）",
}
THEME_LABELS = THEME_NAMES

# Canonical host workbench palettes (imported by host_theme_injector.py).
THEME_PALETTES = {
    "aurora": {
        "title": "Gemini Aurora (Nebula Dark & Pastel Sky Light)",
        "common": {
            "d_base_bg": "#131636",
            "d_popover": "linear-gradient(135deg, rgba(18, 26, 58, 0.98), rgba(44, 18, 60, 0.98))",
            "d_dlg_side": "linear-gradient(180deg, rgba(16, 24, 56, 0.72), rgba(38, 16, 54, 0.72))",
            "d_grp_hdr": "linear-gradient(135deg, rgba(96, 152, 255, 0.20), rgba(160, 114, 244, 0.15) 50%, rgba(222, 108, 212, 0.18))",
            "d_seg_track": "rgba(16, 22, 52, 0.72)",
            "d_row_act": "linear-gradient(135deg, rgba(34, 40, 92, 0.96), rgba(78, 32, 96, 0.96))",
            "d_row_act_fg": "#eef3ff",
            "d_row_act_hv": "linear-gradient(135deg, rgba(116, 184, 255, 0.28), rgba(236, 140, 226, 0.26))",
            "d_soft_hv": "linear-gradient(135deg, rgba(92, 158, 255, 0.15), rgba(236, 114, 216, 0.14))",
            "d_bar": "linear-gradient(90deg, #74B8FF 0%, #B89AF8 50%, #EC8CE2 100%)",
            "d_bar_v": "linear-gradient(180deg, #74B8FF 0%, #B89AF8 50%, #EC8CE2 100%)",
            "d_ring": "0 0 0 1px rgba(168, 202, 255, 0.54), 0 6px 26px rgba(114, 96, 236, 0.26)",
            "d_pill_fg": "#f8faff",
            "d_sel_bg": "rgba(148, 146, 255, 0.36)",
            "d_scroll": "linear-gradient(180deg, rgba(116, 184, 255, 0.46), rgba(236, 140, 226, 0.46))",
            "d_bg": "#141830",
            "d_primary": "#85A8F8",
            "d_primary_fg": "#121630",
            "d_card": "rgba(16, 22, 48, 0.34)",
            "d_pop_hex": "#1B2042",
            "d_sec": "rgba(96, 122, 212, 0.20)",
            "d_muted": "rgba(82, 102, 182, 0.16)",
            "d_fg": "#f2f5ff",
            "d_card_soft": "linear-gradient(135deg, rgba(24, 34, 72, 0.58), rgba(52, 24, 68, 0.54))",
            "d_bubble_satin": "linear-gradient(135deg, #1E2C5E 0%, #2C2258 52%, #3E1F52 100%)",
            "d_comp_satin": "linear-gradient(135deg, #151E42 0%, #1F1B44 52%, #2E1944 100%)",
            "d_home_glow": "rgba(138, 124, 255, 0.20)",
            "d_ctx_head_bg": "rgba(116, 184, 255, 0.08)",
            "d_ctx_track": "rgba(116, 184, 255, 0.16)",
            "d_ctx_sys": "linear-gradient(90deg, #6EAFFF 0%, #9E92FF 100%)",
            "d_ctx_conv": "linear-gradient(90deg, #BE8AF8 0%, #EC8CE2 100%)",
            "d_ctx_sys_dot": "#74B8FF",
            "d_ctx_sys_glow": "rgba(116, 184, 255, 0.24)",
            "d_ctx_conv_dot": "#EC8CE2",
            "d_ctx_conv_glow": "rgba(236, 140, 226, 0.24)",
            "d_ctx_free_bg": "rgba(116, 184, 255, 0.14)",
            "d_ctx_free_bd": "rgba(168, 202, 255, 0.48)",
            "d_ctx_ring": "#88BAFF",
            "d_ctx_warn": "#F6BF68",
            "d_quota_ok": "#66DEC8",
            "d_quota_warn": "#F6CD6E",
            "d_quota_crit": "#FF7AA8",
            "d_ctx_g1": "#74B8FF",
            "d_ctx_g2": "#96A4FF",
            "d_ctx_g3": "#B89AF8",
            "d_ctx_g4": "#DF90EE",
            "d_ctx_g5": "#F28CE0",
            "l_base_bg": "#EAF0FF",
            "l_popover": "linear-gradient(135deg, rgba(238, 245, 255, 0.98), rgba(255, 238, 252, 0.98))",
            "l_dlg_side": "linear-gradient(180deg, rgba(226, 238, 255, 0.80), rgba(255, 230, 248, 0.80))",
            "l_grp_hdr": "linear-gradient(135deg, rgba(84, 148, 255, 0.18), rgba(154, 124, 248, 0.15) 52%, rgba(232, 114, 218, 0.17))",
            "l_seg_track": "rgba(110, 146, 238, 0.16)",
            "l_row_act": "linear-gradient(135deg, rgba(228, 240, 255, 0.97), rgba(254, 230, 248, 0.97))",
            "l_row_act_fg": "#222848",
            "l_row_act_hv": "linear-gradient(135deg, rgba(84, 148, 255, 0.22), rgba(232, 114, 218, 0.22))",
            "l_soft_hv": "linear-gradient(135deg, rgba(84, 148, 255, 0.12), rgba(232, 114, 218, 0.12))",
            "l_bar": "linear-gradient(90deg, #4B80F0 0%, #8E72EA 50%, #CE5ED0 100%)",
            "l_bar_v": "linear-gradient(180deg, #4B80F0 0%, #8E72EA 50%, #CE5ED0 100%)",
            "l_ring": "0 0 0 1px rgba(108, 146, 238, 0.52), 0 6px 22px rgba(154, 116, 232, 0.18)",
            "l_pill_fg": "#222848",
            "l_sel_bg": "rgba(122, 142, 248, 0.24)",
            "l_scroll": "linear-gradient(180deg, rgba(75, 128, 240, 0.40), rgba(206, 94, 208, 0.40))",
            "l_bg": "#F1F4FF",
            "l_primary": "#4E74D9",
            "l_primary_fg": "#FFFFFF",
            "l_card": "rgba(255, 255, 255, 0.46)",
            "l_pop_hex": "#F7F9FF",
            "l_sec": "rgba(108, 144, 238, 0.13)",
            "l_muted": "rgba(124, 150, 232, 0.09)",
            "l_fg": "#232948",
            "l_card_soft": "linear-gradient(135deg, rgba(244, 248, 255, 0.74), rgba(255, 242, 252, 0.74))",
            "l_bubble_satin": "linear-gradient(135deg, #EBF3FF 0%, #F4EEFF 52%, #FFEBF8 100%)",
            "l_comp_satin": "linear-gradient(135deg, #F6FAFF 0%, #FAF7FF 52%, #FFF6FC 100%)",
            "l_home_glow": "rgba(128, 156, 255, 0.22)",
            "l_ctx_head_bg": "rgba(84, 148, 255, 0.07)",
            "l_ctx_track": "rgba(110, 146, 238, 0.16)",
            "l_ctx_sys": "linear-gradient(90deg, #4B80F0 0%, #7C7CF2 100%)",
            "l_ctx_conv": "linear-gradient(90deg, #B56CE6 0%, #E068C8 100%)",
            "l_ctx_sys_dot": "#4B80F0",
            "l_ctx_sys_glow": "rgba(75, 128, 240, 0.20)",
            "l_ctx_conv_dot": "#CE5ED0",
            "l_ctx_conv_glow": "rgba(206, 94, 208, 0.20)",
            "l_ctx_free_bg": "rgba(124, 150, 232, 0.16)",
            "l_ctx_free_bd": "rgba(108, 146, 238, 0.48)",
            "l_ctx_ring": "#5282EC",
            "l_ctx_warn": "#DC842C",
            "l_quota_ok": "#3BA89C",
            "l_quota_warn": "#DE9C2E",
            "l_quota_crit": "#DF5886",
            "l_ctx_g1": "#4B80F0",
            "l_ctx_g2": "#6888F4",
            "l_ctx_g3": "#8E72EA",
            "l_ctx_g4": "#C864D8",
            "l_ctx_g5": "#E668B8",
        },
        "presets": {
            "subtle": {
                "d_canvas": (
                    "radial-gradient(82% 76% at 6% 10%, rgba(58, 142, 255, 0.24), transparent 62%),"
                    "radial-gradient(78% 72% at 94% 90%, rgba(226, 88, 194, 0.24), transparent 64%),"
                    "radial-gradient(64% 60% at 52% 48%, rgba(124, 96, 244, 0.12), transparent 70%),"
                    "linear-gradient(132deg, #0E1730 0%, #151530 50%, #241330 100%)"
                ),
                "d_pane": "rgba(10, 14, 34, 0.18)",
                "d_pill": "linear-gradient(135deg, rgba(64, 108, 208, 0.80), rgba(176, 78, 158, 0.78))",
                "d_pill_hv": "linear-gradient(135deg, rgba(78, 128, 232, 0.92), rgba(202, 92, 180, 0.90))",
                "d_nav_on": "linear-gradient(135deg, rgba(74, 136, 248, 0.24), rgba(214, 98, 192, 0.22))",
                "d_bubble": "linear-gradient(135deg, rgba(68, 124, 232, 0.30), rgba(196, 86, 178, 0.28))",
                "d_comp": "linear-gradient(135deg, rgba(16, 24, 54, 0.74), rgba(38, 20, 54, 0.74))",
                "d_code": "rgba(10, 13, 30, 0.56)",
                "d_halo": "rgba(158, 192, 255, 0.44)",
                "d_hair": "rgba(164, 196, 255, 0.10)",
                "l_canvas": (
                    "radial-gradient(82% 76% at 6% 10%, rgba(108, 176, 255, 0.30), transparent 62%),"
                    "radial-gradient(78% 72% at 94% 90%, rgba(248, 138, 226, 0.28), transparent 64%),"
                    "linear-gradient(132deg, #EAF3FF 0%, #F4EFFF 50%, #FFECFA 100%)"
                ),
                "l_pane": "rgba(255, 255, 255, 0.36)",
                "l_pill": "linear-gradient(135deg, rgba(84, 148, 255, 0.28), rgba(230, 118, 216, 0.28))",
                "l_pill_hv": "linear-gradient(135deg, rgba(84, 148, 255, 0.38), rgba(230, 118, 216, 0.38))",
                "l_nav_on": "linear-gradient(135deg, rgba(84, 148, 255, 0.18), rgba(230, 118, 216, 0.18))",
                "l_bubble": "linear-gradient(135deg, rgba(86, 150, 255, 0.16), rgba(230, 118, 216, 0.16))",
                "l_comp": "rgba(255, 255, 255, 0.78)",
                "l_code": "rgba(242, 246, 255, 0.72)",
                "l_halo": "rgba(116, 150, 236, 0.44)",
                "l_hair": "rgba(116, 146, 228, 0.14)",
            },
            "standard": {
                "d_canvas": (
                    "radial-gradient(86% 80% at 4% 8%, rgba(58, 148, 255, 0.38), transparent 60%),"
                    "radial-gradient(84% 76% at 96% 90%, rgba(238, 86, 200, 0.36), transparent 62%),"
                    "radial-gradient(68% 64% at 50% 48%, rgba(136, 96, 252, 0.18), transparent 68%),"
                    "linear-gradient(132deg, #0E1938 0%, #171636 48%, #2E1338 100%)"
                ),
                "d_pane": "rgba(10, 14, 34, 0.12)",
                "d_pill": "linear-gradient(135deg, rgba(64, 116, 224, 0.90), rgba(190, 82, 168, 0.88))",
                "d_pill_hv": "linear-gradient(135deg, rgba(82, 138, 246, 0.98), rgba(214, 96, 190, 0.96))",
                "d_nav_on": "linear-gradient(135deg, rgba(78, 144, 255, 0.30), rgba(224, 100, 200, 0.28))",
                "d_bubble": "linear-gradient(135deg, rgba(72, 132, 244, 0.36), rgba(212, 92, 190, 0.34))",
                "d_comp": "linear-gradient(135deg, rgba(16, 26, 58, 0.72), rgba(44, 20, 58, 0.72))",
                "d_code": "rgba(9, 13, 30, 0.54)",
                "d_halo": "rgba(166, 200, 255, 0.52)",
                "d_hair": "rgba(168, 198, 255, 0.11)",
                "l_canvas": (
                    "radial-gradient(86% 78% at 4% 8%, rgba(96, 172, 255, 0.38), transparent 60%),"
                    "radial-gradient(82% 74% at 96% 90%, rgba(250, 130, 224, 0.38), transparent 62%),"
                    "radial-gradient(66% 62% at 50% 48%, rgba(176, 144, 255, 0.18), transparent 68%),"
                    "linear-gradient(132deg, #DCEBFF 0%, #EFE8FF 48%, #FFE0F6 100%)"
                ),
                "l_pane": "rgba(255, 255, 255, 0.28)",
                "l_pill": "linear-gradient(135deg, rgba(80, 146, 255, 0.34), rgba(234, 114, 220, 0.34))",
                "l_pill_hv": "linear-gradient(135deg, rgba(80, 146, 255, 0.46), rgba(234, 114, 220, 0.46))",
                "l_nav_on": "linear-gradient(135deg, rgba(80, 146, 255, 0.24), rgba(234, 114, 220, 0.24))",
                "l_bubble": "linear-gradient(135deg, rgba(82, 148, 255, 0.20), rgba(232, 114, 218, 0.20))",
                "l_comp": "rgba(255, 255, 255, 0.76)",
                "l_code": "rgba(238, 245, 255, 0.68)",
                "l_halo": "rgba(110, 146, 238, 0.52)",
                "l_hair": "rgba(114, 146, 232, 0.16)",
            },
            "vivid": {
                "d_canvas": (
                    "radial-gradient(92% 84% at 4% 6%, rgba(64, 162, 255, 0.50), transparent 58%),"
                    "radial-gradient(90% 80% at 96% 92%, rgba(248, 88, 210, 0.48), transparent 60%),"
                    "radial-gradient(72% 66% at 50% 48%, rgba(148, 100, 255, 0.24), transparent 68%),"
                    "linear-gradient(132deg, #0E1E48 0%, #1B1842 48%, #381446 100%)"
                ),
                "d_pane": "rgba(10, 14, 36, 0.08)",
                "d_pill": "linear-gradient(135deg, rgba(68, 126, 240, 0.94), rgba(208, 84, 184, 0.92))",
                "d_pill_hv": "linear-gradient(135deg, rgba(88, 148, 255, 1.0), rgba(232, 98, 206, 0.98))",
                "d_nav_on": "linear-gradient(135deg, rgba(82, 154, 255, 0.38), rgba(236, 102, 212, 0.36))",
                "d_bubble": "linear-gradient(135deg, rgba(76, 140, 250, 0.42), rgba(224, 94, 200, 0.40))",
                "d_comp": "linear-gradient(135deg, rgba(16, 28, 66, 0.68), rgba(50, 20, 66, 0.68))",
                "d_code": "rgba(9, 13, 34, 0.50)",
                "d_halo": "rgba(178, 210, 255, 0.62)",
                "d_hair": "rgba(176, 206, 255, 0.14)",
                "l_canvas": (
                    "radial-gradient(90% 82% at 4% 6%, rgba(88, 166, 255, 0.46), transparent 58%),"
                    "radial-gradient(86% 78% at 96% 92%, rgba(255, 118, 224, 0.46), transparent 60%),"
                    "radial-gradient(68% 64% at 50% 48%, rgba(176, 138, 255, 0.24), transparent 68%),"
                    "linear-gradient(132deg, #CFE4FF 0%, #E7DFFF 48%, #FFD2F2 100%)"
                ),
                "l_pane": "rgba(255, 255, 255, 0.22)",
                "l_pill": "linear-gradient(135deg, rgba(76, 142, 255, 0.42), rgba(238, 108, 222, 0.42))",
                "l_pill_hv": "linear-gradient(135deg, rgba(76, 142, 255, 0.54), rgba(238, 108, 222, 0.54))",
                "l_nav_on": "linear-gradient(135deg, rgba(78, 144, 255, 0.30), rgba(238, 110, 222, 0.30))",
                "l_bubble": "linear-gradient(135deg, rgba(78, 144, 255, 0.26), rgba(238, 110, 220, 0.26))",
                "l_comp": "rgba(255, 255, 255, 0.72)",
                "l_code": "rgba(234, 242, 255, 0.62)",
                "l_halo": "rgba(102, 140, 242, 0.60)",
                "l_hair": "rgba(110, 144, 236, 0.20)",
            },
        },
    },
    # Sampled directly from Gemini Catgirl Idol reference sheet:
    # Sky Hair #6E9FEE/#81B3F5 · Aqua #93D4EB · Mint #B6E3D3 · Lemon Gold #F5E8B1
    # Sakura Pink #F4ACCF · Lavender #B492E0 · Deep Indigo Ribbon #352E66 · Silk White #F3F8FF
    "prism": {
        "title": "Gemini Prism Catgirl (Sky Blue x White Silk x Pastel Rainbow)",
        "common": {
            "d_base_bg": "#131838",
            "d_popover": "linear-gradient(135deg, rgba(22, 28, 66, 0.98), rgba(44, 30, 74, 0.98))",
            "d_dlg_side": "linear-gradient(180deg, rgba(20, 26, 62, 0.76), rgba(38, 28, 68, 0.76))",
            "d_grp_hdr": "linear-gradient(135deg, rgba(110, 159, 238, 0.20), rgba(147, 212, 235, 0.13) 48%, rgba(244, 172, 207, 0.18))",
            "d_seg_track": "rgba(20, 26, 62, 0.76)",
            "d_row_act": "linear-gradient(135deg, rgba(40, 50, 108, 0.97), rgba(68, 44, 108, 0.97))",
            "d_row_act_fg": "#eef5ff",
            "d_row_act_hv": "linear-gradient(135deg, rgba(110, 159, 238, 0.30), rgba(182, 227, 211, 0.20) 52%, rgba(244, 172, 207, 0.28))",
            "d_soft_hv": "linear-gradient(135deg, rgba(110, 159, 238, 0.16), rgba(182, 227, 211, 0.10) 50%, rgba(244, 172, 207, 0.15))",
            "d_bar": "linear-gradient(90deg, #6E9FEE 0%, #93D4EB 22%, #B6E3D3 44%, #F5E8B1 64%, #F4ACCF 82%, #B492E0 100%)",
            "d_bar_v": "linear-gradient(180deg, #6E9FEE 0%, #93D4EB 24%, #B6E3D3 46%, #F5E8B1 66%, #F4ACCF 84%, #B492E0 100%)",
            "d_ring": "0 0 0 1px rgba(147, 212, 235, 0.58), 0 6px 24px rgba(110, 159, 238, 0.28)",
            "d_pill_fg": "#f8fbff",
            "d_sel_bg": "rgba(129, 179, 245, 0.34)",
            "d_scroll": "linear-gradient(180deg, rgba(110, 159, 238, 0.50), rgba(182, 227, 211, 0.42) 50%, rgba(244, 172, 207, 0.48))",
            "d_bg": "#181D40",
            "d_primary": "#66CCFF",
            "d_primary_fg": "#101836",
            "d_card": "rgba(22, 28, 66, 0.36)",
            "d_pop_hex": "#1E2450",
            "d_sec": "rgba(96, 134, 218, 0.22)",
            "d_muted": "rgba(86, 114, 196, 0.17)",
            "d_fg": "#eef5ff",
            "d_card_soft": "linear-gradient(135deg, rgba(26, 36, 80, 0.60), rgba(48, 34, 80, 0.56))",
            "d_bubble_satin": "linear-gradient(135deg, #1E2E64 0%, #2B2B60 52%, #3B2458 100%)",
            "d_comp_satin": "linear-gradient(135deg, #17214A 0%, #21224E 52%, #2D204C 100%)",
            "d_home_glow": "rgba(110, 159, 238, 0.22)",
            "d_ctx_head_bg": "rgba(110, 159, 238, 0.09)",
            "d_ctx_track": "rgba(110, 159, 238, 0.18)",
            "d_ctx_sys": "linear-gradient(90deg, #6E9FEE 0%, #93D4EB 100%)",
            "d_ctx_conv": "linear-gradient(90deg, #F4ACCF 0%, #B492E0 100%)",
            "d_ctx_sys_dot": "#7EB4F5",
            "d_ctx_sys_glow": "rgba(147, 212, 235, 0.24)",
            "d_ctx_conv_dot": "#F4ACCF",
            "d_ctx_conv_glow": "rgba(244, 172, 207, 0.24)",
            "d_ctx_free_bg": "rgba(147, 212, 235, 0.15)",
            "d_ctx_free_bd": "rgba(147, 212, 235, 0.48)",
            "d_ctx_ring": "#86BAFA",
            "d_ctx_warn": "#F5C469",
            "d_quota_ok": "#6FE0BC",
            "d_quota_warn": "#F5D678",
            "d_quota_crit": "#FF7CA6",
            "d_ctx_g1": "#6E9FEE",
            "d_ctx_g2": "#93D4EB",
            "d_ctx_g3": "#B6E3D3",
            "d_ctx_g4": "#F4ACCF",
            "d_ctx_g5": "#B492E0",
            "l_base_bg": "#F2F7FF",
            "l_popover": "linear-gradient(135deg, rgba(242, 248, 255, 0.98), rgba(254, 244, 252, 0.98))",
            "l_dlg_side": "linear-gradient(180deg, rgba(232, 242, 255, 0.84), rgba(246, 238, 255, 0.84))",
            "l_grp_hdr": "linear-gradient(135deg, rgba(110, 159, 238, 0.19), rgba(147, 212, 235, 0.16) 44%, rgba(244, 172, 207, 0.17))",
            "l_seg_track": "rgba(110, 159, 238, 0.16)",
            "l_row_act": "linear-gradient(135deg, rgba(236, 245, 255, 0.98), rgba(253, 239, 249, 0.98))",
            "l_row_act_fg": "#262354",
            "l_row_act_hv": "linear-gradient(135deg, rgba(110, 159, 238, 0.24), rgba(182, 227, 211, 0.22) 52%, rgba(244, 172, 207, 0.24))",
            "l_soft_hv": "linear-gradient(135deg, rgba(110, 159, 238, 0.13), rgba(182, 227, 211, 0.12) 50%, rgba(244, 172, 207, 0.13))",
            "l_bar": "linear-gradient(90deg, #5288E8 0%, #58B8D8 24%, #6AC8A8 46%, #E8C054 68%, #DF7AA8 86%, #9E74DA 100%)",
            "l_bar_v": "linear-gradient(180deg, #5288E8 0%, #58B8D8 24%, #6AC8A8 46%, #E8C054 68%, #DF7AA8 86%, #9E74DA 100%)",
            "l_ring": "0 0 0 1px rgba(92, 146, 232, 0.54), 0 6px 22px rgba(110, 159, 238, 0.20)",
            "l_pill_fg": "#262354",
            "l_sel_bg": "rgba(129, 179, 245, 0.28)",
            "l_scroll": "linear-gradient(180deg, rgba(110, 159, 238, 0.44), rgba(140, 212, 194, 0.42) 52%, rgba(231, 160, 188, 0.44))",
            "l_bg": "#F3F7FF",
            "l_primary": "#66CCFF",
            "l_primary_fg": "#18224A",
            "l_card": "rgba(255, 255, 255, 0.54)",
            "l_pop_hex": "#F8FAFF",
            "l_sec": "rgba(110, 159, 238, 0.13)",
            "l_muted": "rgba(147, 212, 235, 0.11)",
            "l_fg": "#2B2858",
            "l_card_soft": "linear-gradient(135deg, rgba(246, 250, 255, 0.80), rgba(254, 246, 252, 0.80))",
            "l_bubble_satin": "linear-gradient(135deg, #ECF5FF 0%, #F4F9FF 40%, #FCF6FF 72%, #FFF0F7 100%)",
            "l_comp_satin": "linear-gradient(135deg, #F7FBFF 0%, #FBF9FF 54%, #FFF6FB 100%)",
            "l_home_glow": "rgba(110, 159, 238, 0.22)",
            "l_ctx_head_bg": "rgba(110, 159, 238, 0.07)",
            "l_ctx_track": "rgba(110, 159, 238, 0.16)",
            "l_ctx_sys": "linear-gradient(90deg, #5288E8 0%, #5EBBE0 100%)",
            "l_ctx_conv": "linear-gradient(90deg, #DF7AA8 0%, #A47AE0 100%)",
            "l_ctx_sys_dot": "#5288E8",
            "l_ctx_sys_glow": "rgba(82, 136, 232, 0.20)",
            "l_ctx_conv_dot": "#DF7AA8",
            "l_ctx_conv_glow": "rgba(223, 122, 168, 0.20)",
            "l_ctx_free_bg": "rgba(147, 212, 235, 0.22)",
            "l_ctx_free_bd": "rgba(92, 146, 232, 0.48)",
            "l_ctx_ring": "#5288E8",
            "l_ctx_warn": "#E08A2E",
            "l_quota_ok": "#38B593",
            "l_quota_warn": "#E5A62E",
            "l_quota_crit": "#E05A84",
            "l_ctx_g1": "#5288E8",
            "l_ctx_g2": "#4EB8DC",
            "l_ctx_g3": "#68C6A4",
            "l_ctx_g4": "#E278AA",
            "l_ctx_g5": "#9E74DA",
        },
        "presets": {
            "subtle": {
                "d_canvas": (
                    "radial-gradient(82% 76% at 5% 8%, rgba(110, 159, 238, 0.28), transparent 60%),"
                    "radial-gradient(64% 58% at 88% 12%, rgba(182, 227, 211, 0.11), transparent 64%),"
                    "radial-gradient(56% 48% at 72% 86%, rgba(245, 232, 177, 0.09), transparent 62%),"
                    "radial-gradient(80% 74% at 95% 92%, rgba(228, 134, 198, 0.24), transparent 64%),"
                    "linear-gradient(134deg, #101838 0%, #191D44 50%, #271C44 100%)"
                ),
                "d_pane": "rgba(14, 18, 44, 0.18)",
                "d_pill": "linear-gradient(135deg, rgba(64, 128, 224, 0.84), rgba(102, 124, 224, 0.82) 52%, rgba(186, 108, 204, 0.82))",
                "d_pill_hv": "linear-gradient(135deg, rgba(84, 148, 244, 0.94), rgba(118, 140, 238, 0.92) 52%, rgba(210, 124, 222, 0.92))",
                "d_nav_on": "linear-gradient(135deg, rgba(110, 159, 238, 0.22), rgba(147, 212, 235, 0.12) 52%, rgba(231, 160, 188, 0.19))",
                "d_bubble": "linear-gradient(135deg, rgba(84, 146, 238, 0.28), rgba(180, 146, 224, 0.26))",
                "d_comp": "linear-gradient(135deg, rgba(20, 26, 60, 0.76), rgba(38, 28, 66, 0.76))",
                "d_code": "rgba(14, 18, 44, 0.58)",
                "d_halo": "rgba(147, 212, 235, 0.44)",
                "d_hair": "rgba(166, 208, 248, 0.11)",
                "l_canvas": (
                    "radial-gradient(80% 74% at 5% 8%, rgba(110, 159, 238, 0.24), transparent 60%),"
                    "radial-gradient(62% 56% at 88% 12%, rgba(182, 227, 211, 0.20), transparent 64%),"
                    "radial-gradient(54% 48% at 68% 82%, rgba(245, 232, 177, 0.20), transparent 62%),"
                    "radial-gradient(78% 72% at 96% 92%, rgba(231, 160, 188, 0.24), transparent 64%),"
                    "linear-gradient(134deg, #F2F7FF 0%, #F8FBFF 38%, #FCF8FF 70%, #FFF5FA 100%)"
                ),
                "l_pane": "rgba(255, 255, 255, 0.48)",
                "l_pill": "linear-gradient(135deg, rgba(110, 159, 238, 0.24), rgba(147, 212, 235, 0.22) 38%, rgba(245, 232, 177, 0.20) 68%, rgba(231, 160, 188, 0.24))",
                "l_pill_hv": "linear-gradient(135deg, rgba(110, 159, 238, 0.34), rgba(147, 212, 235, 0.32) 38%, rgba(245, 232, 177, 0.30) 68%, rgba(231, 160, 188, 0.34))",
                "l_nav_on": "linear-gradient(135deg, rgba(110, 159, 238, 0.18), rgba(182, 227, 211, 0.14) 52%, rgba(231, 160, 188, 0.17))",
                "l_bubble": "linear-gradient(135deg, rgba(110, 159, 238, 0.16), rgba(180, 146, 224, 0.16))",
                "l_comp": "rgba(255, 255, 255, 0.84)",
                "l_code": "rgba(243, 248, 255, 0.76)",
                "l_halo": "rgba(102, 152, 232, 0.42)",
                "l_hair": "rgba(96, 134, 220, 0.14)",
            },
            "standard": {
                "d_canvas": (
                    "radial-gradient(84% 78% at 5% 8%, rgba(110, 159, 238, 0.42), transparent 58%),"
                    "radial-gradient(66% 62% at 88% 12%, rgba(182, 227, 211, 0.16), transparent 62%),"
                    "radial-gradient(54% 48% at 72% 86%, rgba(245, 232, 177, 0.14), transparent 60%),"
                    "radial-gradient(82% 76% at 95% 92%, rgba(228, 134, 198, 0.36), transparent 62%),"
                    "linear-gradient(134deg, #101A3E 0%, #1C204C 48%, #2E1F4E 100%)"
                ),
                "d_pane": "rgba(14, 18, 46, 0.12)",
                "d_pill": "linear-gradient(135deg, rgba(64, 132, 236, 0.92), rgba(108, 128, 234, 0.90) 52%, rgba(188, 114, 216, 0.90))",
                "d_pill_hv": "linear-gradient(135deg, rgba(86, 152, 252, 0.98), rgba(126, 146, 246, 0.96) 52%, rgba(216, 132, 234, 0.96))",
                "d_nav_on": "linear-gradient(135deg, rgba(110, 159, 238, 0.28), rgba(147, 212, 235, 0.16) 52%, rgba(231, 160, 188, 0.24))",
                "d_bubble": "linear-gradient(135deg, rgba(84, 146, 238, 0.34), rgba(180, 146, 224, 0.32))",
                "d_comp": "linear-gradient(135deg, rgba(20, 28, 64, 0.74), rgba(42, 30, 72, 0.74))",
                "d_code": "rgba(14, 18, 46, 0.56)",
                "d_halo": "rgba(147, 212, 235, 0.54)",
                "d_hair": "rgba(166, 208, 248, 0.13)",
                "l_canvas": (
                    "radial-gradient(82% 76% at 5% 8%, rgba(110, 159, 238, 0.34), transparent 58%),"
                    "radial-gradient(66% 60% at 88% 12%, rgba(182, 227, 211, 0.28), transparent 62%),"
                    "radial-gradient(56% 50% at 68% 82%, rgba(245, 232, 177, 0.30), transparent 60%),"
                    "radial-gradient(80% 74% at 96% 92%, rgba(231, 160, 188, 0.34), transparent 62%),"
                    "linear-gradient(134deg, #ECF4FF 0%, #F5FAFF 36%, #FBF7FF 68%, #FFF1F8 100%)"
                ),
                "l_pane": "rgba(255, 255, 255, 0.42)",
                "l_pill": "linear-gradient(135deg, rgba(110, 159, 238, 0.32), rgba(147, 212, 235, 0.30) 38%, rgba(245, 232, 177, 0.26) 68%, rgba(231, 160, 188, 0.32))",
                "l_pill_hv": "linear-gradient(135deg, rgba(110, 159, 238, 0.44), rgba(147, 212, 235, 0.42) 38%, rgba(245, 232, 177, 0.38) 68%, rgba(231, 160, 188, 0.44))",
                "l_nav_on": "linear-gradient(135deg, rgba(110, 159, 238, 0.24), rgba(182, 227, 211, 0.18) 52%, rgba(231, 160, 188, 0.22))",
                "l_bubble": "linear-gradient(135deg, rgba(110, 159, 238, 0.20), rgba(180, 146, 224, 0.20))",
                "l_comp": "rgba(255, 255, 255, 0.82)",
                "l_code": "rgba(241, 246, 255, 0.74)",
                "l_halo": "rgba(92, 146, 232, 0.50)",
                "l_hair": "rgba(88, 128, 218, 0.17)",
            },
            "vivid": {
                "d_canvas": (
                    "radial-gradient(90% 82% at 4% 6%, rgba(110, 159, 238, 0.54), transparent 56%),"
                    "radial-gradient(70% 64% at 88% 12%, rgba(162, 232, 216, 0.22), transparent 60%),"
                    "radial-gradient(58% 52% at 72% 86%, rgba(248, 232, 166, 0.20), transparent 58%),"
                    "radial-gradient(88% 80% at 96% 92%, rgba(244, 134, 206, 0.46), transparent 60%),"
                    "linear-gradient(134deg, #101E4C 0%, #20245A 48%, #36225C 100%)"
                ),
                "d_pane": "rgba(14, 18, 48, 0.08)",
                "d_pill": "linear-gradient(135deg, rgba(66, 138, 244, 0.96), rgba(112, 134, 244, 0.94) 52%, rgba(204, 118, 226, 0.94))",
                "d_pill_hv": "linear-gradient(135deg, rgba(90, 160, 255, 1.0), rgba(134, 154, 255, 0.98) 52%, rgba(230, 138, 244, 0.98))",
                "d_nav_on": "linear-gradient(135deg, rgba(110, 159, 238, 0.36), rgba(147, 212, 235, 0.22) 52%, rgba(231, 160, 188, 0.32))",
                "d_bubble": "linear-gradient(135deg, rgba(84, 148, 246, 0.42), rgba(180, 146, 224, 0.40))",
                "d_comp": "linear-gradient(135deg, rgba(20, 30, 72, 0.70), rgba(48, 30, 80, 0.70))",
                "d_code": "rgba(14, 18, 48, 0.52)",
                "d_halo": "rgba(147, 212, 235, 0.64)",
                "d_hair": "rgba(166, 208, 248, 0.16)",
                "l_canvas": (
                    "radial-gradient(88% 80% at 4% 6%, rgba(110, 159, 238, 0.44), transparent 56%),"
                    "radial-gradient(70% 64% at 88% 12%, rgba(162, 228, 210, 0.36), transparent 60%),"
                    "radial-gradient(60% 52% at 68% 82%, rgba(246, 228, 158, 0.38), transparent 58%),"
                    "radial-gradient(86% 78% at 96% 92%, rgba(238, 154, 198, 0.44), transparent 60%),"
                    "linear-gradient(134deg, #E2EFFF 0%, #F1F8FF 36%, #F7F1FF 68%, #FFE8F4 100%)"
                ),
                "l_pane": "rgba(255, 255, 255, 0.34)",
                "l_pill": "linear-gradient(135deg, rgba(102, 154, 242, 0.40), rgba(140, 212, 232, 0.38) 38%, rgba(245, 228, 160, 0.34) 68%, rgba(234, 152, 196, 0.40))",
                "l_pill_hv": "linear-gradient(135deg, rgba(102, 154, 242, 0.52), rgba(140, 212, 232, 0.50) 38%, rgba(245, 228, 160, 0.46) 68%, rgba(234, 152, 196, 0.52))",
                "l_nav_on": "linear-gradient(135deg, rgba(102, 154, 242, 0.30), rgba(176, 226, 208, 0.24) 52%, rgba(234, 152, 196, 0.28))",
                "l_bubble": "linear-gradient(135deg, rgba(102, 154, 242, 0.26), rgba(180, 146, 224, 0.26))",
                "l_comp": "rgba(255, 255, 255, 0.78)",
                "l_code": "rgba(236, 244, 255, 0.68)",
                "l_halo": "rgba(84, 138, 232, 0.60)",
                "l_hair": "rgba(88, 128, 218, 0.22)",
            },
        },
    },
}

_AURORA_C = THEME_PALETTES["aurora"]["common"]
_AURORA_STD = THEME_PALETTES["aurora"]["presets"]["standard"]
_PRISM_C = THEME_PALETTES["prism"]["common"]
_PRISM_STD = THEME_PALETTES["prism"]["presets"]["standard"]

# Canonical Antigravity Appearance Custom Seeds (`~/.gemini/config/config.json` -> userSettings.customThemeSeeds*).
# Prism uses Tianyi Blue (#66CCFF) as the signature primary accent across both Dark and Light modes.
AGY_APPEARANCE_SEEDS = {
    "aurora": {
        "dark": {
            "background": _AURORA_C["d_bg"],
            "foregroundOverride": _AURORA_C["d_fg"].upper(),
            "primary": _AURORA_C["d_primary"],
        },
        "light": {
            "background": _AURORA_C["l_bg"],
            "foregroundOverride": _AURORA_C["l_fg"].upper(),
            "primary": _AURORA_C["l_primary"],
        },
    },
    "prism": {
        "dark": {
            "background": _PRISM_C["d_bg"],
            "foregroundOverride": _PRISM_C["d_fg"].upper(),
            "primary": _PRISM_C["d_primary"],
        },
        "light": {
            "background": _PRISM_C["l_bg"],
            "foregroundOverride": _PRISM_C["l_fg"].upper(),
            "primary": _PRISM_C["l_primary"],
        },
    },
}

# Canonical Swarm Board sidecar palettes (derived from shared host palette values).
SWARM_PALETTES = {
    "aurora": {
        "dark": {
            "--gm-canvas": (
                "radial-gradient(96% 78% at 94% 92%, rgba(238, 86, 200, 0.40), transparent 64%),\n"
                "               radial-gradient(74% 58% at 8% 52%, rgba(132, 86, 232, 0.15), transparent 66%),\n"
                "               linear-gradient(168deg, #1E1742 0%, #2C1B50 48%, #471C54 100%)"
            ),
            "--gm-card-glass": "rgba(18, 16, 44, 0.34)",
            "--gm-bd": "rgba(168, 198, 255, 0.13)",
            "--gm-grad-pill": _AURORA_STD["d_pill"],
            "--gm-grad-pill-border": "rgba(166, 200, 255, 0.54)",
            "--gm-grad-pill-fg": _AURORA_C["d_pill_fg"],
            "--gm-grad-bar": _AURORA_C["d_bar"],
            "--gm-grad-soft": "linear-gradient(135deg, rgba(84, 152, 255, 0.16), rgba(234, 114, 214, 0.15))",
            "--gm-grad-header": "linear-gradient(135deg, rgba(64, 118, 224, 0.12), rgba(196, 82, 174, 0.14))",
            "--gm-ring-glow": "0 0 0 1px rgba(168, 202, 255, 0.54), 0 0 14px rgba(154, 118, 246, 0.24)",
            "--gm-beam": "#B4ACFF",
            "--gm-btn-fg": "var(--sw-fg-muted, #9aa3ba)",
            "--gm-btn-fg-hv": "var(--sw-fg, #e8ecf8)",
            "--gm-btn-bg": "var(--sw-secondary, rgba(108, 116, 212, 0.24))",
            "--gm-btn-bd": "var(--sw-border, rgba(168, 198, 255, 0.12))",
            "--sw-bg": "#1E1742",
            "--sw-card": "rgba(24, 20, 52, 0.42)",
            "--sw-surface-popup": "#241C4C",
            "--sw-border": "rgba(168, 198, 255, 0.12)",
            "--sw-card-border": "rgba(168, 198, 255, 0.18)",
            "--sw-secondary": "rgba(108, 116, 212, 0.24)",
        },
        "light": {
            "--gm-canvas": (
                "radial-gradient(96% 78% at 94% 92%, rgba(250, 128, 224, 0.36), transparent 64%),\n"
                "               radial-gradient(74% 58% at 8% 52%, rgba(176, 142, 255, 0.14), transparent 66%),\n"
                "               linear-gradient(168deg, #EAE8FF 0%, #F3E5FF 48%, #FFDCF4 100%)"
            ),
            "--gm-card-glass": "rgba(255, 255, 255, 0.56)",
            "--gm-bd": "rgba(114, 146, 232, 0.18)",
            "--gm-grad-pill": "linear-gradient(135deg, rgba(80, 146, 255, 0.32), rgba(232, 114, 218, 0.32))",
            "--gm-grad-pill-border": _AURORA_STD["l_halo"],
            "--gm-grad-pill-fg": _AURORA_C["l_pill_fg"],
            "--gm-grad-bar": _AURORA_C["l_bar"],
            "--gm-grad-soft": "linear-gradient(135deg, rgba(84, 148, 255, 0.13), rgba(230, 114, 216, 0.13))",
            "--gm-grad-header": "linear-gradient(135deg, rgba(84, 148, 255, 0.12), rgba(230, 114, 216, 0.12))",
            "--gm-ring-glow": "0 0 0 1px rgba(108, 146, 238, 0.50), 0 0 12px rgba(154, 116, 232, 0.18)",
            "--gm-beam": "#7874E6",
            "--gm-btn-fg": "#505882",
            "--gm-btn-fg-hv": "#232742",
            "--gm-btn-bg": "rgba(92, 126, 224, 0.08)",
            "--gm-btn-bd": "rgba(112, 142, 224, 0.26)",
            "--sw-bg": _AURORA_C["l_bg"],
            "--sw-card": "rgba(255, 255, 255, 0.58)",
            "--sw-surface-popup": "#F7F5FF",
            "--sw-border": "rgba(114, 146, 232, 0.16)",
            "--sw-card-border": "rgba(114, 146, 232, 0.22)",
            "--sw-secondary": "rgba(112, 146, 238, 0.14)",
        },
        "svg": {
            "dark": {
                "hex_stops": (("0%", "#79B4FF"), ("52%", "#B89EF7"), ("100%", "#E290DF")),
                "hub_glow": ("rgba(84,152,255,0.16)", "rgba(226,122,214,0.15)"),
            },
            "light": {
                "hex_stops": (("0%", "#4E7EEB"), ("52%", "#9A74E8"), ("100%", "#C762CC")),
                "hub_glow": ("rgba(84,142,255,0.10)", "rgba(216,112,214,0.10)"),
            },
        },
    },
    "prism": {
        "dark": {
            "--gm-canvas": (
                "radial-gradient(94% 76% at 92% 90%, rgba(228, 134, 198, 0.36), transparent 64%),\n"
                "               radial-gradient(66% 54% at 48% 12%, rgba(182, 227, 211, 0.15), transparent 64%),\n"
                "               radial-gradient(54% 46% at 16% 84%, rgba(245, 232, 177, 0.13), transparent 62%),\n"
                "               linear-gradient(168deg, #21204C 0%, #271E4F 50%, #301E4E 100%)"
            ),
            "--gm-card-glass": _PRISM_C["d_card"],
            "--gm-bd": "rgba(166, 208, 248, 0.15)",
            "--gm-grad-pill": _PRISM_STD["d_pill"],
            "--gm-grad-pill-border": "rgba(147, 212, 235, 0.56)",
            "--gm-grad-pill-fg": _PRISM_C["d_pill_fg"],
            "--gm-grad-bar": _PRISM_C["d_bar"],
            "--gm-grad-soft": _PRISM_C["d_soft_hv"],
            "--gm-grad-header": "linear-gradient(135deg, rgba(110, 159, 238, 0.14), rgba(244, 172, 207, 0.12))",
            "--gm-ring-glow": "0 0 0 1px rgba(147, 212, 235, 0.58), 0 0 14px rgba(110, 159, 238, 0.28)",
            "--gm-beam": "#93D4EB",
            "--gm-btn-fg": "var(--sw-fg-muted, #9aa3ba)",
            "--gm-btn-fg-hv": "var(--sw-fg, #e8ecf8)",
            "--gm-btn-bg": "var(--sw-secondary, rgba(96, 134, 218, 0.22))",
            "--gm-btn-bd": "var(--sw-border, rgba(166, 208, 248, 0.13))",
            "--sw-bg": _PRISM_C["d_bg"],
            "--sw-card": "rgba(22, 28, 66, 0.42)",
            "--sw-surface-popup": "#1F244D",
            "--sw-border": "rgba(166, 208, 248, 0.13)",
            "--sw-card-border": "rgba(166, 208, 248, 0.20)",
            "--sw-secondary": _PRISM_C["d_sec"],
        },
        "light": {
            "--gm-canvas": (
                "radial-gradient(94% 76% at 92% 90%, rgba(231, 160, 188, 0.34), transparent 64%),\n"
                "               radial-gradient(66% 54% at 52% 12%, rgba(182, 227, 211, 0.28), transparent 62%),\n"
                "               radial-gradient(58% 48% at 18% 82%, rgba(245, 232, 177, 0.28), transparent 60%),\n"
                "               linear-gradient(168deg, #F5F9FF 0%, #FBF7FF 52%, #FFF1F8 100%)"
            ),
            "--gm-card-glass": "rgba(255, 255, 255, 0.60)",
            "--gm-bd": "rgba(96, 134, 220, 0.18)",
            "--gm-grad-pill": _PRISM_STD["l_pill"],
            "--gm-grad-pill-border": "rgba(92, 146, 232, 0.52)",
            "--gm-grad-pill-fg": _PRISM_C["l_pill_fg"],
            "--gm-grad-bar": _PRISM_C["l_bar"],
            "--gm-grad-soft": _PRISM_C["l_soft_hv"],
            "--gm-grad-header": "linear-gradient(135deg, rgba(110, 159, 238, 0.12), rgba(244, 172, 207, 0.11))",
            "--gm-ring-glow": "0 0 0 1px rgba(92, 146, 232, 0.54), 0 0 12px rgba(110, 159, 238, 0.20)",
            "--gm-beam": "#588BE6",
            "--gm-btn-fg": "#505882",
            "--gm-btn-fg-hv": "#232742",
            "--gm-btn-bg": "rgba(92, 126, 224, 0.08)",
            "--gm-btn-bd": "rgba(112, 142, 224, 0.26)",
            "--sw-bg": _PRISM_C["l_bg"],
            "--sw-card": "rgba(255, 255, 255, 0.62)",
            "--sw-surface-popup": _PRISM_C["l_pop_hex"],
            "--sw-border": "rgba(96, 134, 220, 0.16)",
            "--sw-card-border": "rgba(96, 134, 220, 0.22)",
            "--sw-secondary": "rgba(110, 159, 238, 0.14)",
        },
        "svg": {
            "dark": {
                "hex_stops": (
                    ("0%", "#6E9FEE"),
                    ("22%", "#93D4EB"),
                    ("44%", "#B6E3D3"),
                    ("66%", "#F5E8B1"),
                    ("84%", "#F4ACCF"),
                    ("100%", "#B492E0"),
                ),
                "hub_glow": ("rgba(110,159,238,0.16)", "rgba(244,172,207,0.16)"),
            },
            "light": {
                "hex_stops": (
                    ("0%", "#4F84E8"),
                    ("22%", "#5BB8D4"),
                    ("44%", "#64C6A4"),
                    ("66%", "#E2BC56"),
                    ("84%", "#D874A4"),
                    ("100%", "#9E74DA"),
                ),
                "hub_glow": ("rgba(110,159,238,0.12)", "rgba(231,160,188,0.12)"),
            },
        },
    },
}


def normalize_palette(name: str | None, default: str = DEFAULT_PALETTE) -> str:
    key = (name or "").strip().lower()
    if key in PALETTE_KEYS:
        return key
    return default if default in PALETTE_KEYS else DEFAULT_PALETTE


def format_css_vars(tokens: dict[str, str], indent: str = "  ") -> str:
    return "\n".join(f"{indent}{k}: {v};" for k, v in tokens.items())


def build_swarm_palette_css() -> str:
    """Build FOUC-safe Light-default + Dark-gated CSS token blocks for hive.css.

    Cascade order:
    1. Light defaults on `:root[data-skin="gemini"]` (and `[data-gm-palette="prism"]`)
       so Light hosts never flash dark purple before app.js stamps `data-theme`.
    2. `@media (prefers-color-scheme: dark)` fallback strictly gated on `:not([data-theme])`
       so Dark OS users also get zero flash before `data-theme` is stamped.
    3. Explicit `[data-theme="dark"]` blocks which always win over Light regardless of OS
       color scheme once `app.js` runs `syncScheme()`.
    """
    au_l = format_css_vars(SWARM_PALETTES["aurora"]["light"])
    au_d = format_css_vars(SWARM_PALETTES["aurora"]["dark"])
    pr_l = format_css_vars(SWARM_PALETTES["prism"]["light"])
    pr_d = format_css_vars(SWARM_PALETTES["prism"]["dark"])
    au_d_ind = format_css_vars(SWARM_PALETTES["aurora"]["dark"], indent="    ")
    pr_d_ind = format_css_vars(SWARM_PALETTES["prism"]["dark"], indent="    ")

    return (
        "/* === Crystal Aurora & Prism Catgirl Palettes (from palette_tokens.py; Light-default, FOUC-free) === */\n"
        ':root[data-skin="gemini"] {\n'
        f"{au_l}\n"
        "}\n"
        ':root[data-skin="gemini"][data-gm-palette="prism"] {\n'
        f"{pr_l}\n"
        "}\n"
        "@media (prefers-color-scheme: dark) {\n"
        '  :root[data-skin="gemini"]:not([data-theme]) {\n'
        f"{au_d_ind}\n"
        "  }\n"
        '  :root[data-skin="gemini"][data-gm-palette="prism"]:not([data-theme]) {\n'
        f"{pr_d_ind}\n"
        "  }\n"
        "}\n"
        ':root[data-skin="gemini"][data-theme="dark"] {\n'
        f"{au_d}\n"
        "}\n"
        ':root[data-skin="gemini"][data-gm-palette="prism"][data-theme="dark"] {\n'
        f"{pr_d}\n"
        "}\n"
    )
