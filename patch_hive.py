"""Pure-Python patchers for Swarm Board hive.js and hive.css (GEMINI_SWARM_SKIN_V1).

Exports:
    GEMINI_MARKER
    patch_hive_js(src_text: str, default_palette: str = "prism") -> str
    patch_hive_css(src_text: str) -> str

All patchers:
- Source Aurora & Prism palette tokens from `palette_tokens.py`.
- Preserve Unix LF line endings (no CRLF emission).
- Fail fast with clear RuntimeError if any anchor is missing or ambiguous.
- Are idempotent via GEMINI_MARKER (with `patch_hive_js` updating DEFAULT_PALETTE cleanly
  if re-invoked on already-patched input with a different default_palette).
"""

from __future__ import annotations

import json
import re

from palette_tokens import (
    DEFAULT_PALETTE,
    SWARM_PALETTES,
    build_swarm_palette_css,
    normalize_palette,
)

GEMINI_MARKER = "GEMINI_SWARM_SKIN_V1"


def _normalize_lf(text: str) -> str:
    return text.replace("\r\n", "\n").replace("\r", "\n")


def _replace_once(text: str, old: str, new: str, label: str) -> str:
    count = text.count(old)
    if count == 0:
        raise RuntimeError(f"Could not find anchor in hive patch: {label}")
    if count > 1:
        raise RuntimeError(f"Ambiguous anchor ({count} matches) in hive patch: {label}")
    return text.replace(old, new, 1)


def _build_svg_defs_js() -> str:
    defs_obj: dict[str, dict[str, str]] = {}
    for pal_key, pal_data in SWARM_PALETTES.items():
        defs_obj[pal_key] = {}
        for mode in ("dark", "light"):
            svg = pal_data["svg"][mode]
            stops = "".join(
                f'<stop offset="{off}" stop-color="{col}"/>'
                for off, col in svg["hex_stops"]
            )
            f1, f2 = svg["hub_glow"]
            defs_obj[pal_key][mode] = (
                f'<defs><linearGradient id="gm-hex-grad" x1="0%" y1="0%" x2="100%" y2="100%">{stops}</linearGradient>'
                f'<linearGradient id="gm-hub-glow" x1="0%" y1="0%" x2="100%" y2="100%">'
                f'<stop offset="0%" stop-color="{f1}"/><stop offset="100%" stop-color="{f2}"/>'
                f"</linearGradient></defs>"
            )
    return json.dumps(defs_obj, separators=(",", ":"))


def patch_hive_js(src_text: str, default_palette: str = DEFAULT_PALETTE) -> str:
    src_text = _normalize_lf(src_text)
    def_pal = normalize_palette(default_palette)
    if GEMINI_MARKER in src_text:
        return re.sub(
            r"(const DEFAULT_PALETTE = ')(?:aurora|prism)(';)",
            rf"\g<1>{def_pal}\g<2>",
            src_text,
            count=1,
        )

    # 1. Inject skin state, reduced-motion & locale-aware toolbar, backend probe (rev + dynamic formats + re-probe),
    #    unified memberArtState helper, and host theme observer right after `const hash = ...`
    hash_anchor = "  const hash = s => [...s].reduce((a,c)=>(a*31+c.charCodeAt(0))>>>0, 7);"
    svg_defs_json = _build_svg_defs_js()

    skin_helpers = r"""
  /* ---------- GEMINI_SWARM_SKIN_V1: Gemini Catgirl 6-state animated skin ---------- */
  const SKIN_MODE_KEY = 'gemini_swarm_skin_mode';
  const SKIN_FMT_KEY = 'gemini_swarm_skin_fmt';
  const SKIN_PAL_KEY = 'gemini_swarm_skin_palette';
  const SKIN_PAL_SRC_KEY = 'gemini_swarm_skin_palette_src';
  const DEFAULT_PALETTE = '__DEFAULT_PALETTE__';
  const GM_SVG_DEFS = __GM_SVG_DEFS__;
  const SKIN_TOK_VAL = (() => { try { return new URLSearchParams(location.search).get('token') || ''; } catch { return ''; } })();
  const SKIN_TOK = () => SKIN_TOK_VAL;
  const readPref = (k, def) => { try { return localStorage.getItem(k) || def; } catch { return def; } };
  const writePref = (k, v) => { try { localStorage.setItem(k, v); } catch {} };
  const initPalette = () => {
    const prevSrc = readPref(SKIN_PAL_SRC_KEY, '');
    if (prevSrc !== DEFAULT_PALETTE) {
      writePref(SKIN_PAL_SRC_KEY, DEFAULT_PALETTE);
      writePref(SKIN_PAL_KEY, DEFAULT_PALETTE);
      return DEFAULT_PALETTE;
    }
    return readPref(SKIN_PAL_KEY, DEFAULT_PALETTE) === 'prism' ? 'prism' : 'aurora';
  };
  const SKIN = {
    mode: readPref(SKIN_MODE_KEY, 'gemini') === 'classic' ? 'classic' : 'gemini',
    fmt: readPref(SKIN_FMT_KEY, 'webp') === 'gif' ? 'gif' : 'webp',
    palette: initPalette(),
    backendReady: true,
    checked: false,
    probing: false,
    hasGif: false,
    rev: '',
  };
  const isGeminiSkin = () => SKIN.mode === 'gemini' && SKIN.backendReady;
  const isLightTheme = () => {
    const t = document.documentElement.dataset.theme;
    if (t === 'light') return true;
    if (t === 'dark') return false;
    try { return !(window.matchMedia && window.matchMedia('(prefers-color-scheme: dark)').matches); } catch { return true; }
  };
  let reducedMotion = false;
  try {
    const rmMq = window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)');
    if (rmMq) {
      reducedMotion = !!rmMq.matches;
      const onRmChange = (ev) => {
        const next = !!(ev && typeof ev.matches === 'boolean' ? ev.matches : rmMq.matches);
        if (next !== reducedMotion) {
          reducedMotion = next;
          if (isGeminiSkin()) triggerFullSkinRedraw();
        }
      };
      if (typeof rmMq.addEventListener === 'function') rmMq.addEventListener('change', onRmChange);
      else if (typeof rmMq.addListener === 'function') rmMq.addListener(onRmChange);
    }
  } catch {}
  const prefersReducedMotion = () => reducedMotion;

  const isZhLocale = () => {
    try {
      const lang = String(document.documentElement.lang || '').toLowerCase();
      if (lang.startsWith('zh')) return true;
      const ids = ['live-label', 'tabbtn-overview', 'tabbtn-feed', 'tabbtn-members'];
      for (const id of ids) {
        const el = document.getElementById(id);
        const t = el ? String(el.textContent || '') : '';
        if (/[\u4e00-\u9fff]/.test(t) || t.includes('实时') || t.includes('概览') || t.includes('看板')) return true;
      }
      if (!lang && typeof navigator !== 'undefined' && String(navigator.language || '').toLowerCase().startsWith('zh')) return true;
    } catch {}
    return false;
  };
  const syncSkinAttr = () => {
    try {
      document.documentElement.dataset.skin = isGeminiSkin() ? 'gemini' : 'classic';
      document.documentElement.dataset.skinFmt = SKIN.fmt;
      document.documentElement.dataset.gmPalette = SKIN.palette;
    } catch {}
  };
  syncSkinAttr();

  const skinRoleOf = (n) => {
    const lead = (window.SwarmHive && window.SwarmHive.leadName) || 'coordinator';
    if (n === 'coordinator' || n === lead) return 'queen';
    const idx = hash(String(n || '?')) % 12;
    return 'c' + String(idx).padStart(2, '0');
  };
  const skinStateOf = (st) => {
    const s = String(st || 'idle').toLowerCase();
    if (s === 'working') return 'working';
    if (s === 'wait' || s === 'waiting' || s === 'waiting_on') return 'waiting';
    if (s === 'parked' || s === 'idle' || s === 'resting') return 'resting';
    if (s === 'needs' || s === 'needs_you') return 'needs_you';
    if (s === 'issue' || s === 'stuck') return 'stuck';
    if (s === 'done') return 'done';
    return 'idle';
  };
  const workerWorkstreamsDone = (sc, n) => {
    if (!sc || n === 'coordinator' || !Array.isArray(sc.workstreams)) return false;
    const owned = sc.workstreams.filter((w) => Array.isArray(w.owners) && w.owners.includes(n));
    return owned.length > 0 && owned.every((w) => w.state === 'done');
  };
  // Unified sprite state across Overview, Members, and Hive Map (matching hiveStates semantics).
  const memberArtState = (sc, n, x) => {
    if (!x || x.killed) return 'landed';
    if (!isGeminiSkin()) {
      if (x.trouble && x.status !== 'needs_you') return 'landed';
      return sc && sc.finished ? 'landed' : x.status;
    }
    if (sc && sc.finished) return n === 'coordinator' ? 'resting' : 'done';
    if (x.issue || (x.trouble && x.status !== 'needs_you')) return 'stuck';
    if (x.status === 'parked' && workerWorkstreamsDone(sc, n)) return 'done';
    return x.status;
  };
  const skinSpriteUrl = (n, st, staticOnly = false) => {
    const role = skinRoleOf(n);
    const state = (staticOnly || prefersReducedMotion()) ? 'idle' : skinStateOf(st);
    const fmt = state === 'idle' ? 'png' : SKIN.fmt;
    const rev = SKIN.rev ? `&v=${encodeURIComponent(SKIN.rev)}` : '';
    const tok = SKIN_TOK();
    return `/api/sprite?role=${encodeURIComponent(role)}&state=${encodeURIComponent(state)}&fmt=${encodeURIComponent(fmt)}${rev}${tok ? `&token=${encodeURIComponent(tok)}` : ''}`;
  };
  const triggerFullSkinRedraw = () => {
    syncSkinAttr();
    beeImgs.clear();
    if (isGeminiSkin()) {
      document.querySelectorAll('.pane .beebox').forEach((b) => { if (b.style.transform) b.style.transform = ''; });
    }
    ROOTS.forEach((r) => { r.etag = ''; });
    if (HV) { HV.key = ''; HV.cardHtml = null; }
    sync();
    if (S.etag) {
      ROOTS.forEach((r, el) => {
        const tab = el.closest('.tab-body');
        if (r.root.isConnected && (!tab || tab.classList.contains('active'))) r.etag = S.etag;
      });
    }
    try { if (HV && HV.root && HV.root.isConnected && S.live) hiveDraw(); } catch {}
    try { if (typeof window.__geminiSkinRefresh === 'function') window.__geminiSkinRefresh(); } catch {}
    updateSkinToolbar();
  };

  let skinBtnMode = null, skinBtnFmt = null, skinBtnPal = null;
  function updateSkinToolbar() {
    const zh = isZhLocale();
    const gm = isGeminiSkin();
    if (skinBtnMode) {
      const txt = zh ? (gm ? '猫娘' : '经典') : (gm ? 'Gemini' : 'Classic');
      const tip = zh
        ? (SKIN.backendReady
            ? '点击即时切换「Gemini 猫娘 / 经典像素小蜜蜂」皮肤'
            : '后端尚未加载新皮肤路由，点击重试探测（或重启 Antigravity App 后启用）')
        : (SKIN.backendReady
            ? 'Switch between Gemini Catgirl and Classic Pixel Bees'
            : 'Skin backend route unavailable; click to retry (or restart Antigravity)');
      if (skinBtnMode.textContent !== txt) skinBtnMode.textContent = txt;
      skinBtnMode.classList.toggle('active', gm);
      if (skinBtnMode.title !== tip) skinBtnMode.title = tip;
    }
    if (skinBtnPal) {
      const pr = SKIN.palette === 'prism';
      const txt = zh ? (pr ? '棱镜' : '星云') : (pr ? 'Prism' : 'Aurora');
      const tip = zh
        ? '切换 Swarm 主题配色：星云（蓝粉紫） / 棱镜（天蓝白缎×粉金虹尾）'
        : 'Switch Swarm theme palette: Aurora (Blue-Violet-Pink) / Prism (Sky-Silk-Rainbow)';
      skinBtnPal.hidden = !gm;
      if (skinBtnPal.textContent !== txt) skinBtnPal.textContent = txt;
      skinBtnPal.classList.toggle('active', pr);
      if (skinBtnPal.title !== tip) skinBtnPal.title = tip;
    }
    if (skinBtnFmt) {
      const txt = SKIN.fmt.toUpperCase();
      const tip = zh
        ? '切换动图格式：WEBP（8-bit 零白边推荐） / GIF'
        : 'Switch sprite animation format: WEBP (recommended) / GIF';
      skinBtnFmt.hidden = !gm || !SKIN.hasGif;
      if (skinBtnFmt.textContent !== txt) skinBtnFmt.textContent = txt;
      if (skinBtnFmt.title !== tip) skinBtnFmt.title = tip;
    }
  }

  function mountSkinToolbar() {
    if (document.getElementById('gm-skin-bar')) { updateSkinToolbar(); return; }
    const headerRow = document.querySelector('.header-row');
    if (!headerRow) return;
    const bar = document.createElement('div');
    bar.id = 'gm-skin-bar';
    bar.className = 'gm-skin-bar';

    const btnMode = document.createElement('button');
    btnMode.type = 'button';
    btnMode.className = 'gm-skin-btn';
    btnMode.addEventListener('click', async () => {
      if (!SKIN.backendReady) {
        const ok = await probeSkinBackend(true);
        if (!ok) return;
        if (SKIN.mode !== 'gemini') {
          SKIN.mode = 'gemini';
          writePref(SKIN_MODE_KEY, SKIN.mode);
          triggerFullSkinRedraw();
        }
        return;
      }
      SKIN.mode = SKIN.mode === 'gemini' ? 'classic' : 'gemini';
      writePref(SKIN_MODE_KEY, SKIN.mode);
      triggerFullSkinRedraw();
    });

    const btnPal = document.createElement('button');
    btnPal.type = 'button';
    btnPal.className = 'gm-skin-btn pal';
    btnPal.addEventListener('click', () => {
      SKIN.palette = SKIN.palette === 'prism' ? 'aurora' : 'prism';
      writePref(SKIN_PAL_KEY, SKIN.palette);
      writePref(SKIN_PAL_SRC_KEY, DEFAULT_PALETTE);
      triggerFullSkinRedraw();
    });

    const btnFmt = document.createElement('button');
    btnFmt.type = 'button';
    btnFmt.className = 'gm-skin-btn fmt';
    btnFmt.addEventListener('click', () => {
      if (!SKIN.hasGif) return;
      SKIN.fmt = SKIN.fmt === 'webp' ? 'gif' : 'webp';
      writePref(SKIN_FMT_KEY, SKIN.fmt);
      triggerFullSkinRedraw();
    });

    bar.appendChild(btnMode);
    bar.appendChild(btnPal);
    bar.appendChild(btnFmt);
    const liveEl = document.getElementById('live');
    if (liveEl && liveEl.parentNode === headerRow) headerRow.insertBefore(bar, liveEl);
    else headerRow.appendChild(bar);
    skinBtnMode = btnMode;
    skinBtnPal = btnPal;
    skinBtnFmt = btnFmt;
    updateSkinToolbar();
  }

  async function probeSkinBackend(force = false) {
    if (SKIN.probing) return false;
    if (SKIN.checked && !force) return SKIN.backendReady;
    SKIN.probing = true;
    SKIN.checked = true;
    const wasReady = SKIN.backendReady;
    const prevRev = SKIN.rev;
    try {
      const f = window.sidecar?.fetch ? window.sidecar.fetch.bind(window.sidecar) : fetch;
      const tok = SKIN_TOK();
      const res = await f(`/api/skin-info${tok ? `?token=${encodeURIComponent(tok)}` : ''}`, { cache: 'no-store' });
      if (!res.ok) throw new Error('status ' + res.status);
      const info = await res.json();
      if (!info || !info.ok) throw new Error('invalid skin-info');
      SKIN.backendReady = true;
      SKIN.rev = typeof info.rev === 'string' ? info.rev : '';
      const fmts = Array.isArray(info.formats) ? info.formats.map((x) => String(x).toLowerCase()) : ['webp'];
      const hasWebp = fmts.includes('webp');
      const hasGif = fmts.includes('gif');
      SKIN.hasGif = hasWebp && hasGif;
      let fmtChanged = false;
      if (!hasGif && SKIN.fmt === 'gif') {
        SKIN.fmt = 'webp';
        writePref(SKIN_FMT_KEY, 'webp');
        fmtChanged = true;
      } else if (!hasWebp && hasGif && SKIN.fmt === 'webp') {
        SKIN.fmt = 'gif';
        writePref(SKIN_FMT_KEY, 'gif');
        fmtChanged = true;
      }
      if (!wasReady || SKIN.rev !== prevRev || fmtChanged) triggerFullSkinRedraw();
    } catch (err) {
      console.warn('[GeminiSwarmSkin] /api/skin-info unavailable, falling back to classic bees until sidecar restarts:', err);
      SKIN.backendReady = false;
      SKIN.hasGif = false;
      if (wasReady) triggerFullSkinRedraw();
    } finally {
      SKIN.probing = false;
    }
    updateSkinToolbar();
    return SKIN.backendReady;
  }
  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', () => { mountSkinToolbar(); probeSkinBackend(); });
  } else {
    mountSkinToolbar();
    probeSkinBackend();
  }
  // Automatically re-sync Hive SVG aurora/prism gradient defs whenever host switches Light/Dark
  try {
    let lastHostTheme = document.documentElement.dataset.theme || '';
    new MutationObserver(() => {
      const cur = document.documentElement.dataset.theme || '';
      if (cur !== lastHostTheme) {
        lastHostTheme = cur;
        if (HV) HV.key = '';
        if (isGeminiSkin() && HV && HV.root && HV.root.isConnected && S.live) {
          try { hiveDraw(); } catch {}
        }
      }
    }).observe(document.documentElement, { attributes: true, attributeFilter: ['data-theme'] });
  } catch {}
  // Re-sync locale-aware #gm-skin-bar labels if host l10n updates lang / header tabs after startup
  try {
    let lastZh = isZhLocale();
    const syncLocaleToolbar = () => {
      const zh = isZhLocale();
      if (zh !== lastZh) {
        lastZh = zh;
        updateSkinToolbar();
      }
    };
    new MutationObserver(syncLocaleToolbar).observe(document.documentElement, { attributes: true, attributeFilter: ['lang'] });
    const bindLocaleWatchers = () => {
      const watch = (el) => { if (el) new MutationObserver(syncLocaleToolbar).observe(el, { childList: true, characterData: true, subtree: true }); };
      watch(document.getElementById('live-label'));
      watch(document.querySelector('.tabs'));
      syncLocaleToolbar();
    };
    if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', bindLocaleWatchers);
    else bindLocaleWatchers();
  } catch {}
""".replace("__DEFAULT_PALETTE__", def_pal).replace("__GM_SVG_DEFS__", svg_defs_json)

    src_text = _replace_once(src_text, hash_anchor, hash_anchor + "\n" + skin_helpers, "hash")

    # 2. Replace spriteTag, paintSprites, and beeImg with staticOnly micro-icon support,
    #    prefers-reduced-motion support, and CSP-safe error / naturalWidth===0 fallback
    #    (supports both AGY 2.34 drawBee and AGY 2.35+ blitBee/beeCanvas)
    old_sprite_block_234 = """  const spriteTag = (n, state) => `<span class="beebox" data-state="${esc(state||'working')}"><span class="beewrap" data-bee="${esc(n)}" data-state="${esc(state||'working')}"><canvas></canvas><canvas></canvas></span><i class="gsh"></i></span>`;
  function paintSprites(el){ el.querySelectorAll('.beewrap').forEach(w=>{ const [a,b]=w.querySelectorAll('canvas'); drawBee(a, w.dataset.bee, w.dataset.state, 0); drawBee(b, w.dataset.bee, w.dataset.state, 1); }); }

  // Board avatars: one still (landed) bee per name, drawn once and reused as an <img>.
  const beeImgs = new Map();
  function beeImg(n){
    if(!beeImgs.has(n)){ const cv=document.createElement('canvas'); drawBee(cv, n, 'landed', 0); beeImgs.set(n, cv.toDataURL()); }
    return beeImgs.get(n);
  }"""

    old_sprite_block_235 = """  const spriteTag = (n, state) => `<span class="beebox" data-state="${esc(state||'working')}"><span class="beewrap" data-bee="${esc(n)}" data-state="${esc(state||'working')}"><canvas></canvas><canvas></canvas></span><i class="gsh"></i></span>`;
  function paintSprites(el){ el.querySelectorAll('.beewrap').forEach(w=>{ const [a,b]=w.querySelectorAll('canvas'); blitBee(a, w.dataset.bee, w.dataset.state, 0); blitBee(b, w.dataset.bee, w.dataset.state, 1); }); }

  // Board avatars: one still (landed) bee per name, drawn once and reused as an <img>.
  const beeImgs = new Map();
  function beeImg(n){
    if(!beeImgs.has(n)) beeImgs.set(n, beeCanvas(n, 'landed', 0).toDataURL());
    return beeImgs.get(n);
  }"""

    uses_blit = old_sprite_block_235 in src_text
    old_sprite_block = old_sprite_block_235 if uses_blit else old_sprite_block_234
    classic_draw_pair = (
        "        blitBee(canvases[0], w.dataset.bee, st, 0);\n"
        "        blitBee(canvases[1], w.dataset.bee, st, 1);"
        if uses_blit
        else "        drawBee(canvases[0], w.dataset.bee, st, 0);\n"
        "        drawBee(canvases[1], w.dataset.bee, st, 1);"
    )
    classic_avatar_fill = (
        "    if(!beeImgs.has(n)) beeImgs.set(n, beeCanvas(n, 'landed', 0).toDataURL());"
        if uses_blit
        else "    if(!beeImgs.has(n)){ const cv=document.createElement('canvas'); drawBee(cv, n, 'landed', 0); beeImgs.set(n, cv.toDataURL()); }"
    )

    new_sprite_block = f"""  const spriteTag = (n, state, staticOnly = false) => {{
    const st = state || 'working';
    const sAttr = staticOnly ? ' data-static="1"' : '';
    if (isGeminiSkin()) {{
      const url = skinSpriteUrl(n, st, !!staticOnly || prefersReducedMotion());
      return `<span class="beebox gm-mode" data-state="${{esc(st)}}"><span class="beewrap gm-wrap" data-bee="${{esc(n)}}" data-state="${{esc(st)}}"${{sAttr}}><img class="gm-img" src="${{esc(url)}}" data-src="${{esc(url)}}" alt="" draggable="false" decoding="async"></span><i class="gsh"></i></span>`;
    }}
    return `<span class="beebox" data-state="${{esc(st)}}"><span class="beewrap" data-bee="${{esc(n)}}" data-state="${{esc(st)}}"${{sAttr}}><canvas></canvas><canvas></canvas></span><i class="gsh"></i></span>`;
  }};
  function classicStateOf(st) {{
    return (st === 'stuck' || st === 'done' || st === 'resting') ? 'landed' : (st || 'landed');
  }}
  function degradeWrapToClassic(w) {{
    if (!w) return;
    w.classList.remove('gm-wrap');
    if (w.parentElement) {{
      w.parentElement.classList.remove('gm-mode');
      w.parentElement.style.transform = '';
    }}
    let canvases = w.querySelectorAll('canvas');
    if (canvases.length !== 2) {{
      w.innerHTML = '<canvas></canvas><canvas></canvas>';
      canvases = w.querySelectorAll('canvas');
    }}
    const st = classicStateOf(w.dataset.state);
{classic_draw_pair}
  }}
  function handleGmImgError(img) {{
    if (!img || img.tagName !== 'IMG') return;
    if (img.classList.contains('gm-img')) {{
      const w = img.closest('.beewrap');
      if (!w) return;
      const idleUrl = skinSpriteUrl(w.dataset.bee || '?', 'idle', true);
      if (!img.dataset.gmTriedIdle && img.dataset.src !== idleUrl) {{
        img.dataset.gmTriedIdle = '1';
        img.dataset.src = idleUrl;
        img.src = idleUrl;
        return;
      }}
      degradeWrapToClassic(w);
      return;
    }}
    if (img.dataset.gmStaticBee && !img.dataset.gmFallbackDone) {{
      img.dataset.gmFallbackDone = '1';
      img.src = classicBeeDataUrl(img.dataset.gmStaticBee);
    }}
  }}
  function verifyStaticSprites(el) {{
    if (!el || !isGeminiSkin()) return;
    el.querySelectorAll('img[data-gm-static-bee]').forEach((im) => {{
      if (im.complete && im.naturalWidth === 0 && im.getAttribute('src')) handleGmImgError(im);
    }});
  }}
  document.addEventListener('error', (e) => {{
    const t = e.target;
    if (t && t.tagName === 'IMG' && (t.classList.contains('gm-img') || t.dataset.gmStaticBee)) {{
      handleGmImgError(t);
    }}
  }}, true);
  function paintSprites(el){{
    el.querySelectorAll('.beewrap').forEach(w=>{{
      if (isGeminiSkin()) {{
        const forceStatic = w.dataset.static === '1' || prefersReducedMotion();
        const url = skinSpriteUrl(w.dataset.bee, w.dataset.state, forceStatic);
        let img = w.querySelector('img.gm-img');
        if (w.parentElement && w.parentElement.style.transform) w.parentElement.style.transform = '';
        if (!img) {{
          w.innerHTML = '';
          w.classList.add('gm-wrap');
          w.parentElement && w.parentElement.classList.add('gm-mode');
          img = document.createElement('img');
          img.className = 'gm-img';
          img.alt = '';
          img.draggable = false;
          img.decoding = 'async';
          w.appendChild(img);
        }}
        if (img.dataset.src !== url) {{
          delete img.dataset.gmTriedIdle;
          img.dataset.src = url;
          img.src = url;
        }} else if (img.complete && img.naturalWidth === 0 && img.getAttribute('src')) {{
          handleGmImgError(img);
        }}
      }} else {{
        degradeWrapToClassic(w);
      }}
    }});
    verifyStaticSprites(el);
  }}

  // Board avatars: one still bee/catgirl per name, cached per skin mode.
  const beeImgs = new Map();
  function classicBeeDataUrl(n){{
{classic_avatar_fill}
    return beeImgs.get(n);
  }}
  function beeImg(n){{
    if (isGeminiSkin()) return skinSpriteUrl(n, 'idle', true);
    return classicBeeDataUrl(n);
  }}"""

    src_text = _replace_once(src_text, old_sprite_block, new_sprite_block, "spriteTag/paintSprites/beeImg")

    # 3. Clear stale inline transforms in snapBees and short-circuit snapAll() when Gemini skin is active
    old_snap = """  function snapBees(root){
    const dpr=window.devicePixelRatio||1;"""
    new_snap = """  function snapBees(root){
    if (isGeminiSkin()) {
      root.querySelectorAll('.beebox').forEach(b => { if (b.style.transform) b.style.transform = ''; });
      return;
    }
    const dpr=window.devicePixelRatio||1;"""
    src_text = _replace_once(src_text, old_snap, new_snap, "snapBees")

    old_snap_all = "  const snapAll=()=>{ if(snapQueued) return; snapQueued=true; requestAnimationFrame(()=>{ snapQueued=false; document.querySelectorAll('.pane').forEach(snapBees); }); };"
    new_snap_all = "  const snapAll=()=>{ if(isGeminiSkin() || snapQueued) return; snapQueued=true; requestAnimationFrame(()=>{ snapQueued=false; document.querySelectorAll('.pane').forEach(snapBees); }); };"
    src_text = _replace_once(src_text, old_snap_all, new_snap_all, "snapAll")

    # 4. Serve static idle.png for <=24px workerBadges micro-icons
    old_worker_chip = 'return `<span class="o2-wchip bee" title="@${esc(n)}">${spriteTag(n, st)}<span>${esc(n)}</span></span>`;'
    new_worker_chip = 'return `<span class="o2-wchip bee" title="@${esc(n)}">${spriteTag(n, st, true)}<span>${esc(n)}</span></span>`;'
    src_text = _replace_once(src_text, old_worker_chip, new_worker_chip, "workerBadges static micro-icon")

    # 5. Members & Overview unified art state (done vs resting matches Hive Map) + static micro-icons for o2-swarm
    old_mem_av = 'return `<span class="o2-mav bee" style="${hexBG(n)}" aria-hidden="true">${spriteTag(n, x.killed?\'landed\':(sc.finished?\'landed\':x.status))}${dot}</span>`;'
    new_mem_av = 'return `<span class="o2-mav bee" style="${hexBG(n)}" aria-hidden="true">${spriteTag(n, memberArtState(sc, n, x))}${dot}</span>`;'
    src_text = _replace_once(src_text, old_mem_av, new_mem_av, "members leftBeeTile")

    old_onb_icon = 'const icon = n => `<span class="o2-onb-i" style="${hexBG(n)}"><img src="${beeImg(n)}" alt="" width="22" height="18"></span>`;'
    new_onb_icon = 'const icon = n => `<span class="o2-onb-i" style="${hexBG(n)}"><img src="${beeImg(n)}" data-gm-static-bee="${esc(n)}" alt="" width="22" height="18"></span>`;'
    src_text = _replace_once(src_text, old_onb_icon, new_onb_icon, "onboardView icon")

    old_ov_art_2411 = "const art = (n) => { const x=M(n); return spriteTag(n, x.killed || (x.trouble && x.status!=='needs_you') ? 'landed' : (sc.finished?'landed':x.status)); };"
    old_ov_art_2400 = "const art = (n) => { const x=M(n); return spriteTag(n, x.killed ? 'landed' : (sc.finished?'landed':x.status)); };"
    old_ov_art = old_ov_art_2411 if old_ov_art_2411 in src_text else old_ov_art_2400
    new_ov_art = "const art = (n) => spriteTag(n, memberArtState(sc, n, M(n)));"
    src_text = _replace_once(src_text, old_ov_art, new_ov_art, "overviewView art")

    old_swarm_art = 'const swarmArt = `<span class="o2-swarm">${trio.map((n,i)=>`<span class="o2-sb s${i}">${spriteTag(n, sc.finished?\'landed\':\'working\')}</span>`).join(\'\')}</span>`;'
    new_swarm_art = 'const swarmArt = `<span class="o2-swarm">${trio.map((n,i)=>`<span class="o2-sb s${i}">${spriteTag(n, sc.finished?\'landed\':\'working\', true)}</span>`).join(\'\')}</span>`;'
    src_text = _replace_once(src_text, old_swarm_art, new_swarm_art, "overviewView o2-swarm static micro-icons")

    # 6. Mount toolbar lazily in top-level render() rather than inside per-bee paintSprites()
    old_render_paint = """    el.dataset.view = v;
    paintSprites(el);"""
    new_render_paint = """    el.dataset.view = v;
    if (!skinBtnMode) mountSkinToolbar();
    paintSprites(el);"""
    src_text = _replace_once(src_text, old_render_paint, new_render_paint, "render paintSprites")

    # 7. Accept Windows absolute paths (e.g. C:\... or C:/...) in reel screenshot filter (matching backend)
    old_reel_filter = "const out=fr.filter(f=>f && typeof f.path==='string' && f.path.startsWith('/')).slice(0,40).map("
    new_reel_filter = "const out=fr.filter(f=>f && typeof f.path==='string' && /^(?:\\/(?!\\/)|[A-Za-z]:[\\\\/])/.test(f.path)).slice(0,40).map("
    src_text = _replace_once(src_text, old_reel_filter, new_reel_filter, "reel screenshot path filter")

    # 8. Include skin/palette/fmt/rev/theme/reducedMotion in HV.key (both cache lines in hiveDraw)
    old_hv_key_1 = """    const seq = HV.args.seq, key = `${S.etag}|${seq}|${W}|${HV.zoom}|${HV.sel}`;
    if (key === HV.key) return;
    HV.key = key;"""
    new_hv_key_1 = """    const themeMode = isLightTheme() ? 'light' : 'dark';
    const skinKey = isGeminiSkin() ? `gm:${SKIN.palette}:${SKIN.fmt}:${SKIN.rev}:${themeMode}:${prefersReducedMotion() ? 'rm' : 'nm'}` : 'classic';
    const seq = HV.args.seq, key = `${S.etag}|${seq}|${W}|${HV.zoom}|${HV.sel}|${skinKey}`;
    if (key === HV.key) return;
    HV.key = key;"""
    src_text = _replace_once(src_text, old_hv_key_1, new_hv_key_1, "hiveDraw key check")

    old_hv_key_2 = "    HV.key = `${S.etag}|${seq}|${W}|${HV.zoom}|${HV.sel}`;  // the zoom and selection as drawn, so a clamp is not redrawn"
    new_hv_key_2 = "    HV.key = `${S.etag}|${seq}|${W}|${HV.zoom}|${HV.sel}|${skinKey}`;  // the zoom and selection as drawn, so a clamp is not redrawn"
    src_text = _replace_once(src_text, old_hv_key_2, new_hv_key_2, "hiveDraw key clamp")

    # 9. Hive Map Gemini layout spacing: tiny coordinator threshold (R >= 30) & 2-row worker gap (60 / 48)
    old_tiny_coord = "    } else pos.coordinator = {x: ox, y: oy, size: R >= 26 ? 'm' : 'xs'};"
    new_tiny_coord = "    } else pos.coordinator = {x: ox, y: oy, size: R >= (isGeminiSkin() ? 30 : 26) ? 'm' : 'xs'};"
    src_text = _replace_once(src_text, old_tiny_coord, new_tiny_coord, "hiveDraw tiny coordinator threshold")

    old_row_gap = "      const sw = Math.min(58, 1.66 * R / per), rows = show.length > per ? [show.slice(0, per), show.slice(per)] : [show], rg = names ? 54 : 40;"
    new_row_gap = "      const sw = Math.min(58, 1.66 * R / per), rows = show.length > per ? [show.slice(0, per), show.slice(per)] : [show], rg = isGeminiSkin() ? (names ? 60 : 48) : (names ? 54 : 40);"
    src_text = _replace_once(src_text, old_row_gap, new_row_gap, "hiveDraw 2-row worker gap")

    # 10. Inject SVG aurora / prism gradient <defs> from shared palette_tokens.py
    old_svg_inner = "    svg.innerHTML = cellSvg + selSvg + lines + textSvg;"
    new_svg_inner = """    const gmDefs = isGeminiSkin() ? ((GM_SVG_DEFS[SKIN.palette] || GM_SVG_DEFS.aurora)[isLightTheme() ? 'light' : 'dark'] || '') : '';
    svg.innerHTML = gmDefs + cellSvg + selSvg + lines + textSvg;"""
    src_text = _replace_once(src_text, old_svg_inner, new_svg_inner, "hiveDraw svg.innerHTML")

    # 11. Upgrade Hive 6-state art mapping with effective mode, rev, static sz-xs / reduced-motion flag & square boxes
    old_hive_art = """      const queen = n === 'coordinator', art = s.st === 'working' ? 'working' : s.st === 'wait' ? 'waiting_on' : 'landed', size = pos[n].size;
      if (b.dataset.art !== art) { b.dataset.art = art; b.querySelectorAll('.beebox, .beewrap').forEach(e => { e.dataset.state = art; }); paintSprites(b); }
      b.className = `hv-bee ${s.st} sz-${size}${queen ? ' q' : ''}`;
      b.tabIndex = s.st === 'unborn' ? -1 : 0; b.setAttribute('aria-hidden', String(s.st === 'unborn'));
      const [w, h] = {q: [66, 54], m: [44, 36], xs: [22, 18]}[size];"""

    new_hive_art = """      const queen = n === 'coordinator';
      const gm = isGeminiSkin();
      const art = gm
        ? (s.st === 'working' ? 'working' : s.st === 'wait' ? 'waiting_on' : s.st === 'idle' ? 'resting' : s.st === 'needs' ? 'needs_you' : s.st === 'issue' ? 'stuck' : s.st === 'done' ? 'done' : 'landed')
        : (s.st === 'working' ? 'working' : s.st === 'wait' ? 'waiting_on' : 'landed');
      const size = pos[n].size;
      const isStatic = size === 'xs' || prefersReducedMotion();
      const artSig = `${gm ? 'gemini' : 'classic'}:${SKIN.fmt}:${SKIN.rev}:${art}:${isStatic ? 's' : 'a'}`;
      if (b.dataset.art !== artSig) {
        b.dataset.art = artSig;
        b.querySelectorAll('.beebox, .beewrap').forEach(e => { e.dataset.state = art; });
        const bw = b.querySelector('.beewrap');
        if (bw) { if (size === 'xs') bw.dataset.static = '1'; else delete bw.dataset.static; }
        paintSprites(b);
      }
      b.className = `hv-bee ${s.st} sz-${size}${queen ? ' q' : ''}`;
      b.tabIndex = s.st === 'unborn' ? -1 : 0; b.setAttribute('aria-hidden', String(s.st === 'unborn'));
      const [w, h] = (gm ? {q: [68, 68], m: [46, 46], xs: [24, 24]} : {q: [66, 54], m: [44, 36], xs: [22, 18]})[size];"""
    src_text = _replace_once(src_text, old_hive_art, new_hive_art, "hiveDraw art mapping")

    # 12. Add data-gm-static-bee + immediate broken-image check to Hive thread detail rows
    old_hv_row = 'return `<li><button type="button" class="hv-row" data-n="${esc(n)}" title="Open @${esc(n)}"><img src="${beeImg(n)}" alt="" width="44" height="36">'
    new_hv_row = 'return `<li><button type="button" class="hv-row" data-n="${esc(n)}" title="Open @${esc(n)}"><img src="${beeImg(n)}" data-gm-static-bee="${esc(n)}" alt="" width="44" height="36">'
    src_text = _replace_once(src_text, old_hv_row, new_hv_row, "hiveDraw hv-row img")

    old_hv_card = "    if (HV.cardHtml !== cardHtml) { HV.cardHtml = cardHtml; card.innerHTML = cardHtml; }"
    new_hv_card = "    if (HV.cardHtml !== cardHtml) { HV.cardHtml = cardHtml; card.innerHTML = cardHtml; verifyStaticSprites(card); }"
    src_text = _replace_once(src_text, old_hv_card, new_hv_card, "hiveDraw card.innerHTML")

    # 13. Harden zoomed Hive drag-pan with setPointerCapture, blur cleanup, and re-mount teardown
    old_pan = """      // Drag to pan while zoomed in.
      view.addEventListener('pointerdown', e => { if (e.button !== 0 || !view.classList.contains('zoomed')) return;
        const x0 = e.clientX, y0 = e.clientY, sl = view.scrollLeft, st = view.scrollTop; let moved = false;
        const move = ev => { const dx = ev.clientX - x0, dy = ev.clientY - y0; if (!moved && Math.hypot(dx, dy) < 5) return; moved = true; view.classList.add('panning'); view.scrollLeft = sl - dx; view.scrollTop = st - dy; };
        const up = () => { window.removeEventListener('pointermove', move); window.removeEventListener('pointerup', up); window.removeEventListener('pointercancel', up); view.classList.remove('panning');
          if (moved) { HV.dragged = true; setTimeout(() => { HV.dragged = false; }, 0); } };
        window.addEventListener('pointermove', move); window.addEventListener('pointerup', up); window.addEventListener('pointercancel', up); });"""

    new_pan = """      // Drag to pan while zoomed in.
      if (HV.cancelPan) { HV.cancelPan(); HV.cancelPan = null; }
      view.addEventListener('pointerdown', e => { if (e.button !== 0 || !view.classList.contains('zoomed')) return;
        const pid = e.pointerId;
        const x0 = e.clientX, y0 = e.clientY, sl = view.scrollLeft, st = view.scrollTop; let moved = false;
        const move = ev => { const dx = ev.clientX - x0, dy = ev.clientY - y0; if (!moved && Math.hypot(dx, dy) < 5) return;
          if (!moved) { moved = true; try { view.setPointerCapture(pid); } catch {} }
          view.classList.add('panning'); view.scrollLeft = sl - dx; view.scrollTop = st - dy; };
        const up = () => { window.removeEventListener('pointermove', move); window.removeEventListener('pointerup', up); window.removeEventListener('pointercancel', up); window.removeEventListener('blur', up);
          try { if (view.hasPointerCapture && view.hasPointerCapture(pid)) view.releasePointerCapture(pid); } catch {}
          view.classList.remove('panning');
          if (HV.cancelPan === up) HV.cancelPan = null;
          if (moved) { HV.dragged = true; setTimeout(() => { HV.dragged = false; }, 0); } };
        HV.cancelPan = up;
        window.addEventListener('pointermove', move); window.addEventListener('pointerup', up); window.addEventListener('pointercancel', up); window.addEventListener('blur', up); });"""
    src_text = _replace_once(src_text, old_pan, new_pan, "hiveMap drag-pan")

    old_hive_map_mount = "    HV.args = {seq: opts && opts.seq != null ? Number(opts.seq) : null};"
    new_hive_map_mount = "    if (!skinBtnMode) mountSkinToolbar();\n    HV.args = {seq: opts && opts.seq != null ? Number(opts.seq) : null};"
    src_text = _replace_once(src_text, old_hive_map_mount, new_hive_map_mount, "hiveMap mountSkinToolbar")

    # 14. Board avatarHtml with square sizing, static error fallback attribute, and isGeminiSkin() export
    old_avatar_fn = """    avatarHtml(name) {
      const n = name === (window.SwarmHive.leadName || 'coordinator') ? 'coordinator' : String(name || '?');
      return `<span class="msg-av bee" style="${hexBG(n)}" aria-hidden="true"><img src="${beeImg(n)}" alt="" width="22" height="18"></span>`;
    },"""
    new_avatar_fn = """    avatarHtml(name) {
      const n = name === (window.SwarmHive.leadName || 'coordinator') ? 'coordinator' : String(name || '?');
      const sz = isGeminiSkin() ? 'width="28" height="28"' : 'width="22" height="18"';
      return `<span class="msg-av bee" style="${hexBG(n)}" aria-hidden="true"><img src="${beeImg(n)}" data-gm-static-bee="${esc(n)}" alt="" ${sz} decoding="async"></span>`;
    },
    isGeminiSkin() { return isGeminiSkin(); },"""
    src_text = _replace_once(src_text, old_avatar_fn, new_avatar_fn, "avatarHtml")

    return src_text


def patch_hive_css(src_text: str) -> str:
    src_text = _normalize_lf(src_text)
    if GEMINI_MARKER in src_text:
        return src_text

    # Verify this is an expected hive.css stylesheet before appending
    expected_anchor = "#tab-graph.hive-on #graph"
    if expected_anchor not in src_text:
        raise RuntimeError(f"Could not find anchor in hive.css: {expected_anchor}")

    palette_css = build_swarm_palette_css()

    extra_css = f"""
/* === GEMINI_SWARM_SKIN_V1: Gemini Catgirl 6-state animated skin styles === */
.gm-skin-bar {{
  display: inline-flex;
  align-items: center;
  flex: none;
  gap: 4px;
}}
.gm-skin-btn {{
  all: unset;
  box-sizing: border-box;
  display: inline-flex;
  align-items: center;
  height: 22px;
  padding: 0 8px;
  border-radius: 999px;
  font-size: 11px;
  font-weight: 500;
  line-height: 1;
  cursor: pointer;
  color: var(--sw-fg-muted, #9aa3ba);
  background: var(--sw-secondary, rgba(255, 255, 255, 0.06));
  border: 1px solid var(--sw-border, rgba(255, 255, 255, 0.1));
  transition: background-color .15s ease, color .15s ease, border-color .15s ease;
  white-space: nowrap;
}}
.gm-skin-btn:hover {{
  color: var(--sw-fg, #e8ecf8);
  border-color: color-mix(in srgb, var(--sw-primary, #7aa2ff) 55%, transparent);
}}
.gm-skin-btn:focus-visible {{
  outline: 2px solid var(--sw-ring, var(--sw-primary, #7aa2ff));
  outline-offset: 2px;
}}
.gm-skin-btn.active {{
  color: #fff;
  background: linear-gradient(135deg, rgba(84, 152, 255, 0.34), rgba(226, 122, 214, 0.32));
  border-color: rgba(164, 198, 255, 0.45);
}}
.gm-skin-btn.fmt {{
  font-family: var(--sw-mono, monospace);
  font-size: 10px;
  padding: 0 6px;
}}
.gm-skin-btn[hidden] {{ display: none; }}

@media (max-width: 420px) {{
  .header-row {{ gap: 8px; }}
  .gm-skin-bar {{ gap: 3px; }}
  .gm-skin-btn {{ height: 20px; padding: 0 6px; font-size: 10.5px; }}
  .gm-skin-btn.fmt {{ padding: 0 5px; font-size: 9.5px; }}
}}
@media (max-width: 320px) {{
  .gm-skin-btn.fmt {{ display: none; }}
}}

:root[data-skin="gemini"] .pane .beewrap.gm-wrap {{
  display: grid;
  place-items: center;
}}
:root[data-skin="gemini"] .pane .beewrap.gm-wrap img.gm-img {{
  width: 100%;
  height: 100%;
  object-fit: contain;
  image-rendering: auto;
  user-select: none;
  pointer-events: none;
}}

/* Keep hex cell geometry intact while giving square 1:1 boxes to the catgirl sprites */
:root[data-skin="gemini"] .pane .beebox.gm-mode {{ width: 96px; height: 96px; }}
:root[data-skin="gemini"] .pane .o2-tile .beebox.gm-mode {{ width: 46px; height: 46px; }}
:root[data-skin="gemini"] .pane .o2-tile.sm .beebox.gm-mode {{ width: 42px; height: 42px; }}
:root[data-skin="gemini"] .pane .o2-tile.lg .beebox.gm-mode {{ width: 68px; height: 68px; }}
:root[data-skin="gemini"] .pane .o2-wchip.bee .beebox.gm-mode {{ width: 24px; height: 24px; }}
:root[data-skin="gemini"] .pane .o2-tile .o2-swarm .o2-sb .beebox.gm-mode {{ width: 22px; height: 22px; }}

:root[data-skin="gemini"] .pane .hv-bee .beebox.gm-mode {{ width: 46px; height: 46px; }}
:root[data-skin="gemini"] .pane .hv-bee.sz-q .beebox.gm-mode {{ width: 68px; height: 68px; }}
:root[data-skin="gemini"] .pane .hv-bee.sz-xs .beebox.gm-mode {{ width: 24px; height: 24px; }}

/* Route B waiting already has an adorable head-tilt pose; skip classic -14deg tilt */
:root[data-skin="gemini"] .pane .hv-bee.wait .beewrap {{ rotate: 0deg; }}
:root[data-skin="gemini"] .pane .hv-bee.working .beebox {{ animation: none !important; }}

/* Board feed avatar, Mentions graph node icons, & detail row thumbnails */
:root[data-skin="gemini"] .msg-av.bee {{ width: 32px; height: 32px; background: transparent !important; box-shadow: none !important; }}
:root[data-skin="gemini"] .msg-av.bee img {{ width: 30px; height: 30px; object-fit: contain; image-rendering: auto; }}
:root[data-skin="gemini"] .graph .node-bee,
.graph .node-bee.gm-node-bee {{ image-rendering: auto; }}
:root[data-skin="gemini"] .pane .hv-row img {{ width: 42px; height: 42px; object-fit: contain; image-rendering: auto; }}
:root[data-skin="gemini"] .pane .o2-onb-i {{ background: transparent !important; box-shadow: none !important; }}
:root[data-skin="gemini"] .pane .o2-onb-i img {{ width: 26px; height: 26px; object-fit: contain; image-rendering: auto; }}

/* Remove tinted square tile backgrounds & borders behind catgirl sprites so they float cleanly */
:root[data-skin="gemini"] .pane .o2-mav.bee {{
  width: 50px;
  height: 50px;
  background: transparent !important;
  box-shadow: none !important;
  border-radius: 0;
}}
:root[data-skin="gemini"] .pane .o2-mav.bee .beebox.gm-mode {{ width: 48px; height: 48px; }}
:root[data-skin="gemini"] .pane .o2-tile.bees:not(.all):not(.plus) {{
  background: transparent !important;
  box-shadow: none !important;
}}
:root[data-skin="gemini"] .pane .o2-m:hover .o2-tile.bees:not(.all):not(.plus) {{
  box-shadow: 0 0 0 1.5px color-mix(in srgb, var(--o2-fg) 24%, transparent) !important;
  border-radius: 10px;
}}
:root[data-skin="gemini"] .pane .o2-m.on .o2-tile.bees:not(.all):not(.plus) {{
  box-shadow: 0 0 0 2px var(--o2-fg) !important;
  border-radius: 10px;
}}

{palette_css}
:root[data-skin="gemini"] {{
  background: var(--sw-bg) !important;
}}
:root[data-skin="gemini"] body {{
  background: transparent !important;
  position: relative;
}}
:root[data-skin="gemini"] body::before {{
  content: "";
  position: fixed;
  inset: 0;
  z-index: -1;
  pointer-events: none;
  background: var(--gm-canvas);
  transform: translateZ(0);
  will-change: transform;
  contain: strict;
}}
:root[data-skin="gemini"] .header {{
  background: var(--gm-grad-header), color-mix(in srgb, var(--sw-bg) 86%, transparent) !important;
  border-bottom-color: var(--gm-bd) !important;
  -webkit-backdrop-filter: blur(12px);
  backdrop-filter: blur(12px);
}}
:root[data-skin="gemini"] .toolbar {{
  background: var(--gm-grad-header), color-mix(in srgb, var(--sw-bg) 86%, transparent);
  box-shadow: 0 0 0 100vmax color-mix(in srgb, var(--sw-bg) 86%, transparent);
  -webkit-backdrop-filter: blur(12px);
  backdrop-filter: blur(12px);
}}
:root[data-skin="gemini"] .toolbar.stuck {{
  box-shadow: 0 0 0 100vmax color-mix(in srgb, var(--sw-bg) 86%, transparent), 0 1px 0 100vmax var(--gm-bd);
}}

/* Keep native select popups, modals, floating jump button, and cutout borders opaque */
:root[data-skin="gemini"] .select option {{
  background: var(--sw-surface-popup);
  color: var(--sw-fg);
}}
:root[data-skin="gemini"] .gif-modal-card {{
  background: var(--sw-surface-popup);
}}
:root[data-skin="gemini"] .jump {{
  background: var(--sw-surface-popup);
  border-color: var(--gm-bd);
}}
:root[data-skin="gemini"] .jump:hover {{
  background: color-mix(in srgb, var(--sw-surface-popup) 90%, var(--sw-fg));
}}
:root[data-skin="gemini"] .pane .hv-dot {{
  border-color: var(--sw-surface-popup);
}}
:root[data-skin="gemini"] .pane .o2-rscrub::-webkit-slider-thumb {{
  box-shadow: 0 0 0 3px var(--sw-surface-popup);
}}

/* Low-specificity base fill so .hv-cell.full / .busy / .warn / .bad status tints survive */
:where(:root[data-skin="gemini"]) .pane .hv-cell {{
  fill: var(--gm-card-glass);
  stroke: var(--gm-bd);
}}

/* Theme-driven skin toolbar pills (FOUC-free & zero light-mode .active override) */
:root[data-skin="gemini"] .gm-skin-btn:not(.active) {{
  color: var(--gm-btn-fg);
  background: var(--gm-btn-bg);
  border-color: var(--gm-btn-bd);
}}
:root[data-skin="gemini"] .gm-skin-btn:not(.active):hover {{
  color: var(--gm-btn-fg-hv);
}}
:root[data-skin="gemini"] .gm-skin-btn.active {{
  color: var(--gm-grad-pill-fg);
  background: var(--gm-grad-pill);
  border-color: var(--gm-grad-pill-border);
}}

:root[data-skin="gemini"] .tab.active::after {{
  background: var(--gm-grad-bar);
  height: 2.5px;
  border-radius: 999px;
}}
:root[data-skin="gemini"] .segmented button.on {{
  background: var(--gm-grad-pill);
  color: var(--gm-grad-pill-fg);
  box-shadow: inset 0 0 0 1px var(--gm-grad-pill-border), 0 1px 4px rgba(0, 0, 0, 0.12);
}}
:root[data-skin="gemini"] .search:focus-within,
:root[data-skin="gemini"] .pane .o2-msearch:focus-within {{
  border-color: var(--gm-grad-pill-border);
  box-shadow: var(--gm-ring-glow);
}}
:root[data-skin="gemini"] .mention {{
  background-image: var(--gm-grad-soft);
}}
:root[data-skin="gemini"] .pane .o2-mrow:hover {{
  background-image: var(--gm-grad-soft);
}}
:root[data-skin="gemini"] .pane .hv-cell.hub {{
  stroke: url(#gm-hex-grad);
  stroke-width: 2px;
}}
:root[data-skin="gemini"] .pane .hv-cell.sel {{
  fill: url(#gm-hub-glow);
}}
:root[data-skin="gemini"] .pane .hv-selring {{
  stroke: url(#gm-hex-grad);
  stroke-width: 2.4px;
}}
:root[data-skin="gemini"] .pane .hv-ln.beam {{
  stroke: var(--gm-beam);
  opacity: .72;
}}
:root[data-skin="gemini"] .pane .hv-bd {{
  fill: var(--gm-beam);
}}

@media (prefers-reduced-motion: reduce) {{
  .gm-skin-btn {{ transition: none !important; }}
  :root[data-skin="gemini"] .header,
  :root[data-skin="gemini"] .toolbar {{
    -webkit-backdrop-filter: none;
    backdrop-filter: none;
  }}
}}
/* === END GEMINI_SWARM_SKIN_V1 === */
"""
    return src_text.rstrip() + "\n" + extra_css
