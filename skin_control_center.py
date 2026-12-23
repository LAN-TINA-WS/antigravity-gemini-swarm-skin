import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import threading
import webbrowser
from datetime import datetime
from pathlib import Path

import host_theme_injector as host_inj

ROOT = Path(__file__).resolve().parent
ASSETS_FINAL = ROOT / "assets" / "final"
ASSETS_LOGO = ROOT / "assets" / "logo.png"
THEMES_DIR = ROOT / "themes"
HOST_GRADIENT_CSS = THEMES_DIR / "antigravity-host-gradient.css"
HOST_PRISM_CSS = THEMES_DIR / "antigravity-host-prism.css"
THEME_PREVIEW_PNG = THEMES_DIR / "gemini_appearance_presets_preview.png"
PRISM_PREVIEW_PNG = THEMES_DIR / "gemini_prism_preview.png"
PLUGIN_SRC = ROOT / "plugin-src"
BACKUP_DIR = ROOT / "backup" / "builtin_swarm_original"
BACKUP_META = ROOT / "backup" / "backup_meta.json"
BUILTIN_SWARM = Path.home() / ".gemini" / "antigravity" / "builtin" / "plugins" / "swarm"
USER_PLUGIN_DIR = Path.home() / ".gemini" / "config" / "plugins" / "gemini-swarm"
APPLIED_MARKER = BUILTIN_SWARM / ".gemini_skin_applied.json"
PREVIEW_HTML = ROOT / "preview_local.html"

GEMINI_MARKER = "GEMINI_SWARM_SKIN_V1"
PATCHED_BOARD_FILES = (
    "main.mjs",
    "hive.js",
    "app.js",
    "hive.css",
    "index.html",
    "board_cache.mjs",
    "narrator_bootstrap.js",
)
SPRITE_ROLES = ("queen", *(f"c{i:02d}" for i in range(12)))
SPRITE_ANIM_STATES = ("working", "waiting", "resting", "needs_you", "stuck", "done")


def _get_skin_version() -> str:
    import build_skin
    return getattr(build_skin, "SKIN_VERSION", "1.2.0")


def _inspect_sprites(sprites_dir: Path) -> tuple[int, int, int]:
    """
    Return (present_required, total_required, total_files) under a sprites directory.
    Required runtime set is 91 WebP+PNG sprites (13 idle.png + 78 animated .webp);
    optional .gif fallback sprites (78 files, total 169) are tolerated and counted in total_files.
    """
    expected_rel: list[str] = []
    for role in SPRITE_ROLES:
        prefix = "queen" if role == "queen" else f"workers/{role}"
        expected_rel.append(f"{prefix}/idle.png")
        for st in SPRITE_ANIM_STATES:
            expected_rel.append(f"{prefix}/{st}.webp")
    total_req = len(expected_rel)
    if not sprites_dir.exists():
        return 0, total_req, 0
    present_req = sum(1 for rel in expected_rel if (sprites_dir / rel).is_file())
    total_files = sum(1 for p in sprites_dir.rglob("*") if p.is_file())
    return present_req, total_req, total_files


def _sync_dir_mirror(src_dir: Path, dst_dir: Path) -> None:
    """Atomically mirror files from src_dir to dst_dir and prune obsolete files."""
    dst_dir.mkdir(parents=True, exist_ok=True)
    expected_rels: set[str] = set()
    for p in sorted(src_dir.rglob("*")):
        if not p.is_file():
            continue
        rel = p.relative_to(src_dir).as_posix()
        expected_rels.add(rel)
        host_inj.atomic_copy(p, dst_dir / rel)
    for p in sorted(dst_dir.rglob("*"), reverse=True):
        if p.is_file():
            rel = p.relative_to(dst_dir).as_posix()
            if rel not in expected_rels:
                p.unlink()
        elif p.is_dir():
            try:
                p.rmdir()
            except OSError:
                pass


def _is_plugin_src_stale(palette: str) -> bool:
    if not PLUGIN_SRC.exists():
        return True
    board_dir = PLUGIN_SRC / "sidecars" / "swarm_board"
    for fname in ("main.mjs", "hive.js", "app.js", "hive.css", "index.html"):
        if not (board_dir / fname).is_file():
            return True
    present_req, total_req, _ = _inspect_sprites(board_dir / "sprites")
    if present_req < total_req:
        return True
    try:
        hive_txt = (board_dir / "hive.js").read_text(encoding="utf-8", errors="replace")
        m = re.search(r"DEFAULT_PALETTE\s*=\s*['\"](aurora|prism)['\"]", hive_txt)
        if m and m.group(1) != palette:
            return True
        src_mtime = (board_dir / "hive.js").stat().st_mtime
        for dep in (
            ROOT / "build_skin.py",
            ROOT / "palette_tokens.py",
            ROOT / "patch_backend.py",
            ROOT / "patch_hive.py",
            ROOT / "patch_frontend.py",
            BACKUP_META,
        ):
            if dep.exists() and dep.stat().st_mtime > src_mtime:
                return True
    except OSError:
        return True
    return False

THEME_SEEDS = {
    "aurora": {
        "name": "星云极光（蓝粉紫）",
        "dark": {
            "title": "深色 · 星云雾蓝 (Dark)",
            "bg": "#1E2136",
            "fg": "#DCE4FF",
            "accent_sakura": "#D38AD6",
            "accent_sky": "#85A8F8",
        },
        "light": {
            "title": "浅色 · 樱空晴雾 (Light)",
            "bg": "#F2F4FC",
            "fg": "#2E3354",
            "accent_sakura": "#A855B8",
            "accent_sky": "#4E74D9",
        },
    },
    "prism": {
        "name": "虹彩星猫（天蓝白缎×粉金虹尾）",
        "dark": {
            "title": "深色 · 星猫绀夜 (Dark)",
            "bg": "#181D40",
            "fg": "#EEF5FF",
            "accent_primary": "#66CCFF",
            "accent_sakura": "#E7A0BC",
            "accent_sky": "#6E9FEE",
        },
        "light": {
            "title": "浅色 · 晴空白缎 (Light)",
            "bg": "#F3F7FF",
            "fg": "#2B2858",
            "accent_primary": "#66CCFF",
            "accent_sakura": "#D874A4",
            "accent_sky": "#5288E8",
        },
    },
}


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def verify_backup() -> tuple[bool, str]:
    if not BACKUP_DIR.exists() or not BACKUP_META.exists():
        return False, "未找到原版 Swarm 备份（backup/builtin_swarm_original）"
    try:
        meta = json.loads(BACKUP_META.read_text(encoding="utf-8"))
        files = meta.get("files", {})
        if not files:
            return False, "备份清单为空"
        for rel, expected in files.items():
            p = BACKUP_DIR / rel
            if not p.exists():
                return False, f"备份缺失文件: {rel}"
            if sha256_file(p) != expected:
                return False, f"备份校验不匹配: {rel}"
        return True, f"完整无损（{len(files)} 个原版文件 SHA-256 全数通过 · {meta.get('created_at', '?')}）"
    except Exception as e:
        return False, f"备份校验异常: {e}"


def inspect_status() -> dict:
    user_exists = USER_PLUGIN_DIR.exists() and (USER_PLUGIN_DIR / "plugin.json").exists()
    _, _, user_sprites = _inspect_sprites(USER_PLUGIN_DIR / "sidecars" / "swarm_board" / "sprites")

    builtin_exists = BUILTIN_SWARM.exists()
    builtin_state = "missing"
    builtin_detail = "未检测到官方内置 Swarm 插件目录"
    builtin_sprites = 0
    builtin_palette = None
    if builtin_exists:
        board_dir = BUILTIN_SWARM / "sidecars" / "swarm_board"
        pjson = BUILTIN_SWARM / "plugin.json"
        logo_png = BUILTIN_SWARM / "assets" / "logo.png"

        # Check all core + extended patchable board files for GEMINI_MARKER
        file_markers: dict[str, bool] = {}
        hive_txt = ""
        for fname in PATCHED_BOARD_FILES:
            fp = board_dir / fname
            if fp.exists():
                txt = fp.read_text(encoding="utf-8", errors="replace")
                file_markers[fname] = GEMINI_MARKER in txt
                if fname == "hive.js":
                    hive_txt = txt
            elif fname in ("main.mjs", "hive.js", "app.js", "hive.css", "index.html"):
                file_markers[fname] = False

        present_req, total_req, builtin_sprites = _inspect_sprites(board_dir / "sprites")
        sprites_ok = present_req == total_req
        logo_png_exists = logo_png.is_file()
        logo_png_active = False
        if pjson.exists():
            try:
                logo_png_active = json.loads(pjson.read_text(encoding="utf-8")).get("logo") == "assets/logo.png"
            except Exception:
                pass

        marker_meta = {}
        if APPLIED_MARKER.exists():
            try:
                marker_meta = json.loads(APPLIED_MARKER.read_text(encoding="utf-8"))
            except Exception:
                pass

        pm = re.search(r"DEFAULT_PALETTE\s*=\s*['\"](aurora|prism)['\"]", hive_txt)
        builtin_palette = pm.group(1) if pm else marker_meta.get("palette")

        all_marked = bool(file_markers) and all(file_markers.values())
        any_marked = any(file_markers.values())
        any_skin_residual = any_marked or logo_png_exists or logo_png_active or builtin_sprites > 0 or APPLIED_MARKER.exists()

        if all_marked and sprites_ok and logo_png_exists and logo_png_active:
            builtin_state = "gemini"
            applied_at = marker_meta.get("applied_at", "")
            pal_name = THEME_SEEDS.get(builtin_palette or "aurora", THEME_SEEDS["aurora"])["name"]
            builtin_detail = (
                f"已应用 Gemini 娘猫猫皮肤（透明头像 + {pal_name} + {builtin_sprites} 精灵）"
                f"{f' · {applied_at}' if applied_at else ''}"
            )
        elif any_skin_residual:
            builtin_state = "partial"
            missing_parts = [fn for fn, ok in file_markers.items() if not ok]
            if not sprites_ok:
                missing_parts.append(f"sprites({present_req}/{total_req})")
            if not (logo_png_exists and logo_png_active):
                missing_parts.append("logo.png")
            hint = f"（未就绪：{', '.join(missing_parts[:5])}）" if missing_parts else ""
            builtin_detail = f"检测到部分皮肤残留或已被 AGY 更新重置{hint}，建议一键重新应用或一键还原原版"
        else:
            builtin_state = "original"
            builtin_detail = "官方原版像素小蜜蜂（未修改）"

    backup_ok, backup_msg = verify_backup()
    import build_skin
    skill_st = build_skin.inspect_skill_logo_status()
    skill_bak_ok, skill_bak_msg = build_skin.verify_skill_backup()
    if builtin_state == "gemini":
        if skill_st["state"] == "gemini":
            builtin_detail = builtin_detail.replace("透明头像 + ", "看板与 /swarm 指令星猫头像 + ", 1)
        elif skill_st["state"] != "missing":
            builtin_detail += "（注：/swarm 指令图标仍为原版蜜蜂，重应用即可同步）"
    host_st = host_inj.inspect_host_status()
    accent_st = host_inj.inspect_agy_accent_status()

    return {
        "user_plugin_installed": user_exists,
        "user_plugin_sprites": user_sprites,
        "user_plugin_path": str(USER_PLUGIN_DIR),
        "builtin_state": builtin_state,
        "builtin_detail": builtin_detail,
        "builtin_sprites": builtin_sprites,
        "builtin_palette": builtin_palette,
        "builtin_path": str(BUILTIN_SWARM),
        "skill_logo_state": skill_st["state"],
        "skill_logo_detail": skill_st["detail"],
        "skill_backup_ok": skill_bak_ok,
        "skill_backup_msg": skill_bak_msg,
        "backup_ok": backup_ok,
        "backup_msg": backup_msg,
        "host_theme": host_st,
        "accent_config": accent_st,
    }


def sync_standalone_plugin(log=print, palette: str = "aurora", include_gif: bool = False) -> None:
    log(f"[同步独立插件] 正在重建并原地热同步 ~/.gemini/config/plugins/gemini-swarm（默认色板：{palette}）...")
    import build_skin
    build_skin.ensure_original_backup()
    build_skin.build_plugin_src(default_palette=palette, include_gif=include_gif)
    build_skin.install_user_plugin()
    _, _, cnt = _inspect_sprites(USER_PLUGIN_DIR / "sidecars" / "swarm_board" / "sprites")
    log(f"[完成] 独立插件 gemini-swarm 已更新到最新版本（双主题色板 + 透明头像 + {cnt} 精灵）。")


def apply_to_builtin(log=print, palette: str | None = None, skip_rebuild: bool = False, include_gif: bool = False) -> None:
    import build_skin
    bak_meta = build_skin.ensure_original_backup(refresh_if_updated=True)
    ok, msg = verify_backup()
    if not ok:
        raise RuntimeError(f"无法确认原版安全备份，已中止覆盖操作：{msg}")

    target_palette = palette or "aurora"
    if not skip_rebuild and (bak_meta.get("_refreshed") or palette is not None or _is_plugin_src_stale(target_palette)):
        log(f"[构建] 正在基于当前官方 Swarm 构建插件源码（配色：{target_palette}）...")
        build_skin.build_plugin_src(default_palette=target_palette, include_gif=include_gif)

    log("[应用到官方 Swarm] 正在原子写入 Gemini 娘皮肤与深浅星云渐变到 builtin/plugins/swarm ...")

    assets_dst = BUILTIN_SWARM / "assets"
    assets_dst.mkdir(parents=True, exist_ok=True)
    host_inj.atomic_copy(ASSETS_FINAL / "logo.png", assets_dst / "logo.png")

    orig_pjson = json.loads((BACKUP_DIR / "plugin.json").read_text(encoding="utf-8"))
    orig_pjson["logo"] = "assets/logo.png"
    host_inj.atomic_write_text(
        BUILTIN_SWARM / "plugin.json",
        json.dumps(orig_pjson, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
        newline="\n",
    )

    src_board = PLUGIN_SRC / "sidecars" / "swarm_board"
    dst_board = BUILTIN_SWARM / "sidecars" / "swarm_board"
    for fname in PATCHED_BOARD_FILES:
        src_file = src_board / fname
        if src_file.is_file():
            host_inj.atomic_copy(src_file, dst_board / fname)

    dst_sprites = dst_board / "sprites"
    _sync_dir_mirror(src_board / "sprites", dst_sprites)

    marker_data = {
        "marker": GEMINI_MARKER,
        "version": _get_skin_version(),
        "palette": target_palette,
        "applied_at": datetime.now().isoformat(timespec="seconds"),
        "source": str(PLUGIN_SRC),
    }
    host_inj.atomic_write_text(
        APPLIED_MARKER,
        json.dumps(marker_data, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
        newline="\n",
    )
    build_skin.apply_skill_logo(log=log)
    log("[完成] 官方 Swarm 面板与 /swarm 指令头像已同步更新为 Gemini 娘猫猫皮肤与深浅星云渐变！")


def restore_builtin(log=print) -> None:
    import build_skin
    ok, msg = verify_backup()
    if not ok:
        raise RuntimeError(f"原版安全备份校验未通过，拒绝执行还原：{msg}")

    log("[还原官方 Swarm] 正在从不可变备份原子恢复全部官方原版文件并校验 SHA-256...")

    # Restore and verify every backed-up official file atomically BEFORE deleting extra skin assets
    meta = json.loads(BACKUP_META.read_text(encoding="utf-8"))
    for rel, expected_hash in meta["files"].items():
        src = BACKUP_DIR / rel
        dst = BUILTIN_SWARM / rel
        host_inj.atomic_copy(src, dst)
        if sha256_file(dst) != expected_hash:
            raise RuntimeError(f"还原校验失败：{rel}")

    if APPLIED_MARKER.exists():
        APPLIED_MARKER.unlink()
    extra_logo = BUILTIN_SWARM / "assets" / "logo.png"
    if extra_logo.exists():
        extra_logo.unlink()
    extra_sprites = BUILTIN_SWARM / "sidecars" / "swarm_board" / "sprites"
    if extra_sprites.exists():
        shutil.rmtree(extra_sprites)

    build_skin.restore_skill_logo(log=log)
    log(f"[完成] 官方原版像素小蜜蜂已 100% 字节级还原（{len(meta['files'])} 个文件 SHA-256 全部一致）！")


def launch_detached_bat(bat_path: str) -> None:
    # CREATE_NEW_CONSOLE and DETACHED_PROCESS are mutually exclusive on Windows (WinError 87).
    flags = getattr(subprocess, "CREATE_NEW_CONSOLE", 0) | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
    subprocess.Popen(["cmd.exe", "/c", str(bat_path)], creationflags=flags, close_fds=True)


def run_gui() -> None:
    import tkinter as tk
    from tkinter import messagebox, scrolledtext, ttk
    try:
        from PIL import Image, ImageTk
        HAS_PIL = True
    except Exception:
        HAS_PIL = False

    BG = "#1E2136"
    CARD = "#262A44"
    CARD_BORDER = "#424970"
    FG = "#DCE4FF"
    MUTED = "#9AA4CC"
    ACCENT = "#85A8F8"
    SAKURA = "#D38AD6"
    GREEN = "#74DFA3"
    YELLOW = "#F6D074"
    RED = "#F47C98"

    win = tk.Tk()
    win.title("Gemini 娘化 × 星云渐变 一站式控制中心")
    win.geometry("850x760")
    win.minsize(780, 690)
    win.configure(bg=BG)

    style = ttk.Style()
    try:
        style.theme_use("clam")
    except Exception:
        pass
    style.configure("TNotebook", background=BG, borderwidth=0)
    style.configure(
        "TNotebook.Tab",
        background="#262A44",
        foreground=MUTED,
        padding=(18, 8),
        font=("Microsoft YaHei UI", 10, "bold"),
        borderwidth=0,
    )
    style.map(
        "TNotebook.Tab",
        background=[("selected", "#464876")],
        foreground=[("selected", "#FFFFFF")],
    )

    # Header
    hdr = tk.Frame(win, bg=BG)
    hdr.pack(fill="x", padx=22, pady=(16, 8))

    logo_cand = ASSETS_FINAL / "logo.png" if (ASSETS_FINAL / "logo.png").is_file() else ASSETS_LOGO
    if logo_cand.is_file():
        try:
            if HAS_PIL:
                im = Image.open(logo_cand).convert("RGBA").resize((62, 62), Image.Resampling.LANCZOS)
                tk_im = ImageTk.PhotoImage(im)
            else:
                raw_im = tk.PhotoImage(file=str(logo_cand))
                sub = max(1, raw_im.width() // 62)
                tk_im = raw_im.subsample(sub, sub) if sub > 1 else raw_im
            lbl_icon = tk.Label(hdr, image=tk_im, bg=BG)
            lbl_icon.image = tk_im
            lbl_icon.pack(side="left", padx=(0, 14))
            win.iconphoto(False, tk_im)
        except Exception:
            pass

    title_box = tk.Frame(hdr, bg=BG)
    title_box.pack(side="left", fill="x", expand=True)
    tk.Label(title_box, text="Gemini 娘化 × 星云渐变 一站式控制中心", font=("Microsoft YaHei UI", 15, "bold"), bg=BG, fg=FG).pack(anchor="w")
    tk.Label(
        title_box,
        text="Swarm 彩虹蜂王 + 12 色工蜂（25 FPS 6 态） · AGY 主界面蓝粉紫柔雾渐变注入（兼容汉化 · 一键还原）",
        font=("Microsoft YaHei UI", 9),
        bg=BG,
        fg=MUTED,
    ).pack(anchor="w", pady=(2, 0))

    nb = ttk.Notebook(win)
    nb.pack(fill="both", expand=True, padx=20, pady=(4, 6))

    tab_all = tk.Frame(nb, bg=BG)
    tab_host = tk.Frame(nb, bg=BG)
    nb.add(tab_all, text="全家桶 & Swarm 娘化皮肤")
    nb.add(tab_host, text="AGY 主界面渐变注入 & 外观色板")

    # Shared busy bar + log panel at bottom
    log_hdr = tk.Frame(win, bg=BG)
    log_hdr.pack(fill="x", padx=22, pady=(2, 2))
    tk.Label(log_hdr, text="操作日志", font=("Microsoft YaHei UI", 9, "bold"), bg=BG, fg=MUTED).pack(side="left")
    busy_var = tk.StringVar(value="就绪")
    busy_lbl = tk.Label(log_hdr, textvariable=busy_var, font=("Microsoft YaHei UI", 9, "bold"), bg=BG, fg=GREEN)
    busy_lbl.pack(side="right")

    log_box = scrolledtext.ScrolledText(
        win, height=7, bg="#151728", fg="#D4DAF0", insertbackground=FG,
        font=("Consolas", 9), relief="flat", borderwidth=6,
    )
    log_box.pack(fill="x", padx=22, pady=(0, 14))
    log_box.configure(state="disabled")

    def _append_log_ui(msg: str):
        ts = datetime.now().strftime("%H:%M:%S")
        log_box.configure(state="normal")
        log_box.insert("end", f"[{ts}] {msg}\n")
        log_box.see("end")
        log_box.configure(state="disabled")

    def append_log(msg: str):
        if threading.current_thread() is threading.main_thread():
            _append_log_ui(msg)
        else:
            try:
                win.after(0, lambda m=msg: _append_log_ui(m))
            except Exception:
                pass

    def copy_text(val: str, label: str):
        win.clipboard_clear()
        win.clipboard_append(val)
        win.update()
        append_log(f"[已复制] {label} -> {val if len(val) < 60 else f'{len(val)} 字符'}")

    def run_safe(title: str, fn):
        try:
            return fn()
        except Exception as e:
            append_log(f"[错误] {title}: {e}")
            messagebox.showerror(title, str(e))
            return None

    action_buttons: list[tk.Button] = []
    busy_state = {"active": False}

    def _set_busy(active: bool, label: str = ""):
        busy_state["active"] = active
        btn_state = "disabled" if active else "normal"
        for b in action_buttons:
            try:
                b.configure(state=btn_state)
            except Exception:
                pass
        if active:
            busy_var.set(f"正在执行：{label} ...")
            busy_lbl.configure(fg=YELLOW)
            try:
                win.configure(cursor="watch")
            except Exception:
                pass
        else:
            busy_var.set("就绪")
            busy_lbl.configure(fg=GREEN)
            try:
                win.configure(cursor="")
            except Exception:
                pass

    def run_bg(label: str, work_fn, on_done=None, error_title: str | None = None):
        if busy_state["active"]:
            append_log(f"[提示] 当前任务仍在执行中，请等待完成后再操作（已忽略：{label}）。")
            return
        _set_busy(True, label)

        def _worker():
            try:
                result = work_fn()
            except Exception as exc:
                err = exc
                def _on_err():
                    _set_busy(False)
                    append_log(f"[错误] {error_title or label}: {err}")
                    messagebox.showerror(error_title or f"{label}失败", str(err))
                try:
                    win.after(0, _on_err)
                except Exception:
                    pass
                return

            def _on_ok():
                _set_busy(False)
                if on_done is not None:
                    try:
                        on_done(result)
                    except Exception as cb_err:
                        append_log(f"[错误] {error_title or label}: {cb_err}")
                        messagebox.showerror(error_title or f"{label}失败", str(cb_err))
            try:
                win.after(0, _on_ok)
            except Exception:
                pass

        threading.Thread(target=_worker, name=f"scc-{label}", daemon=True).start()

    theme_var = tk.StringVar(value="prism")
    intensity_var = tk.StringVar(value="standard")
    custom_css_var = tk.BooleanVar(value=False)
    sync_accent_var = tk.BooleanVar(value=True)

    # ==================== TAB 1: All-in-one & Swarm Skin ====================
    st_card = tk.Frame(tab_all, bg=CARD, highlightbackground=CARD_BORDER, highlightthickness=1)
    st_card.pack(fill="x", padx=6, pady=(10, 8))
    tk.Label(st_card, text="当前环境全景体检", font=("Microsoft YaHei UI", 10, "bold"), bg=CARD, fg=ACCENT).pack(anchor="w", padx=14, pady=(10, 6))

    st_vars = {k: tk.StringVar(value="正在体检环境...") for k in ("host", "host_bak", "builtin", "skill_logo", "backup", "user")}
    st_labels = {}

    def add_st_row(key, label_text):
        row = tk.Frame(st_card, bg=CARD)
        row.pack(fill="x", padx=14, pady=2)
        tk.Label(row, text=label_text, width=17, anchor="w", font=("Microsoft YaHei UI", 9, "bold"), bg=CARD, fg=MUTED).pack(side="left")
        lbl = tk.Label(row, textvariable=st_vars[key], anchor="w", justify="left", wraplength=600, font=("Microsoft YaHei UI", 9), bg=CARD, fg=FG)
        lbl.pack(side="left", fill="x", expand=True)
        st_labels[key] = lbl

    add_st_row("host", "AGY 主界面渐变：")
    add_st_row("host_bak", "主程序安全备份：")
    add_st_row("builtin", "官方 Swarm 面板：")
    add_st_row("skill_logo", "/swarm 指令头像：")
    add_st_row("backup", "Swarm 原版备份：")
    add_st_row("user", "独立插件备份版：")
    tk.Frame(st_card, height=8, bg=CARD).pack()

    def apply_status_to_ui(st: dict):
        hs = st["host_theme"]
        st_vars["host"].set(hs["detail"])
        st_labels["host"].configure(fg=GREEN if hs["injected"] else (RED if hs.get("state") == "error" else FG))
        st_vars["host_bak"].set(hs["backup_msg"])
        st_labels["host_bak"].configure(fg=GREEN if hs["backup_ok"] else YELLOW)

        st_vars["builtin"].set(st["builtin_detail"])
        st_labels["builtin"].configure(fg={"gemini": GREEN, "original": FG, "partial": YELLOW, "missing": RED}.get(st["builtin_state"], FG))
        st_vars["skill_logo"].set(st["skill_logo_detail"])
        st_labels["skill_logo"].configure(fg={"gemini": GREEN, "original": FG, "partial": YELLOW, "missing": RED}.get(st["skill_logo_state"], FG))
        st_vars["backup"].set(st["backup_msg"])
        st_labels["backup"].configure(fg=GREEN if st["backup_ok"] else RED)

        if st["user_plugin_installed"]:
            st_vars["user"].set(f"已安装（{st['user_plugin_sprites']} 个精灵） · {st['user_plugin_path']}")
            st_labels["user"].configure(fg=GREEN)
        else:
            st_vars["user"].set("未安装")
            st_labels["user"].configure(fg=YELLOW)

    def handle_host_result(res: dict, st: dict | None, action_name: str):
        if st is not None:
            apply_status_to_ui(st)
        if res.get("applied_immediately"):
            messagebox.showinfo(f"{action_name}完成", f"{action_name}已原地完成！现在打开 Antigravity 即可生效。")
        else:
            bat = res.get("restart_bat")
            if messagebox.askyesno(
                f"{action_name}已就绪 — 是否立即重启 Antigravity？",
                f"已安全构建并验真新的 app.asar（兼容你的汉化补丁，且已保留安全备份）。\n\n"
                "因为 Antigravity 正在运行，Windows 锁定了 app.asar，需要短暂关闭并自动重启 Antigravity（约 3 秒）完成替换。\n\n"
                "点击「是」立即自动重启生效；\n点击「否」可稍后手动关闭 Antigravity 再运行脚本：\n"
                f"{bat}",
            ):
                append_log(f"[自动重启替换] 正在启动脱离式替换脚本：{bat}")
                launch_detached_bat(bat)

    def on_all_in_one_apply():
        inten = intensity_var.get()
        tkey = theme_var.get()
        tname = THEME_SEEDS.get(tkey, THEME_SEEDS["aurora"])["name"]
        if not messagebox.askyesno(
            "确认一键全套变身",
            "将同时执行以下两项操作：\n"
            f"1. 将「Gemini 娘全 6 态 + 透明头像 + {tname}」应用到官方 Swarm 面板并同步独立插件；\n"
            f"2. 为 AGY 主程序 app.asar 注入「{tname}（浓度：{inten}，自动同步深/浅模式，100% 保留汉化补丁）」。\n\n"
            "两处均配有独立 SHA-256 备份，随时可一键全套还原。确定继续吗？",
        ):
            return

        def _work():
            sync_standalone_plugin(append_log, palette=tkey)
            apply_to_builtin(append_log, palette=tkey, skip_rebuild=True)
            res = host_inj.apply_host_gradient(
                intensity=inten, log=append_log, theme=tkey, sync_accent=sync_accent_var.get()
            )
            return res, inspect_status()

        run_bg(
            f"全套应用 ({tkey})",
            _work,
            on_done=lambda pair: handle_host_result(pair[0], pair[1], f"全套娘化 + {tname}"),
            error_title="执行失败",
        )

    def on_all_in_one_restore():
        if not messagebox.askyesno(
            "确认一键全套还原",
            "将同时执行以下还原操作：\n"
            "1. 将官方 Swarm 面板 100% 字节级还原为原版像素小蜜蜂；\n"
            "2. 无损剥离 AGY 主界面的 Gemini 渐变注入块（完整保留你的汉化补丁！）。\n\n"
            "你的独立插件 gemini-swarm 和美术工程文件都会安全保留。确定继续吗？",
        ):
            return

        def _work():
            restore_builtin(append_log)
            res = host_inj.remove_host_gradient(use_full_backup=False, log=append_log)
            return res, inspect_status()

        run_bg(
            "全套还原",
            _work,
            on_done=lambda pair: handle_host_result(pair[0], pair[1], "全套原版还原"),
            error_title="还原失败",
        )

    def make_btn(parent, text, bg_col, fg_col, cmd, r, c, colspan=1, track_busy: bool = True):
        b = tk.Button(
            parent, text=text, command=cmd, bg=bg_col, fg=fg_col,
            activebackground=bg_col, activeforeground=fg_col,
            font=("Microsoft YaHei UI", 10, "bold"), relief="flat", cursor="hand2", pady=9, padx=10,
        )
        b.grid(row=r, column=c, columnspan=colspan, sticky="ew", padx=5, pady=5)
        if track_busy:
            action_buttons.append(b)
        return b

    # Hero All-in-one card
    hero_card = tk.Frame(tab_all, bg=CARD, highlightbackground="#757FB2", highlightthickness=1)
    hero_card.pack(fill="x", padx=6, pady=6)
    tk.Label(hero_card, text="一键全家桶（Swarm 娘化 + AGY 主界面蓝粉紫渐变 整合联动）", font=("Microsoft YaHei UI", 10, "bold"), bg=CARD, fg=SAKURA).pack(anchor="w", padx=14, pady=(10, 6))
    hero_grid = tk.Frame(hero_card, bg=CARD)
    hero_grid.pack(fill="x", padx=14, pady=(0, 10))
    hero_grid.columnconfigure(0, weight=1)
    hero_grid.columnconfigure(1, weight=1)
    make_btn(hero_grid, "一键全套应用：娘化面板 + 主界面星云渐变", "#4E5FA8", "#FFFFFF", on_all_in_one_apply, 0, 0)
    make_btn(hero_grid, "一键全套还原：小蜜蜂原版 + 移除主界面渐变", "#A64466", "#FFFFFF", on_all_in_one_restore, 0, 1)

    # Swarm individual controls
    sw_card = tk.Frame(tab_all, bg=CARD, highlightbackground=CARD_BORDER, highlightthickness=1)
    sw_card.pack(fill="x", padx=6, pady=6)
    tk.Label(sw_card, text="Swarm 面板单项操作", font=("Microsoft YaHei UI", 10, "bold"), bg=CARD, fg=ACCENT).pack(anchor="w", padx=14, pady=(10, 6))
    sw_grid = tk.Frame(sw_card, bg=CARD)
    sw_grid.pack(fill="x", padx=14, pady=(0, 8))
    sw_grid.columnconfigure(0, weight=1)
    sw_grid.columnconfigure(1, weight=1)

    def on_apply_swarm_only():
        tkey = theme_var.get()

        def _work():
            apply_to_builtin(append_log, palette=tkey)
            return inspect_status()

        def _done(st):
            apply_status_to_ui(st)
            messagebox.showinfo(
                "Swarm 更新完成",
                f"官方 Swarm 面板与 /swarm 图标已更新（默认配色：{tkey}）！\n\n"
                "前端样式/精灵重开右侧 Swarm 标签即可生效；若后端服务（main.mjs / board_cache.mjs）或 /swarm 图标有更新，请重启 Antigravity 以重新加载侧边服务。",
            )

        run_bg(f"应用 Swarm 皮肤 ({tkey})", _work, on_done=_done, error_title="失败")

    def on_restore_swarm_only():
        if not messagebox.askyesno("确认还原 Swarm 原版", "仅将官方 Swarm 面板还原回原版像素小蜜蜂（不影响主界面），确定吗？"):
            return

        def _work():
            restore_builtin(append_log)
            return inspect_status()

        def _done(st):
            apply_status_to_ui(st)
            messagebox.showinfo("还原完成", "官方 Swarm 已 100% 字节级还原回小蜜蜂原版！若后端服务正在运行，重启 Antigravity 后将完全恢复原版进程。")

        run_bg("还原 Swarm 原版", _work, on_done=_done, error_title="失败")

    def on_sync_standalone():
        tkey = theme_var.get()

        def _work():
            sync_standalone_plugin(append_log, palette=tkey)
            return inspect_status()

        def _done(st):
            apply_status_to_ui(st)
            messagebox.showinfo("同步完成", "独立插件 gemini-swarm 已重建并同步到最新版本！")

        run_bg(f"同步独立插件 ({tkey})", _work, on_done=_done, error_title="同步独立插件失败")

    def on_open_preview():
        def _open():
            if not PREVIEW_HTML.exists():
                raise FileNotFoundError(f"未找到试衣间预览文件：{PREVIEW_HTML}")
            webbrowser.open(PREVIEW_HTML.as_uri())
            append_log("[预览] 已打开试衣间")
        run_safe("打开试衣间失败", _open)

    def on_refresh_status():
        run_bg(
            "全景体检",
            inspect_status,
            on_done=lambda st: (apply_status_to_ui(st), append_log("[体检] 已刷新全部状态。")),
            error_title="刷新体检失败",
        )

    def on_verify_all_backups():
        def _work():
            import build_skin
            append_log(f"[Swarm 备份] {verify_backup()[1]}")
            append_log(f"[/swarm 技能备份] {build_skin.verify_skill_backup()[1]}")
            append_log(f"[主程序备份] {host_inj.verify_host_backup()[1]}")
            return inspect_status()

        run_bg("校验全部备份 SHA-256", _work, on_done=apply_status_to_ui, error_title="备份校验失败")

    def open_path_safe(path: Path, label: str):
        def _open():
            if not path.exists():
                raise FileNotFoundError(f"路径不存在：{path}")
            os.startfile(str(path))
        run_safe(f"打开{label}失败", _open)

    make_btn(sw_grid, "仅应用 / 热更新官方 Swarm 娘化面板", "#32579C", "#FFFFFF", on_apply_swarm_only, 0, 0)
    make_btn(sw_grid, "仅还原官方 Swarm 为原版小蜜蜂", "#8E3D55", "#FFFFFF", on_restore_swarm_only, 0, 1)
    make_btn(sw_grid, "同步 / 重建独立插件 (gemini-swarm)", "#2C7358", "#FFFFFF", on_sync_standalone, 1, 0)
    make_btn(sw_grid, "打开深浅星云 6 态试衣间 (浏览器)", "#644891", "#FFFFFF", on_open_preview, 1, 1, track_busy=False)

    util_row = tk.Frame(sw_card, bg=CARD)
    util_row.pack(fill="x", padx=19, pady=(0, 10))
    for txt, fn, track in [
        ("刷新全景体检", on_refresh_status, True),
        ("校验全部备份 SHA-256", on_verify_all_backups, True),
        ("打开资产目录", lambda: open_path_safe(ASSETS_FINAL, "资产目录"), False),
        ("打开工程根目录", lambda: open_path_safe(ROOT, "工程根目录"), False),
    ]:
        ub = tk.Button(
            util_row, text=txt, command=fn, bg="#323757", fg=FG,
            activebackground="#414870", activeforeground=FG,
            font=("Microsoft YaHei UI", 9), relief="flat", cursor="hand2", padx=10, pady=4,
        )
        ub.pack(side="left", padx=(0, 8))
        if track:
            action_buttons.append(ub)

    # ==================== TAB 2: Host ASAR Gradient Injector & Seeds ====================
    inj_card = tk.Frame(tab_host, bg=CARD, highlightbackground="#757FB2", highlightthickness=1)
    inj_card.pack(fill="x", padx=6, pady=(10, 8))
    tk.Label(inj_card, text="AGY 主界面全屏主题注入（自动联动深/浅模式 · 兼容汉化补丁 · 2.43.0 零卡顿 V31）", font=("Microsoft YaHei UI", 10, "bold"), bg=CARD, fg=SAKURA).pack(anchor="w", padx=14, pady=(10, 6))

    thm_row = tk.Frame(inj_card, bg=CARD)
    thm_row.pack(fill="x", padx=14, pady=(0, 4))
    tk.Label(thm_row, text="主题配色：", font=("Microsoft YaHei UI", 9, "bold"), bg=CARD, fg=FG).pack(side="left", padx=(0, 8))
    for val, lbl in [
        ("aurora", "星云极光（深邃蓝粉紫）"),
        ("prism", "虹彩星猫（天蓝白缎×粉金虹尾）"),
    ]:
        tk.Radiobutton(
            thm_row, text=lbl, variable=theme_var, value=val,
            command=lambda: render_seed_cards(),
            bg=CARD, fg=FG, selectcolor="#3E4B79", activebackground=CARD, activeforeground=FG,
            font=("Microsoft YaHei UI", 9, "bold"),
        ).pack(side="left", padx=(0, 14))

    opt_row = tk.Frame(inj_card, bg=CARD)
    opt_row.pack(fill="x", padx=14, pady=(0, 6))
    tk.Label(opt_row, text="渐变氛围浓度：", font=("Microsoft YaHei UI", 9, "bold"), bg=CARD, fg=FG).pack(side="left", padx=(0, 8))
    for val, lbl in [("subtle", "轻雾雅致"), ("standard", "标准推荐"), ("vivid", "浓郁饱满")]:
        tk.Radiobutton(
            opt_row, text=lbl, variable=intensity_var, value=val,
            bg=CARD, fg=FG, selectcolor="#3E4B79", activebackground=CARD, activeforeground=FG,
            font=("Microsoft YaHei UI", 9),
        ).pack(side="left", padx=(0, 14))

    tk.Checkbutton(
        inj_card,
        text="自动同步推荐强调色到 AGY 外观设置（虹彩星猫为天依蓝 #66CCFF，自动备份可还原）",
        variable=sync_accent_var, bg=CARD, fg=ACCENT, selectcolor="#3E4B79",
        activebackground=CARD, activeforeground=FG, font=("Microsoft YaHei UI", 9, "bold"),
    ).pack(anchor="w", padx=14, pady=(0, 4))

    tk.Checkbutton(
        inj_card,
        text="使用对应主题的自定义 CSS（themes/antigravity-host-gradient.css 或 prism.css）",
        variable=custom_css_var, bg=CARD, fg=MUTED, selectcolor="#3E4B79",
        activebackground=CARD, activeforeground=FG, font=("Microsoft YaHei UI", 9),
    ).pack(anchor="w", padx=14, pady=(0, 8))

    def on_sync_accent_only():
        tkey = theme_var.get()

        def _work():
            res = host_inj.sync_agy_accent_config(theme=tkey, log=append_log)
            return res, inspect_status()

        def _done(pair):
            res, st = pair
            apply_status_to_ui(st)
            messagebox.showinfo(
                "强调色已一键配置",
                f"已将推荐外观色板写入 ~/.gemini/config/config.json：\n"
                f"· 深色强调色：{res['primary_dark']}\n"
                f"· 浅色强调色：{res['primary_light']}\n\n"
                "原设置已自动备份到 backup/agy_accent_backup.json，重启或刷新设置页即可看到最新色块。",
            )

        run_bg(f"同步强调色 ({tkey})", _work, on_done=_done, error_title="同步强调色失败")

    def on_inject_host():
        inten = intensity_var.get()
        tkey = theme_var.get()
        tname = THEME_SEEDS.get(tkey, THEME_SEEDS["aurora"])["name"]
        use_custom = custom_css_var.get()
        do_sync_accent = sync_accent_var.get()

        def _work():
            if do_sync_accent and use_custom:
                host_inj.sync_agy_accent_config(theme=tkey, log=append_log)
            if use_custom:
                host_inj.ensure_host_backup()
                info = host_inj.stage_injected_asar(intensity=inten, use_custom_css=True, theme=tkey)
                append_log(f"[自定义 CSS 注入 ({tkey})] 已打包并验真 {info['packed_files']} 项。")
                if not host_inj.is_antigravity_running():
                    host_inj.atomic_copy(host_inj.STAGED_ASAR, host_inj.ASAR_PATH)
                    res = {"applied_immediately": True, "restart_bat": None}
                else:
                    bat = host_inj.write_restart_apply_script(host_inj.STAGED_ASAR, f"Gemini Custom {tkey} CSS")
                    res = {"applied_immediately": False, "restart_bat": str(bat)}
            else:
                res = host_inj.apply_host_gradient(
                    intensity=inten, log=append_log, theme=tkey, sync_accent=do_sync_accent
                )
            return res, inspect_status()

        run_bg(
            f"注入主界面 ({tkey} · {inten})",
            _work,
            on_done=lambda pair: handle_host_result(pair[0], pair[1], f"主界面注入 ({tname} · {inten})"),
            error_title="注入失败",
        )

    def on_strip_host():
        if not messagebox.askyesno("无损移除主界面渐变", "仅剥离我们注入的 Gemini 渐变块，完整保留你原本的汉化补丁，确定吗？"):
            return

        def _work():
            res = host_inj.remove_host_gradient(use_full_backup=False, log=append_log)
            return res, inspect_status()

        run_bg(
            "无损移除主界面渐变",
            _work,
            on_done=lambda pair: handle_host_result(pair[0], pair[1], "无损移除主界面渐变"),
            error_title="移除失败",
        )

    def on_restore_host_backup():
        def _after_info(binfo: dict):
            if not binfo["exists"]:
                messagebox.showwarning("未找到备份", "尚未创建主程序注入前备份（backup/app.asar.pre_gemini_theme.bak）。")
                return
            if not binfo["version_matches"]:
                messagebox.showerror(
                    "版本不匹配，已阻止整包覆盖",
                    f"备份为 AGY {binfo['backup_version']}，而当前安装的 Antigravity 为 AGY {binfo['live_version']}。\n\n"
                    "跨版本覆盖 app.asar 可能导致主程序无法启动。请改用「无损移除渐变（保留你的汉化补丁）」。",
                )
                return
            warn_lines = [
                f"将从 backup/app.asar.pre_gemini_theme.bak（AGY {binfo['backup_version']}）整包恢复注入前的 app.asar（不触碰 app.asar.bak）。",
            ]
            if binfo["live_has_localization"] and not binfo["backup_has_localization"]:
                warn_lines.append(
                    "\n注意：检测到该备份为汉化补丁之前的纯净版，整包还原会同时移除你当前的中文汉化补丁！"
                    "如果只想卸载渐变而保留汉化，请点「否」并改用「无损移除渐变」。"
                )
            warn_lines.append("\n确定要继续整包还原吗？")
            if not messagebox.askyesno("从注入前完整备份还原", "\n".join(warn_lines)):
                return

            def _do_restore():
                res = host_inj.remove_host_gradient(use_full_backup=True, log=append_log)
                return res, inspect_status()

            run_bg(
                "主程序备份整包还原",
                _do_restore,
                on_done=lambda pair: handle_host_result(pair[0], pair[1], "主程序备份整包还原"),
                error_title="还原失败",
            )

        run_bg("读取主程序备份信息", host_inj.get_host_backup_info, on_done=_after_info, error_title="读取备份失败")

    inj_grid = tk.Frame(inj_card, bg=CARD)
    inj_grid.pack(fill="x", padx=14, pady=(0, 8))
    inj_grid.columnconfigure(0, weight=1)
    inj_grid.columnconfigure(1, weight=1)
    make_btn(inj_grid, "一键注入选中主题到 AGY 主界面", "#4E5FA8", "#FFFFFF", on_inject_host, 0, 0)
    make_btn(inj_grid, "无损移除渐变（保留你的汉化补丁）", "#A64466", "#FFFFFF", on_strip_host, 0, 1)

    inj_util = tk.Frame(inj_card, bg=CARD)
    inj_util.pack(fill="x", padx=19, pady=(0, 10))
    for txt, fn, track in [
        ("仅一键同步强调色 (#66CCFF)", on_sync_accent_only, True),
        ("从注入前备份整包还原 app.asar", on_restore_host_backup, True),
        ("编辑当前主题 CSS", lambda: open_path_safe(HOST_PRISM_CSS if theme_var.get() == "prism" and HOST_PRISM_CSS.exists() else HOST_GRADIENT_CSS, "主题 CSS"), False),
        ("打开 themes 目录", lambda: open_path_safe(THEMES_DIR, "themes 目录"), False),
    ]:
        ib = tk.Button(
            inj_util, text=txt, command=fn, bg="#323757", fg=FG,
            activebackground="#414870", activeforeground=FG,
            font=("Microsoft YaHei UI", 9), relief="flat", cursor="hand2", padx=10, pady=4,
        )
        ib.pack(side="left", padx=(0, 8))
        if track:
            action_buttons.append(ib)

    # Matching 3-Seed cards (dynamically follows selected Aurora or Prism theme!)
    seed_wrap = tk.Frame(tab_host, bg=BG)
    seed_wrap.pack(fill="x", padx=6, pady=4)
    seed_wrap.columnconfigure(0, weight=1)
    seed_wrap.columnconfigure(1, weight=1)

    def render_seed_cards():
        for w in seed_wrap.winfo_children():
            w.destroy()
        tkey = theme_var.get()
        pal_seeds = THEME_SEEDS.get(tkey, THEME_SEEDS["aurora"])
        for col, mkey in [(0, "dark"), (1, "light")]:
            info = pal_seeds[mkey]
            card = tk.Frame(seed_wrap, bg=CARD, highlightbackground=CARD_BORDER, highlightthickness=1)
            card.grid(row=0, column=col, sticky="nsew", padx=(0 if col == 0 else 6, 6 if col == 0 else 0))
            tk.Label(card, text=f"{pal_seeds['name']} · {info['title']}", font=("Microsoft YaHei UI", 9, "bold"), bg=CARD, fg=ACCENT if mkey == "dark" else SAKURA).pack(anchor="w", padx=12, pady=(8, 4))
            rows = [
                ("背景色", info["bg"]),
                ("前景色", info["fg"]),
            ]
            if info.get("accent_primary"):
                rows.append(("强调色 (天依蓝推荐 · 自动配置)", info["accent_primary"]))
            rows.extend([
                ("强调色 (樱尾备选)", info["accent_sakura"]),
                ("强调色 (晴空备选)", info["accent_sky"]),
            ])
            for lbl, hex_code in rows:
                r = tk.Frame(card, bg=CARD)
                r.pack(fill="x", padx=12, pady=2)
                tk.Label(r, text="", bg=hex_code, width=3, highlightbackground=CARD_BORDER, highlightthickness=1).pack(side="left", padx=(0, 8))
                tk.Label(r, text=lbl, anchor="w", font=("Microsoft YaHei UI", 9), bg=CARD, fg=FG).pack(side="left", fill="x", expand=True)
                tk.Button(
                    r, text=f"{hex_code} 复制", command=lambda c=hex_code, n=f"{info['title']} {lbl}": copy_text(c, n),
                    bg="#323757", fg=FG, activebackground="#474E78", activeforeground="#FFFFFF",
                    font=("Consolas", 9), relief="flat", cursor="hand2", padx=8, pady=1,
                ).pack(side="right")
            tk.Frame(card, height=6, bg=CARD).pack()

    render_seed_cards()

    def _on_initial_status(st: dict):
        apply_status_to_ui(st)
        cur_theme = st["host_theme"].get("theme") or st.get("builtin_palette") or "prism"
        if cur_theme in ("aurora", "prism") and cur_theme != theme_var.get():
            theme_var.set(cur_theme)
            render_seed_cards()
        append_log("一站式控制中心就绪！已整合 Swarm 娘化面板 + AGY 主界面蓝粉紫渐变注入（兼容汉化 · 独立双备份可还原）。")

    win.after(10, lambda: run_bg("初始化全景体检", inspect_status, on_done=_on_initial_status, error_title="初始化体检失败"))
    win.mainloop()


def main():
    host_inj._configure_stdio_utf8()
    parser = argparse.ArgumentParser(description="Antigravity Gemini 娘化 × 星云渐变 一站式控制中心")
    parser.add_argument("--status", action="store_true", help="查看全景状态")
    parser.add_argument("--theme", choices=["aurora", "prism"], default="prism", help="配色主题：prism（虹彩星猫 #66CCFF）或 aurora（星云极光蓝粉紫）")
    parser.add_argument("--include-gif", action="store_true", help="同步/应用时附带降采样 GIF 精灵（默认仅 WebP+PNG，更省磁盘与内存）")
    parser.add_argument("--sync-plugin", action="store_true", help="重建并同步独立插件")
    parser.add_argument("--apply-builtin", action="store_true", help="应用皮肤到官方 Swarm 面板")
    parser.add_argument("--restore-builtin", action="store_true", help="字节级还原官方 Swarm 原版")
    parser.add_argument("--apply-host", choices=["subtle", "standard", "vivid"], help="注入 AGY 主界面渐变（默认同步推荐强调色）")
    parser.add_argument("--sync-accent", action="store_true", help="仅一键同步主题推荐强调色（Prism 为 #66CCFF）到 ~/.gemini/config/config.json")
    parser.add_argument("--no-sync-accent", action="store_true", help="注入/移除主界面时不修改 ~/.gemini/config/config.json")
    parser.add_argument("--remove-host", action="store_true", help="无损剥离 AGY 主界面渐变（保留汉化并还原强调色）")
    parser.add_argument("--verify-backup", action="store_true", help="校验 Swarm + 主程序双备份 SHA-256")
    args = parser.parse_args()

    if args.status:
        print(json.dumps(inspect_status(), indent=2, ensure_ascii=False))
        return
    if args.verify_backup:
        import build_skin
        ok1, m1 = verify_backup()
        ok2, m2 = host_inj.verify_host_backup()
        ok3, m3 = build_skin.verify_skill_backup()
        print(f"[Swarm 备份 {'OK' if ok1 else 'FAIL'}] {m1}")
        print(f"[/swarm 技能备份 {'OK' if ok3 else 'FAIL'}] {m3}")
        print(f"[主程序备份 {'OK' if ok2 else 'FAIL'}] {m2}")
        sys.exit(0 if (ok1 and ok2 and ok3) else 1)
    if args.sync_accent:
        print(json.dumps(host_inj.sync_agy_accent_config(theme=args.theme), indent=2, ensure_ascii=False))
        return
    if args.sync_plugin:
        sync_standalone_plugin(palette=args.theme, include_gif=args.include_gif)
        return
    if args.apply_builtin:
        apply_to_builtin(palette=args.theme, include_gif=args.include_gif)
        return
    if args.restore_builtin:
        restore_builtin()
        return
    if args.apply_host:
        print(
            json.dumps(
                host_inj.apply_host_gradient(args.apply_host, theme=args.theme, sync_accent=not args.no_sync_accent),
                indent=2,
                ensure_ascii=False,
            )
        )
        return
    if args.remove_host:
        print(
            json.dumps(
                host_inj.remove_host_gradient(use_full_backup=False, restore_accent=not args.no_sync_accent),
                indent=2,
                ensure_ascii=False,
            )
        )
        return

    run_gui()


if __name__ == "__main__":
    main()
