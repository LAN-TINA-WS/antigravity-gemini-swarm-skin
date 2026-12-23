import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path

import patch_backend
import patch_frontend
import patch_hive

SKIN_VERSION = "1.2.0"
GEMINI_MARKER = "GEMINI_SWARM_SKIN_V1"

SPRITE_OPT_SIZE = 144
SPRITE_OPT_FRAMES = 16
SPRITE_OPT_QUALITY = 85
SPRITE_OPT_METHOD = 4
SPRITE_OPT_PROFILE = f"s{SPRITE_OPT_SIZE}_f{SPRITE_OPT_FRAMES}_q{SPRITE_OPT_QUALITY}_m{SPRITE_OPT_METHOD}"
ARCHIVE_RETENTION_CAP = 5

ROOT = Path(__file__).resolve().parent
ASSETS_FINAL = ROOT / "assets" / "final"
ASSETS_READY = ROOT / "assets" / "sprites_ready"
ASSETS_LOGO = ROOT / "assets" / "logo.png"
SPRITE_OPT_DIR = ROOT / "staging" / "sprites_opt"
BUILTIN_SWARM = Path.home() / ".gemini" / "antigravity" / "builtin" / "plugins" / "swarm"
BUILTIN_SWARM_SKILL = Path.home() / ".gemini" / "antigravity" / "builtin" / "skills" / "native_swarm"
BACKUP_DIR = ROOT / "backup" / "builtin_swarm_original"
BACKUP_META = ROOT / "backup" / "backup_meta.json"
SKILL_BACKUP_DIR = ROOT / "backup" / "builtin_native_swarm_skill_original"
SKILL_BACKUP_META = ROOT / "backup" / "native_swarm_skill_backup_meta.json"
PLUGIN_SRC = ROOT / "plugin-src"
USER_PLUGIN_DIR = Path.home() / ".gemini" / "config" / "plugins" / "gemini-swarm"

PATCHED_BOARD_RELS = (
    "sidecars/swarm_board/main.mjs",
    "sidecars/swarm_board/board_cache.mjs",
    "sidecars/swarm_board/narrator_bootstrap.js",
    "sidecars/swarm_board/hive.js",
    "sidecars/swarm_board/hive.css",
    "sidecars/swarm_board/app.js",
    "sidecars/swarm_board/index.html",
)
REQUIRED_CORE_RELS = (
    "sidecars/swarm_board/main.mjs",
    "sidecars/swarm_board/hive.js",
    "sidecars/swarm_board/hive.css",
    "sidecars/swarm_board/app.js",
    "sidecars/swarm_board/index.html",
)
ALL_SKIN_MARKERS = (
    GEMINI_MARKER,
    patch_backend.MAIN_PATCH_MARKER,
    patch_backend.BOARD_CACHE_PATCH_MARKER,
    patch_backend.NARRATOR_PATCH_MARKER,
    patch_frontend.FRONTEND_FIX_MARKER,
    patch_frontend.FRONTEND_P3_MARKER,
    patch_frontend.HTML_FIX_MARKER,
)
TEXT_SCAN_SUFFIXES = {".js", ".mjs", ".cjs", ".css", ".html", ".json", ".md", ".txt"}


def _configure_stdio_utf8() -> None:
    for stream in (sys.stdout, sys.stderr):
        if stream is not None and hasattr(stream, "reconfigure"):
            try:
                stream.reconfigure(encoding="utf-8", errors="replace")
            except Exception:
                pass


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def _atomic_write_text(path: Path, content: str, encoding: str = "utf-8", newline: str | None = "\n") -> None:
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


def _atomic_copy(src: Path, dst: Path) -> None:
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


def _atomic_dir_swap(staged_dir: Path, target_dir: Path) -> None:
    """Replace target_dir with staged_dir safely on Windows with rollback."""
    old_dir = target_dir.with_name(f".{target_dir.name}.old_{os.getpid()}_{int(time.time() * 1000)}")
    moved_old = False
    try:
        if target_dir.exists():
            os.replace(target_dir, old_dir)
            moved_old = True
        os.replace(staged_dir, target_dir)
    except BaseException:
        if moved_old and not target_dir.exists() and old_dir.exists():
            try:
                os.replace(old_dir, target_dir)
            except OSError:
                pass
        raise
    if moved_old and old_dir.exists():
        shutil.rmtree(old_dir, ignore_errors=True)


def _unique_archive_pair(parent: Path, dir_prefix: str, meta_prefix: str) -> tuple[Path, Path]:
    base_ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    for idx in range(1000):
        tag = base_ts if idx == 0 else f"{base_ts}_{idx}"
        arch_dir = parent / f"{dir_prefix}_{tag}"
        arch_meta = parent / f"{meta_prefix}_{tag}.json"
        if not arch_dir.exists() and not arch_meta.exists():
            return arch_dir, arch_meta
    raise RuntimeError(f"Could not allocate unique archive path under {parent}")


def _prune_archives(parent: Path, dir_prefix: str, meta_prefix: str, keep: int = ARCHIVE_RETENTION_CAP) -> list[str]:
    """Keep the newest `keep` archived backup dirs (and matching meta JSONs); remove older ones."""
    if keep < 1 or not parent.exists():
        return []
    dirs = [p for p in parent.glob(f"{dir_prefix}_*") if p.is_dir()]
    if len(dirs) <= keep:
        return []
    # Sort newest first by mtime, tie-breaking by directory name (timestamp tag)
    dirs.sort(key=lambda p: (p.stat().st_mtime_ns, p.name), reverse=True)
    removed: list[str] = []
    prefix_head = f"{dir_prefix}_"
    for old_dir in dirs[keep:]:
        tag = old_dir.name[len(prefix_head):]
        shutil.rmtree(old_dir, ignore_errors=True)
        old_meta = parent / f"{meta_prefix}_{tag}.json"
        if old_meta.exists():
            try:
                old_meta.unlink()
            except OSError:
                pass
        removed.append(old_dir.name)
    return removed


def _sync_dir_mirror(src_dir: Path, dst_dir: Path) -> None:
    """Atomically mirror src_dir into dst_dir and remove stale files/empty dirs."""
    dst_dir.mkdir(parents=True, exist_ok=True)
    expected: set[str] = set()
    for p in sorted(src_dir.rglob("*")):
        if not p.is_file():
            continue
        rel = p.relative_to(src_dir).as_posix()
        expected.add(rel)
        _atomic_copy(p, dst_dir / rel)
    for p in sorted(dst_dir.rglob("*"), reverse=True):
        if p.is_file():
            rel = p.relative_to(dst_dir).as_posix()
            if rel not in expected:
                p.unlink()
        elif p.is_dir():
            try:
                p.rmdir()
            except OSError:
                pass


def _is_extra_skin_artifact(rel_posix: str) -> bool:
    return (
        rel_posix == ".gemini_skin_applied.json"
        or rel_posix == "assets/logo.png"
        or rel_posix.startswith("sidecars/swarm_board/sprites/")
    )


def _contains_skin_marker(text: str) -> bool:
    return any(m in text for m in ALL_SKIN_MARKERS)


def _detect_host_app_version() -> str:
    try:
        import host_theme_injector as hi
        if hi.ASAR_PATH.exists():
            return hi.get_asar_app_version(hi.ASAR_PATH)
    except Exception:
        pass
    return "unknown"


def _scan_live_swarm_cleanliness() -> dict:
    """Inspect BUILTIN_SWARM thoroughly to prevent backup poisoning and catch delta upgrades."""
    skinned_rels: set[str] = set()
    missing_core: list[str] = []
    live_official: dict[str, str] = {}

    for rel in REQUIRED_CORE_RELS:
        if not (BUILTIN_SWARM / rel).is_file():
            missing_core.append(rel)

    pjson = BUILTIN_SWARM / "plugin.json"
    plugin_logo_skinned = False
    if pjson.is_file():
        try:
            if json.loads(pjson.read_text(encoding="utf-8")).get("logo") == "assets/logo.png":
                plugin_logo_skinned = True
                skinned_rels.add("plugin.json")
        except Exception:
            pass

    for p in sorted(BUILTIN_SWARM.rglob("*")):
        if not p.is_file():
            continue
        rel = p.relative_to(BUILTIN_SWARM).as_posix()
        if _is_extra_skin_artifact(rel):
            continue
        live_official[rel] = sha256_file(p)
        if rel in PATCHED_BOARD_RELS or p.suffix.lower() in TEXT_SCAN_SUFFIXES:
            txt = p.read_text(encoding="utf-8", errors="replace")
            if _contains_skin_marker(txt):
                skinned_rels.add(rel)

    has_applied_marker = (BUILTIN_SWARM / ".gemini_skin_applied.json").exists()
    logo_svg = BUILTIN_SWARM / "assets" / "logo.svg"
    logo_svg_ok = logo_svg.is_file() and "<title>swarm</title>" in logo_svg.read_text(encoding="utf-8", errors="replace")

    return {
        "live_official": live_official,
        "skinned_rels": sorted(skinned_rels),
        "missing_core": missing_core,
        "plugin_logo_skinned": plugin_logo_skinned,
        "has_applied_marker": has_applied_marker,
        "logo_svg_ok": logo_svg_ok,
        "official_files_clean": not missing_core and not skinned_rels,
        "strict_clean": not missing_core and not skinned_rels and not has_applied_marker,
    }


def ensure_original_backup(refresh_if_updated: bool = True) -> dict:
    """Create or version-refresh an immutable backup of the unmodified builtin swarm plugin."""
    if not BUILTIN_SWARM.exists():
        if BACKUP_DIR.exists() and BACKUP_META.exists():
            meta = json.loads(BACKUP_META.read_text(encoding="utf-8"))
            meta["_refreshed"] = False
            return meta
        raise FileNotFoundError(f"Builtin swarm directory not found: {BUILTIN_SWARM}")

    scan = _scan_live_swarm_cleanliness()
    live_official = scan["live_official"]
    skinned_rels = set(scan["skinned_rels"])

    if BACKUP_DIR.exists() and BACKUP_META.exists():
        meta = json.loads(BACKUP_META.read_text(encoding="utf-8"))
        backed_files = meta.get("files", {})

        # Detect per-file upstream drift EVEN when other files are currently skinned!
        unskinned_drifted = sorted(
            rel
            for rel in (set(backed_files) | set(live_official))
            if rel not in skinned_rels and backed_files.get(rel) != live_official.get(rel)
        )

        if skinned_rels:
            if unskinned_drifted:
                raise RuntimeError(
                    "Detected partial/delta upstream update in builtin swarm while skin files are still present! "
                    f"Drifted official files: {', '.join(unskinned_drifted[:6])}; "
                    f"still-skinned files: {', '.join(sorted(skinned_rels)[:6])}. "
                    "Aborting to prevent backup poisoning or silent downgrade; restore or reinstall clean official swarm first."
                )
            meta["_refreshed"] = False
            print(
                f"[BACKUP] Existing immutable backup verified ({len(backed_files)} files, created {meta.get('created_at')})",
                flush=True,
            )
            return meta

        if not refresh_if_updated or not scan["official_files_clean"]:
            meta["_refreshed"] = False
            print(
                f"[BACKUP] Existing immutable backup verified ({len(backed_files)} files, created {meta.get('created_at')})",
                flush=True,
            )
            return meta

        changed_official = sorted(
            rel for rel in (set(backed_files) | set(live_official)) if backed_files.get(rel) != live_official.get(rel)
        )
        if not changed_official:
            meta["_refreshed"] = False
            print(
                f"[BACKUP] Existing immutable backup verified ({len(backed_files)} files, created {meta.get('created_at')})",
                flush=True,
            )
            return meta

        # Validate BEFORE archiving old backup so failed checks never pollute backup/
        if not scan["logo_svg_ok"]:
            raise RuntimeError(
                "Builtin swarm logo.svg does not match original pixel bee SVG! Aborting backup refresh before archiving."
            )
        if scan["has_applied_marker"]:
            print(
                "[BACKUP] All official swarm files are clean and upgraded (ignoring leftover .gemini_skin_applied.json).",
                flush=True,
            )

        arch_dir, arch_meta = _unique_archive_pair(BACKUP_DIR.parent, "builtin_swarm_original_prev", "backup_meta_prev")
        shutil.copytree(BACKUP_DIR, arch_dir)
        _atomic_copy(BACKUP_META, arch_meta)
        pruned = _prune_archives(BACKUP_DIR.parent, "builtin_swarm_original_prev", "backup_meta_prev")
        print(
            f"[BACKUP] Detected newer official builtin swarm ({len(changed_official)} changed: {', '.join(changed_official[:6])})! "
            f"Archived old backup -> {arch_dir}"
            + (f" (pruned {len(pruned)} old archive(s))" if pruned else ""),
            flush=True,
        )
    else:
        # Initial backup creation requires strict cleanliness (no markers, no plugin.json logo override, no applied marker)
        if not scan["strict_clean"]:
            raise RuntimeError(
                "Builtin swarm already appears modified and no original backup exists! "
                f"(skinned={scan['skinned_rels']}, missing={scan['missing_core']}, marker={scan['has_applied_marker']})"
            )
        if not scan["logo_svg_ok"]:
            raise RuntimeError("Builtin swarm logo.svg does not match original pixel bee SVG! Aborting backup creation.")

    # Stage new backup into a sibling temp directory, verify every SHA-256, then swap atomically
    BACKUP_DIR.parent.mkdir(parents=True, exist_ok=True)
    staged_dir = Path(tempfile.mkdtemp(dir=str(BACKUP_DIR.parent), prefix=".tmp_swarm_backup_"))
    try:
        files_hash: dict[str, str] = {}
        for rel in sorted(live_official):
            src = BUILTIN_SWARM / rel
            dst = staged_dir / rel
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, dst)
            h = sha256_file(dst)
            if h != live_official[rel]:
                raise RuntimeError(f"Backup staging verification mismatch for {rel}")
            files_hash[rel] = h

        meta = {
            "created_at": datetime.now().isoformat(timespec="seconds"),
            "app_version": _detect_host_app_version(),
            "source": str(BUILTIN_SWARM),
            "file_count": len(files_hash),
            "files": files_hash,
        }
        _atomic_dir_swap(staged_dir, BACKUP_DIR)
        _atomic_write_text(BACKUP_META, json.dumps(meta, indent=2, ensure_ascii=False) + "\n", encoding="utf-8", newline="\n")
    except BaseException:
        shutil.rmtree(staged_dir, ignore_errors=True)
        raise

    meta["_refreshed"] = True
    print(f"[BACKUP] Created clean official swarm backup: {len(files_hash)} files -> {BACKUP_DIR}", flush=True)
    return meta


# --- Delegated patcher entry points (exported for compatibility) ---
def patch_main_mjs(src_text: str, skin_version: str = SKIN_VERSION) -> str:
    return patch_backend.patch_main_mjs(src_text, skin_version=skin_version)


def patch_board_cache_mjs(src_text: str) -> str:
    return patch_backend.patch_board_cache_mjs(src_text)


def patch_narrator_bootstrap_js(src_text: str) -> str:
    return patch_backend.patch_narrator_bootstrap_js(src_text)


def patch_hive_js(src_text: str, default_palette: str = "prism") -> str:
    return patch_hive.patch_hive_js(src_text, default_palette=default_palette)


def patch_hive_css(src_text: str) -> str:
    return patch_hive.patch_hive_css(src_text)


def patch_app_js(src_text: str) -> str:
    return patch_frontend.patch_app_js(src_text)


def patch_index_html(src_text: str) -> str:
    return patch_frontend.patch_index_html(src_text)


def _sample_animation_frames(frames: list, orig_durations: list[int], target_frames: int) -> tuple[list, list[int]]:
    orig_n = len(frames)
    if orig_n == 0:
        raise ValueError("Animated image contains 0 frames")
    total_ms = sum(d if d and d > 0 else 40 for d in orig_durations)
    if orig_n <= target_frames:
        durs = [d if d and d > 0 else 40 for d in orig_durations]
        return frames, durs
    indices = [round(i * orig_n / target_frames) % orig_n for i in range(target_frames)]
    cum = [round((i + 1) * total_ms / target_frames) for i in range(target_frames)]
    out_durs = [cum[0]] + [cum[i] - cum[i - 1] for i in range(1, target_frames)]
    return [frames[idx] for idx in indices], out_durs


def _optimize_single_sprite(src: Path, out_path: Path, ext: str) -> None:
    """Optimize one master sprite from assets/final (read-only) into cache out_path atomically."""
    from PIL import Image, ImageSequence

    out_path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(dir=str(out_path.parent), prefix=f".{out_path.name}.", suffix=ext)
    os.close(fd)
    tmp_path = Path(tmp_name)
    target_sz = (SPRITE_OPT_SIZE, SPRITE_OPT_SIZE)
    try:
        if ext == ".png":
            with Image.open(src) as im:
                out_im = im.convert("RGBA").resize(target_sz, Image.Resampling.LANCZOS)
                out_im.save(tmp_path, format="PNG", optimize=True)
        elif ext == ".webp":
            with Image.open(src) as im:
                frames = []
                durs = []
                for f in ImageSequence.Iterator(im):
                    frames.append(f.convert("RGBA").copy())
                    durs.append(int(f.info.get("duration", 40) or 40))
            sampled, out_durs = _sample_animation_frames(frames, durs, SPRITE_OPT_FRAMES)
            resized = [fr.resize(target_sz, Image.Resampling.LANCZOS) for fr in sampled]
            resized[0].save(
                tmp_path,
                format="WEBP",
                save_all=True,
                append_images=resized[1:],
                duration=out_durs,
                loop=0,
                quality=SPRITE_OPT_QUALITY,
                method=SPRITE_OPT_METHOD,
                background=(0, 0, 0, 0),
                minimize_size=True,
            )
        elif ext == ".gif":
            with Image.open(src) as im:
                frames = []
                durs = []
                for f in ImageSequence.Iterator(im):
                    frames.append(f.convert("RGBA").copy())
                    durs.append(int(f.info.get("duration", 40) or 40))
            sampled, out_durs = _sample_animation_frames(frames, durs, SPRITE_OPT_FRAMES)
            pal_frames = []
            for fr in sampled:
                rs = fr.resize(target_sz, Image.Resampling.LANCZOS)
                alpha = rs.getchannel("A")
                q = rs.convert("RGB").quantize(colors=255, method=Image.Quantize.FASTOCTREE, dither=Image.Dither.NONE)
                mask = alpha.point(lambda a: 255 if a < 128 else 0)
                q.paste(255, mask)
                pal_frames.append(q)
            pal_frames[0].save(
                tmp_path,
                format="GIF",
                save_all=True,
                append_images=pal_frames[1:],
                duration=out_durs,
                loop=0,
                transparency=255,
                disposal=2,
                optimize=True,
            )
        else:
            shutil.copy2(src, tmp_path)
        os.replace(tmp_path, out_path)
    except BaseException:
        try:
            tmp_path.unlink(missing_ok=True)
        except OSError:
            pass
        raise


def _resolve_logo_png() -> Path:
    """Resolve star-catgirl logo.png from assets/final (dev) or assets/logo.png (release pack)."""
    for cand in (ASSETS_FINAL / "logo.png", ASSETS_LOGO):
        if cand.is_file():
            return cand
    raise FileNotFoundError(f"Star-catgirl logo.png not found in {ASSETS_FINAL} or {ASSETS_LOGO}")


def _collect_ready_sprites() -> list[tuple[str, Path]]:
    """List pre-optimized 91 runtime sprites (13 idle.png + 78 .webp) under assets/sprites_ready/."""
    if not ASSETS_READY.is_dir():
        return []
    roles = ("queen", *(f"c{i:02d}" for i in range(12)))
    states = ("working", "waiting", "resting", "needs_you", "stuck", "done")
    items: list[tuple[str, Path]] = []
    for role in roles:
        prefix = "queen" if role == "queen" else f"workers/{role}"
        idle = ASSETS_READY / prefix / "idle.png"
        if not idle.is_file():
            return []
        items.append((f"{prefix}/idle.png", idle))
        for st in states:
            fp = ASSETS_READY / prefix / f"{st}.webp"
            if not fp.is_file():
                return []
            items.append((f"{prefix}/{st}.webp", fp))
    return items


def _collect_master_sprites(include_gif: bool = False) -> list[tuple[str, Path]]:
    """List (rel_posix, master_path) from assets/final without modifying assets/final."""
    allowed_exts = (".png", ".webp", ".gif") if include_gif else (".png", ".webp")
    items: list[tuple[str, Path]] = []
    for f in sorted((ASSETS_FINAL / "queen").iterdir()):
        if f.is_file() and f.suffix.lower() in allowed_exts:
            items.append((f"queen/{f.name}", f))
    w_src = ASSETS_FINAL / "workers"
    for i in range(12):
        cid = f"c{i:02d}"
        for f in sorted((w_src / cid).iterdir()):
            if f.is_file() and f.suffix.lower() in allowed_exts:
                items.append((f"workers/{cid}/{f.name}", f))
    return items


def ensure_optimized_sprites(include_gif: bool = False) -> tuple[Path, list[str], int, int]:
    """
    Build/reuse cached 144x144 ~16 FPS sprites under staging/sprites_opt/<profile>/.
    Keyed by source SHA-256 + profile; NEVER touches assets/final/.
    Returns (cache_root, rel_list, built_count, cached_count).
    """
    cache_root = SPRITE_OPT_DIR / SPRITE_OPT_PROFILE
    cache_root.mkdir(parents=True, exist_ok=True)
    manifest_path = cache_root / "cache_manifest.json"
    manifest: dict = {}
    if manifest_path.is_file():
        try:
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        except Exception:
            manifest = {}
    entries: dict = manifest.get("entries", {}) if manifest.get("profile") == SPRITE_OPT_PROFILE else {}

    master_items = _collect_master_sprites(include_gif=include_gif)
    to_build: list[tuple[str, Path, Path, str]] = []
    src_hashes: dict[str, str] = {}
    cached_count = 0

    for rel, src in master_items:
        src_sha = sha256_file(src)
        src_hashes[rel] = src_sha
        out_path = cache_root / rel
        rec = entries.get(rel)
        if (
            isinstance(rec, dict)
            and rec.get("src_sha256") == src_sha
            and rec.get("profile") == SPRITE_OPT_PROFILE
            and out_path.is_file()
            and out_path.stat().st_size > 0
        ):
            cached_count += 1
        else:
            to_build.append((rel, src, out_path, src.suffix.lower()))

    if to_build:
        workers = min(8, os.cpu_count() or 4, len(to_build))
        with ThreadPoolExecutor(max_workers=workers) as pool:
            futs = [pool.submit(_optimize_single_sprite, src, out_p, ext) for _, src, out_p, ext in to_build]
            for fut in futs:
                fut.result()
        for rel, _, out_p, _ in to_build:
            entries[rel] = {
                "profile": SPRITE_OPT_PROFILE,
                "src_sha256": src_hashes[rel],
                "out_sha256": sha256_file(out_p),
                "size": out_p.stat().st_size,
            }
        manifest = {
            "profile": SPRITE_OPT_PROFILE,
            "size": SPRITE_OPT_SIZE,
            "frames": SPRITE_OPT_FRAMES,
            "quality": SPRITE_OPT_QUALITY,
            "method": SPRITE_OPT_METHOD,
            "updated_at": datetime.now().isoformat(timespec="seconds"),
            "entries": entries,
        }
        _atomic_write_text(manifest_path, json.dumps(manifest, indent=2, ensure_ascii=False) + "\n", encoding="utf-8", newline="\n")

    return cache_root, [rel for rel, _ in master_items], len(to_build), cached_count


def copy_sprites(dst_sprites: Path, include_gif: bool = False) -> int:
    """Deploy optimized 144x144 runtime sprites (zero-Pillow via assets/sprites_ready or built from assets/final)."""
    if dst_sprites.exists():
        shutil.rmtree(dst_sprites)
    dst_sprites.mkdir(parents=True, exist_ok=True)

    has_master = (ASSETS_FINAL / "queen").is_dir() and (ASSETS_FINAL / "workers").is_dir()
    if not include_gif and not has_master:
        ready_items = _collect_ready_sprites()
        if not ready_items:
            raise FileNotFoundError(
                f"Neither raw master sprites ({ASSETS_FINAL}) nor pre-optimized sprite pack ({ASSETS_READY}) found."
            )
        total_bytes = 0
        for rel, src in ready_items:
            dst = dst_sprites / rel
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, dst)
            total_bytes += dst.stat().st_size
        print(
            f"[SPRITES] Deployed {len(ready_items)} pre-optimized {SPRITE_OPT_SIZE}px/{SPRITE_OPT_FRAMES}fps sprites "
            f"({total_bytes / (1024 * 1024):.2f} MiB; zero-Pillow ready pack)",
            flush=True,
        )
        return len(ready_items)

    cache_root, rels, built, cached = ensure_optimized_sprites(include_gif=include_gif)
    total_bytes = 0
    for rel in rels:
        src = cache_root / rel
        dst = dst_sprites / rel
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, dst)
        total_bytes += dst.stat().st_size
    print(
        f"[SPRITES] Deployed {len(rels)} optimized {SPRITE_OPT_SIZE}px/{SPRITE_OPT_FRAMES}fps sprites "
        f"({total_bytes / (1024 * 1024):.2f} MiB; {built} built, {cached} cached, gif={'on' if include_gif else 'off'})",
        flush=True,
    )
    return len(rels)


def _merge_standalone_sidecar_json(orig_path: Path) -> dict:
    """Preserve all upstream sidecar.json fields (including ${flag:enable-swarm-*}) while customizing display labels."""
    cfg = json.loads(orig_path.read_text(encoding="utf-8"))
    cfg["display_name"] = "Gemini Swarm"
    cfg["description"] = "Live Swarm UI with rainbow Gemini Catgirl coordinator & 12-color workers (25 FPS 6-state animations)."
    ui_cfg = cfg.get("ui_config")
    if isinstance(ui_cfg, dict):
        ui_cfg["display_name"] = "Gemini Swarm"
        views = ui_cfg.get("views")
        if isinstance(views, list):
            for v in views:
                if isinstance(v, dict) and v.get("path") == "/":
                    v["title"] = "Gemini Swarm"
    return cfg


def _verify_built_plugin_tree(stage_root: Path) -> None:
    """Post-patch verification gate: node --check on all JS/MJS, JSON parse check, LF & marker checks."""
    board_dir = stage_root / "sidecars" / "swarm_board"
    for json_path in (stage_root / "plugin.json", board_dir / "sidecar.json", board_dir / "package.json"):
        if not json_path.is_file():
            raise RuntimeError(f"Built plugin missing required JSON: {json_path}")
        json.loads(json_path.read_text(encoding="utf-8"))

    js_targets = [
        board_dir / name
        for name in ("main.mjs", "board_cache.mjs", "narrator_bootstrap.js", "hive.js", "app.js")
        if (board_dir / name).is_file()
    ]
    for fp in js_targets:
        raw = fp.read_bytes()
        if b"\r" in raw:
            raise RuntimeError(f"Built JS/MJS file contains CRLF bytes: {fp.name}")
        if GEMINI_MARKER.encode("utf-8") not in raw:
            raise RuntimeError(f"Built JS/MJS file missing {GEMINI_MARKER}: {fp.name}")
        res = subprocess.run(
            ["node", "--check", str(fp)],
            capture_output=True,
            text=True,
            timeout=15,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        if res.returncode != 0:
            raise RuntimeError(f"node --check failed for {fp.name}:\n{res.stderr}")

    hive_css = board_dir / "hive.css"
    css_raw = hive_css.read_bytes()
    if b"\r" in css_raw:
        raise RuntimeError("Built hive.css contains CRLF bytes")
    if GEMINI_MARKER.encode("utf-8") not in css_raw:
        raise RuntimeError(f"Built hive.css missing {GEMINI_MARKER}")

    index_html = board_dir / "index.html"
    html_raw = index_html.read_bytes()
    if b"\r" in html_raw:
        raise RuntimeError("Built index.html contains CRLF bytes")
    if patch_frontend.HTML_FIX_MARKER.encode("utf-8") not in html_raw or GEMINI_MARKER.encode("utf-8") not in html_raw:
        raise RuntimeError(f"Built index.html missing {patch_frontend.HTML_FIX_MARKER} / {GEMINI_MARKER}")
    if b"onload=" in html_raw.lower():
        raise RuntimeError("Built index.html still contains inline onload= handler")


def build_plugin_src(default_palette: str = "prism", include_gif: bool = False) -> None:
    if not BACKUP_DIR.exists():
        raise FileNotFoundError(f"Original swarm backup not found: {BACKUP_DIR}")

    stage_root = Path(tempfile.mkdtemp(dir=str(ROOT), prefix=".tmp_plugin_src_"))
    try:
        # Start from immutable original backup so builds are 100% reproducible
        shutil.copytree(BACKUP_DIR, stage_root, dirs_exist_ok=True)

        # 1. Plugin metadata & logo for standalone plugin (gemini-swarm)
        assets_dir = stage_root / "assets"
        assets_dir.mkdir(parents=True, exist_ok=True)
        shutil.copy2(_resolve_logo_png(), assets_dir / "logo.png")

        plugin_json = {
            "name": "gemini-swarm",
            "displayName": "Gemini Swarm",
            "version": SKIN_VERSION,
            "description": "Gemini Catgirl skin for Swarm UI: rainbow queen coordinator + 12-color workers with 25 FPS 6-state animated sprites.",
            "logo": "assets/logo.png",
        }
        _atomic_write_text(
            stage_root / "plugin.json",
            json.dumps(plugin_json, indent=2, ensure_ascii=False) + "\n",
            encoding="utf-8",
            newline="\n",
        )

        readme = (
            "# Gemini Swarm UI Skin\n\n"
            "Custom Antigravity Swarm UI sidecar plugin featuring the rainbow Gemini Catgirl coordinator "
            "and 12-color Gemini Catgirl workers with 25 FPS animated 6-state sprites (Working, Waiting, Resting, Needs You, Stuck, Done).\n\n"
            "- Toggle between **Gemini 娘** and **原版蜜蜂** anytime from the panel header.\n"
            "- Toggle between **极光** (Aurora) and **虹彩** (Prism Catgirl) palette live from the panel header.\n"
            "- Switch between **WebP** (8-bit smooth alpha) and **GIF** live inside the panel.\n"
        )
        _atomic_write_text(stage_root / "README.md", readme, encoding="utf-8", newline="\n")

        # 2. Patch all 6 swarm_board files via modular patchers (strict LF output)
        board_dir = stage_root / "sidecars" / "swarm_board"
        _atomic_write_text(
            board_dir / "main.mjs",
            patch_main_mjs((board_dir / "main.mjs").read_text(encoding="utf-8"), skin_version=SKIN_VERSION),
            encoding="utf-8",
            newline="\n",
        )
        if (board_dir / "board_cache.mjs").is_file():
            _atomic_write_text(
                board_dir / "board_cache.mjs",
                patch_board_cache_mjs((board_dir / "board_cache.mjs").read_text(encoding="utf-8")),
                encoding="utf-8",
                newline="\n",
            )
        if (board_dir / "narrator_bootstrap.js").is_file():
            _atomic_write_text(
                board_dir / "narrator_bootstrap.js",
                patch_narrator_bootstrap_js((board_dir / "narrator_bootstrap.js").read_text(encoding="utf-8")),
                encoding="utf-8",
                newline="\n",
            )
        _atomic_write_text(
            board_dir / "hive.js",
            patch_hive_js((board_dir / "hive.js").read_text(encoding="utf-8"), default_palette=default_palette),
            encoding="utf-8",
            newline="\n",
        )
        _atomic_write_text(
            board_dir / "app.js",
            patch_app_js((board_dir / "app.js").read_text(encoding="utf-8")),
            encoding="utf-8",
            newline="\n",
        )
        _atomic_write_text(
            board_dir / "hive.css",
            patch_hive_css((board_dir / "hive.css").read_text(encoding="utf-8")),
            encoding="utf-8",
            newline="\n",
        )
        _atomic_write_text(
            board_dir / "index.html",
            patch_index_html((board_dir / "index.html").read_text(encoding="utf-8")),
            encoding="utf-8",
            newline="\n",
        )

        # 3. Merge official sidecar.json instead of blind overwrite (preserves ${flag:enable-swarm-*} & upstream keys)
        sidecar_cfg = _merge_standalone_sidecar_json(BACKUP_DIR / "sidecars" / "swarm_board" / "sidecar.json")
        _atomic_write_text(
            board_dir / "sidecar.json",
            json.dumps(sidecar_cfg, indent=2, ensure_ascii=False) + "\n",
            encoding="utf-8",
            newline="\n",
        )

        # 4. Copy optimized runtime sprites (91 WebP+PNG by default; optional GIF via include_gif=True)
        n_sprites = copy_sprites(board_dir / "sprites", include_gif=include_gif)

        # 5. Post-patch syntax, LF, marker & JSON verification gate before swapping into PLUGIN_SRC
        _verify_built_plugin_tree(stage_root)
        _atomic_dir_swap(stage_root, PLUGIN_SRC)
        print(f"[BUILD] plugin-src built & verified cleanly ({n_sprites} sprites, v{SKIN_VERSION}, palette={default_palette}) -> {PLUGIN_SRC}", flush=True)
    except BaseException:
        shutil.rmtree(stage_root, ignore_errors=True)
        raise


def _patch_skill_frontmatter_logo(md_text: str, new_logo: str = "logo.png") -> str:
    """Replace `logo: ...` strictly inside the leading YAML frontmatter of SKILL.md."""
    m = re.match(r"^(---\r?\n)(.*?)(\r?\n---\r?\n)", md_text, re.DOTALL)
    if not m:
        raise RuntimeError("SKILL.md missing valid YAML frontmatter")
    head, body, tail = m.group(1), m.group(2), m.group(3)
    new_body, count = re.subn(r"^([ \t]*logo:[ \t]*)([^\r\n]+)$", rf"\g<1>{new_logo}", body, count=1, flags=re.MULTILINE)
    if count != 1:
        raise RuntimeError("Could not locate `logo:` entry inside native_swarm/SKILL.md frontmatter")
    return head + new_body + tail + md_text[m.end():]


def _get_skill_frontmatter_logo(md_text: str) -> str | None:
    m = re.match(r"^---\r?\n(.*?)\r?\n---\r?\n", md_text, re.DOTALL)
    if not m:
        return None
    lm = re.search(r"^[ \t]*logo:[ \t]*([^\r\n]+)$", m.group(1), flags=re.MULTILINE)
    return lm.group(1).strip() if lm else None


def ensure_skill_backup(refresh_if_updated: bool = True) -> dict:
    """Create or version-refresh an immutable backup of builtin/skills/native_swarm."""
    if not BUILTIN_SWARM_SKILL.exists():
        if SKILL_BACKUP_DIR.exists() and SKILL_BACKUP_META.exists():
            meta = json.loads(SKILL_BACKUP_META.read_text(encoding="utf-8"))
            meta["_refreshed"] = False
            return meta
        raise FileNotFoundError(f"Builtin native_swarm skill directory not found: {BUILTIN_SWARM_SKILL}")

    skill_md = BUILTIN_SWARM_SKILL / "SKILL.md"
    logo_svg = BUILTIN_SWARM_SKILL / "logo.svg"
    cur_logo = _get_skill_frontmatter_logo(skill_md.read_text(encoding="utf-8", errors="replace")) if skill_md.exists() else None
    live_is_clean = skill_md.is_file() and logo_svg.is_file() and cur_logo == "logo.svg"

    live_official: dict[str, str] = {}
    for p in sorted(BUILTIN_SWARM_SKILL.rglob("*")):
        if not p.is_file():
            continue
        rel = p.relative_to(BUILTIN_SWARM_SKILL).as_posix()
        if rel == "logo.png":
            continue
        live_official[rel] = sha256_file(p)

    if SKILL_BACKUP_DIR.exists() and SKILL_BACKUP_META.exists():
        meta = json.loads(SKILL_BACKUP_META.read_text(encoding="utf-8"))
        backed_files = meta.get("files", {})
        if not live_is_clean:
            # Check for upstream drift on unskinned files (everything except SKILL.md)
            unskinned_drifted = sorted(
                rel
                for rel in (set(backed_files) | set(live_official))
                if rel != "SKILL.md" and backed_files.get(rel) != live_official.get(rel)
            )
            if unskinned_drifted:
                raise RuntimeError(
                    f"Detected partial upstream update in native_swarm skill ({', '.join(unskinned_drifted)}) while SKILL.md is skinned!"
                )
            meta["_refreshed"] = False
            return meta

        if not refresh_if_updated:
            meta["_refreshed"] = False
            return meta

        changed = sorted(
            rel for rel in (set(backed_files) | set(live_official)) if backed_files.get(rel) != live_official.get(rel)
        )
        if not changed:
            meta["_refreshed"] = False
            return meta

        arch_dir, arch_meta = _unique_archive_pair(
            SKILL_BACKUP_DIR.parent, "builtin_native_swarm_skill_original_prev", "native_swarm_skill_backup_meta_prev"
        )
        shutil.copytree(SKILL_BACKUP_DIR, arch_dir)
        _atomic_copy(SKILL_BACKUP_META, arch_meta)
        pruned = _prune_archives(
            SKILL_BACKUP_DIR.parent, "builtin_native_swarm_skill_original_prev", "native_swarm_skill_backup_meta_prev"
        )
        print(
            f"[SKILL BACKUP] Detected newer official native_swarm skill ({', '.join(changed)}); archived -> {arch_dir}"
            + (f" (pruned {len(pruned)} old archive(s))" if pruned else ""),
            flush=True,
        )
    else:
        if not live_is_clean:
            raise RuntimeError("native_swarm skill already modified and no original backup exists!")

    SKILL_BACKUP_DIR.parent.mkdir(parents=True, exist_ok=True)
    staged_dir = Path(tempfile.mkdtemp(dir=str(SKILL_BACKUP_DIR.parent), prefix=".tmp_skill_backup_"))
    try:
        files_hash: dict[str, str] = {}
        for rel in sorted(live_official):
            src = BUILTIN_SWARM_SKILL / rel
            dst = staged_dir / rel
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, dst)
            h = sha256_file(dst)
            if h != live_official[rel]:
                raise RuntimeError(f"Skill backup staging verification mismatch for {rel}")
            files_hash[rel] = h

        meta = {
            "created_at": datetime.now().isoformat(timespec="seconds"),
            "app_version": _detect_host_app_version(),
            "source": str(BUILTIN_SWARM_SKILL),
            "file_count": len(files_hash),
            "files": files_hash,
        }
        _atomic_dir_swap(staged_dir, SKILL_BACKUP_DIR)
        _atomic_write_text(SKILL_BACKUP_META, json.dumps(meta, indent=2, ensure_ascii=False) + "\n", encoding="utf-8", newline="\n")
    except BaseException:
        shutil.rmtree(staged_dir, ignore_errors=True)
        raise

    meta["_refreshed"] = True
    print(f"[SKILL BACKUP] Created clean official /swarm skill backup: {len(files_hash)} files -> {SKILL_BACKUP_DIR}", flush=True)
    return meta


def verify_skill_backup() -> tuple[bool, str]:
    if not SKILL_BACKUP_DIR.exists() or not SKILL_BACKUP_META.exists():
        return False, "尚未创建 /swarm 指令图标原版备份（应用时自动创建）"
    try:
        meta = json.loads(SKILL_BACKUP_META.read_text(encoding="utf-8"))
        files = meta.get("files", {})
        if not files:
            return False, "/swarm 指令备份清单为空"
        for rel, expected in files.items():
            p = SKILL_BACKUP_DIR / rel
            if not p.exists():
                return False, f"/swarm 指令备份缺失: {rel}"
            if sha256_file(p) != expected:
                return False, f"/swarm 指令备份校验不匹配: {rel}"
        return True, f"完整无损（{len(files)} 项 · {meta.get('created_at', '?')}）"
    except Exception as e:
        return False, f"/swarm 指令备份校验异常: {e}"


def inspect_skill_logo_status() -> dict:
    if not BUILTIN_SWARM_SKILL.exists():
        return {"state": "missing", "detail": "未检测到 builtin/skills/native_swarm 目录"}
    skill_md = BUILTIN_SWARM_SKILL / "SKILL.md"
    logo_png = BUILTIN_SWARM_SKILL / "logo.png"
    cur_logo = _get_skill_frontmatter_logo(skill_md.read_text(encoding="utf-8", errors="replace")) if skill_md.exists() else None
    if cur_logo == "logo.png" and logo_png.exists():
        return {"state": "gemini", "detail": "已替换为星猫娘高清头像（/swarm 指令同步生效）"}
    if cur_logo == "logo.svg" and not logo_png.exists():
        return {"state": "original", "detail": "官方原版像素小蜜蜂"}
    return {"state": "partial", "detail": "图标状态不完整或已被 AGY 更新重置，建议重新应用"}


def apply_skill_logo(log=print) -> None:
    if not BUILTIN_SWARM_SKILL.exists():
        log("[跳过] 未找到 builtin/skills/native_swarm 目录，跳过 /swarm 指令图标替换。")
        return
    ensure_skill_backup(refresh_if_updated=True)
    ok, msg = verify_skill_backup()
    if not ok:
        raise RuntimeError(f"无法确认 /swarm 技能原版备份，已中止替换：{msg}")
    _atomic_copy(_resolve_logo_png(), BUILTIN_SWARM_SKILL / "logo.png")
    orig_md = (SKILL_BACKUP_DIR / "SKILL.md").read_text(encoding="utf-8")
    patched_md = _patch_skill_frontmatter_logo(orig_md, "logo.png")
    _atomic_write_text(BUILTIN_SWARM_SKILL / "SKILL.md", patched_md, encoding="utf-8", newline="\n")
    log("[完成] /swarm 斜杠指令图标已替换为星猫娘头像（原版 SKILL.md 与 logo.svg 已安全备份）！")


def restore_skill_logo(log=print) -> None:
    if not BUILTIN_SWARM_SKILL.exists():
        return
    ok, msg = verify_skill_backup()
    if not ok:
        log(f"[跳过] /swarm 技能原版备份不存在或未创建，跳过还原（{msg}）。")
        return
    meta = json.loads(SKILL_BACKUP_META.read_text(encoding="utf-8"))
    for rel, expected in meta["files"].items():
        src = SKILL_BACKUP_DIR / rel
        dst = BUILTIN_SWARM_SKILL / rel
        _atomic_copy(src, dst)
        if sha256_file(dst) != expected:
            raise RuntimeError(f"/swarm 技能还原校验失败：{rel}")
    extra_png = BUILTIN_SWARM_SKILL / "logo.png"
    if extra_png.exists():
        extra_png.unlink()
    log(f"[完成] /swarm 斜杠指令图标已 100% 字节级还原回原版像素小蜜蜂（{len(meta['files'])} 项校验通过）！")


def install_user_plugin() -> None:
    _sync_dir_mirror(PLUGIN_SRC, USER_PLUGIN_DIR)
    print(f"[INSTALL] Standalone plugin mirror-synced -> {USER_PLUGIN_DIR}", flush=True)


if __name__ == "__main__":
    import argparse

    _configure_stdio_utf8()
    ap = argparse.ArgumentParser()
    ap.add_argument("--palette", choices=["aurora", "prism"], default="prism")
    ap.add_argument("--include-gif", action="store_true", help="Also deploy downscaled GIF fallback sprites (omitted by default)")
    args = ap.parse_args()
    ensure_original_backup()
    build_plugin_src(default_palette=args.palette, include_gif=args.include_gif)
    install_user_plugin()
    print("[DONE] Build & standalone installation succeeded!", flush=True)
