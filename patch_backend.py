"""Pure-Python backend patchers for Antigravity builtin `swarm` sidecar files.

Exports:
    patch_main_mjs(src_text: str, skin_version: str = "1.2.0") -> str
    patch_board_cache_mjs(src_text: str) -> str
    patch_narrator_bootstrap_js(src_text: str) -> str

All patchers:
- Normalize and preserve LF (`\\n`) line endings.
- Fail fast with `RuntimeError` if any anchor is missing or ambiguous.
- Are idempotent via explicit patch markers.
"""

from __future__ import annotations

import json

GEMINI_MARKER = "GEMINI_SWARM_SKIN_V1"
MAIN_PATCH_MARKER = "GEMINI_SWARM_BACKEND_V3"
BOARD_CACHE_PATCH_MARKER = "GEMINI_SWARM_BOARD_CACHE_V1"
NARRATOR_PATCH_MARKER = "GEMINI_SWARM_NARRATOR_V1"


def _norm_lf(text: str) -> str:
    return text.replace("\r\n", "\n").replace("\r", "\n")


def _replace_once(src: str, old: str, new: str, label: str) -> str:
    count = src.count(old)
    if count == 0:
        raise RuntimeError(f"Patch anchor not found: {label}")
    if count > 1:
        raise RuntimeError(f"Patch anchor ambiguous ({count} matches): {label}")
    return src.replace(old, new, 1)


def patch_main_mjs(src_text: str, skin_version: str = "1.2.0") -> str:
    """Patch official `sidecars/swarm_board/main.mjs` with Gemini Skin V1 + backend fixes."""
    text = _norm_lf(src_text)
    if MAIN_PATCH_MARKER in text:
        return text
    if GEMINI_MARKER in text:
        raise RuntimeError(
            "main.mjs already contains legacy GEMINI_SWARM_SKIN_V1 patch without "
            f"{MAIN_PATCH_MARKER}; apply patch_main_mjs to clean official source."
        )

    # 1. Imports: add closeSync/fstatSync/openSync (atomic fd readCached) and createHash/delimiter/extname
    text = _replace_once(
        text,
        "import { accessSync, constants as fsConstants, existsSync, readFileSync, readdirSync, realpathSync, statSync } from 'node:fs';",
        "import { accessSync, closeSync, constants as fsConstants, existsSync, fstatSync, openSync, readFileSync, readdirSync, realpathSync, statSync } from 'node:fs';",
        "main.mjs node:fs import",
    )
    has_create_hash = "import { createHash } from 'node:crypto';" in text
    has_resolve_path = "resolve as resolvePath" in text
    old_path_import = (
        "import { basename, dirname, isAbsolute, join, resolve as resolvePath, sep } from 'node:path';"
        if has_resolve_path
        else "import { basename, dirname, isAbsolute, join, sep } from 'node:path';"
    )
    new_path_line = (
        "import { basename, delimiter, dirname, extname, isAbsolute, join, resolve as resolvePath, sep } from 'node:path';"
        if has_resolve_path
        else "import { basename, delimiter, dirname, extname, isAbsolute, join, sep } from 'node:path';"
    )
    path_import_replacement = (
        new_path_line
        if has_create_hash
        else "import { createHash } from 'node:crypto';\n" + new_path_line
    )
    text = _replace_once(
        text,
        old_path_import,
        path_import_replacement,
        "main.mjs node:path import",
    )
    is_238 = "function isQualifiedId(" in text

    # 2. STATIC content types: append `; charset=utf-8`
    old_static = """const STATIC = {
  '/styles.css': ['styles.css', 'text/css'],
  '/app.js': ['app.js', 'application/javascript'],
  '/gif.js': ['gif.js', 'application/javascript'],
  '/hive.js': ['hive.js', 'application/javascript'],
  '/hive.css': ['hive.css', 'text/css'],
  // Inlined by app.js into the narrator frame's srcdoc; served as text.
  '/narrator_bootstrap.js': ['narrator_bootstrap.js', 'text/plain'],
};"""
    new_static = """const STATIC = {
  '/styles.css': ['styles.css', 'text/css; charset=utf-8'],
  '/app.js': ['app.js', 'application/javascript; charset=utf-8'],
  '/gif.js': ['gif.js', 'application/javascript; charset=utf-8'],
  '/hive.js': ['hive.js', 'application/javascript; charset=utf-8'],
  '/hive.css': ['hive.css', 'text/css; charset=utf-8'],
  // Inlined by app.js into the narrator frame's srcdoc; served as text.
  '/narrator_bootstrap.js': ['narrator_bootstrap.js', 'text/plain; charset=utf-8'],
};"""
    text = _replace_once(text, old_static, new_static, "main.mjs STATIC map")

    # 3. Transient Windows lock resilience in readCached() + shared LRU helper + lastGoodRosterCache
    old_read_cached = """const fileCache = new Map(); // path -> {key, text}
function readCached(path, maxBytes = Infinity) {
  const s = statOf(path);
  if (s.size < 0) { fileCache.delete(path); return { text: null, ...s }; }
  if (s.size > maxBytes) { fileCache.delete(path); return { text: null, tooLarge: true, ...s }; }
  const key = `${s.mtime}:${s.size}:${s.ino}`;
  const hit = fileCache.get(path);
  if (hit && hit.key === key) {
    fileCache.delete(path);
    fileCache.set(path, hit);
    return { text: hit.text, ...s };
  }
  let text = null;
  try {
    text = readFileSync(path, 'utf-8');
  } catch {
    return { text: null, ...s };
  }
  fileCache.delete(path);
  fileCache.set(path, { key, text });
  if (fileCache.size > 512) fileCache.delete(fileCache.keys().next().value);
  return { text, ...s };
}"""
    new_read_cached = """const IS_WIN = process.platform === 'win32';
const isTransientFsErr = (err) => {
  const code = typeof err === 'string' ? err : err?.code;
  return code === 'EBUSY' || code === 'EACCES' || code === 'EPERM' || code === 'EMFILE' || code === 'ENFILE';
};
function gmLruSet(map, key, val, limit = 512) {
  map.delete(key);
  map.set(key, val);
  if (map.size > limit) map.delete(map.keys().next().value);
  return val;
}

const fileCache = new Map(); // path -> {key, text, stat}
function readCached(path, maxBytes = Infinity) {
  const hit = fileCache.get(path);
  let fd = -1;
  try {
    fd = openSync(path, 'r');
    const fs = fstatSync(fd, { bigint: true });
    const s = {
      mtime: Number(fs.mtimeNs) / 1e6,
      size: Number(fs.size),
      ino: String(fs.ino),
      isFile: fs.isFile(),
      code: '',
    };
    if (!s.isFile) {
      fileCache.delete(path);
      return { text: null, ...s, size: -1 };
    }
    if (s.size > maxBytes) {
      fileCache.delete(path);
      return { text: null, tooLarge: true, ...s };
    }
    const key = `${s.mtime}:${s.size}:${s.ino}`;
    if (hit && hit.key === key) {
      gmLruSet(fileCache, path, hit, 512);
      return { text: hit.text, ...s };
    }
    const text = readFileSync(fd, 'utf-8');
    const stat = { mtime: s.mtime, size: s.size, ino: s.ino, isFile: true, code: '' };
    gmLruSet(fileCache, path, { key, text, stat }, 512);
    return { text, ...s };
  } catch (err) {
    const code = err?.code || '';
    if (isTransientFsErr(code) && hit) {
      gmLruSet(fileCache, path, hit, 512);
      return { text: hit.text, ...hit.stat };
    }
    if (!isTransientFsErr(code)) fileCache.delete(path);
    return { text: null, mtime: 0, size: -1, ino: '0', isFile: false, code };
  } finally {
    if (fd >= 0) try { closeSync(fd); } catch {}
  }
}"""
    text = _replace_once(text, old_read_cached, new_read_cached, "main.mjs readCached")

    # 4. titleCache TTL retry (60s) for empty results + LRU cap (512)
    conv_title_guard = "  if (!isValidId(conv)) return '';\n" if is_238 else ""
    old_title_cache = f"""const titleCache = new Map(); // conv -> string | Promise
function fetchTitle(conv) {{
  const exe = process.env.ANTIGRAVITY_AGENTAPI_EXE;
  const file = exe || 'agentapi';
  const args = [...(exe ? ['agentapi'] : []), 'get-conversation-metadata', conv];
  return new Promise((resolve) => {{
    execFile(file, args, {{ encoding: 'utf-8', timeout: 5000 }}, (err, stdout) => {{
      if (err) return resolve('');
      try {{
        const md = JSON.parse(stdout || '{{}}');
        resolve(md.title || md.summary || md.name || md.metadata?.title || md.conversation?.title || '');
      }} catch {{
        resolve('');
      }}
    }});
  }});
}}
function convTitle(conv) {{
{conv_title_guard}  const cached = titleCache.get(conv);
  if (typeof cached === 'string') return cached;
  if (!cached) titleCache.set(conv, fetchTitle(conv).then((t) => titleCache.set(conv, t)));
  return '';
}}"""
    new_title_cache = f"""const TITLE_EMPTY_RETRY_MS = 60 * 1000;
const TITLE_CACHE_MAX = 512;
const titleCache = new Map(); // conv -> {{title, pending, failedAt}}
function fetchTitle(conv) {{
  const exe = process.env.ANTIGRAVITY_AGENTAPI_EXE;
  const file = exe || 'agentapi';
  const args = [...(exe ? ['agentapi'] : []), 'get-conversation-metadata', conv];
  return new Promise((resolve) => {{
    execFile(file, args, {{ encoding: 'utf-8', timeout: 5000 }}, (err, stdout) => {{
      if (err) return resolve('');
      try {{
        const md = JSON.parse(stdout || '{{}}');
        resolve(md.title || md.summary || md.name || md.metadata?.title || md.conversation?.title || '');
      }} catch {{
        resolve('');
      }}
    }});
  }});
}}
function convTitle(conv) {{
{conv_title_guard}  const now = Date.now();
  const cached = titleCache.get(conv);
  if (cached) {{
    gmLruSet(titleCache, conv, cached, TITLE_CACHE_MAX);
    if (cached.title) return cached.title;
    if (cached.pending || (cached.failedAt && now - cached.failedAt < TITLE_EMPTY_RETRY_MS)) return '';
  }}
  gmLruSet(titleCache, conv, {{ title: '', pending: true, failedAt: 0 }}, TITLE_CACHE_MAX);
  fetchTitle(conv).then((t) => {{
    const next = t
      ? {{ title: t, pending: false, failedAt: 0 }}
      : {{ title: '', pending: false, failedAt: Date.now() }};
    gmLruSet(titleCache, conv, next, TITLE_CACHE_MAX);
  }});
  return '';
}}"""
    text = _replace_once(text, old_title_cache, new_title_cache, "main.mjs titleCache/convTitle")

    # 5. Last-good roster helper for rosterAt(), snapshot(), derivedBoard()
    if is_238:
        old_roster_at = """function rosterAt(appData, id) {
  const dir = swarmDir(appData, id);
  const { text } = readBrainFile(appData, dir && join(dir, 'members.json'));
  return text == null ? null : parseRoster(text);
}"""
        new_roster_at = """const lastGoodRosterCache = new Map(); // membersPath -> {file, roster}
function readRosterFile(appData, id) {
  const dir = swarmDir(appData, id);
  const membersPath = dir && join(dir, 'members.json');
  if (!membersPath) {
    return { file: { text: null, mtime: 0, size: -1, ino: '0', isFile: false, code: '' }, roster: null };
  }
  const file = readBrainFile(appData, membersPath);
  if (file.size < 0) {
    if (!isTransientFsErr(file.code)) lastGoodRosterCache.delete(membersPath);
    else {
      const prev = lastGoodRosterCache.get(membersPath);
      if (prev) return gmLruSet(lastGoodRosterCache, membersPath, prev, 256);
    }
    return { file, roster: null };
  }
  const parsed = file.text != null ? parseRoster(file.text) : null;
  if (parsed) {
    return gmLruSet(lastGoodRosterCache, membersPath, { file, roster: parsed }, 256);
  }
  const prev = lastGoodRosterCache.get(membersPath);
  if (prev) return gmLruSet(lastGoodRosterCache, membersPath, prev, 256);
  return { file, roster: null };
}

function rosterAt(appData, id) {
  return readRosterFile(appData, id).roster;
}"""
    else:
        old_roster_at = """function rosterAt(appData, id) {
  const { text } = readCached(join(swarmDir(appData, id), 'members.json'));
  return text == null ? null : parseRoster(text);
}"""
        new_roster_at = """const lastGoodRosterCache = new Map(); // membersPath -> {file, roster}
function readRosterFile(membersPath) {
  const file = readCached(membersPath);
  if (file.size < 0) {
    if (!isTransientFsErr(file.code)) lastGoodRosterCache.delete(membersPath);
    else {
      const prev = lastGoodRosterCache.get(membersPath);
      if (prev) return gmLruSet(lastGoodRosterCache, membersPath, prev, 256);
    }
    return { file, roster: null };
  }
  const parsed = file.text != null ? parseRoster(file.text) : null;
  if (parsed) {
    return gmLruSet(lastGoodRosterCache, membersPath, { file, roster: parsed }, 256);
  }
  const prev = lastGoodRosterCache.get(membersPath);
  if (prev) return gmLruSet(lastGoodRosterCache, membersPath, prev, 256);
  return { file, roster: null };
}

function rosterAt(appData, id) {
  return readRosterFile(join(swarmDir(appData, id), 'members.json')).roster;
}"""
    text = _replace_once(text, old_roster_at, new_roster_at, "main.mjs rosterAt")

    # 5b. Cache local worker conv -> swarm resolution (512-entry LRU + 4s negative miss TTL)
    if is_238:
        old_resolve = """function resolve(conv) {
  const own = locate(conv);
  if (own?.ambiguous) return { appData: null, swarm: null, member: null };
  if (own) {
    const roster = rosterAt(own.appData, own.id);
    return { appData: own.appData, swarm: own.id, member: memberNamed(roster, own.id) || memberNamed(roster, conv) };
  }
  // A remote swarm's dir holds only the anchor: in the coordinator's
  // conversation, or (on another node) in that node's never-run swarm root.
  const anchored = locateRemote(conv);
  if (anchored) {
    const roster = remoteWatch(anchored.anchor).roster;
    return { appData: anchored.appData, swarm: conv, member: memberNamed(roster, conv), remote: anchored.anchor };
  }
  for (const { appData, id } of listSwarmDirs()) {
    const member = memberNamed(rosterAt(appData, id), conv);
    if (member) return { appData, swarm: id, member };
  }
  // A worker of a remote swarm: its board lives under its parent (the
  // coordinator, or this node's swarm root), found by the rosters of the
  // anchored swarms on this host.
  const hit = remoteMemberOf(conv);
  if (hit) return hit;
  return { appData: null, swarm: null, member: null };
}"""
        new_resolve = """const LOCAL_CONV_SWARM_MAX = 512;
const LOCAL_CONV_MISS_TTL_MS = 4000;
const localConvSwarm = new Map(); // conv -> { appData, id }
const localConvMiss = new Map(); // conv -> timestamp ms

function resolve(conv) {
  const own = locate(conv);
  if (own?.ambiguous) return { appData: null, swarm: null, member: null };
  if (own) {
    localConvMiss.delete(conv);
    const roster = rosterAt(own.appData, own.id);
    return { appData: own.appData, swarm: own.id, member: memberNamed(roster, own.id) || memberNamed(roster, conv) };
  }
  // A remote swarm's dir holds only the anchor: in the coordinator's
  // conversation, or (on another node) in that node's never-run swarm root.
  const anchored = locateRemote(conv);
  if (anchored) {
    localConvMiss.delete(conv);
    const roster = remoteWatch(anchored.anchor).roster;
    return { appData: anchored.appData, swarm: conv, member: memberNamed(roster, conv), remote: anchored.anchor };
  }
  const cachedLocal = localConvSwarm.get(conv);
  if (cachedLocal) {
    if (hasSwarmFile(cachedLocal.appData, cachedLocal.id, 'members.json')) {
      const member = memberNamed(rosterAt(cachedLocal.appData, cachedLocal.id), conv);
      if (member) {
        gmLruSet(localConvSwarm, conv, cachedLocal, LOCAL_CONV_SWARM_MAX);
        return { appData: cachedLocal.appData, swarm: cachedLocal.id, member };
      }
    }
    localConvSwarm.delete(conv);
  }
  const missAt = localConvMiss.get(conv);
  const now = Date.now();
  if (!missAt || now - missAt >= LOCAL_CONV_MISS_TTL_MS) {
    for (const { appData, id } of listSwarmDirs()) {
      const member = memberNamed(rosterAt(appData, id), conv);
      if (member) {
        localConvMiss.delete(conv);
        gmLruSet(localConvSwarm, conv, { appData, id }, LOCAL_CONV_SWARM_MAX);
        return { appData, swarm: id, member };
      }
    }
    gmLruSet(localConvMiss, conv, now, LOCAL_CONV_SWARM_MAX);
  }
  // A worker of a remote swarm: its board lives under its parent (the
  // coordinator, or this node's swarm root), found by the rosters of the
  // anchored swarms on this host.
  const hit = REMOTE ? remoteMemberOf(conv) : null;
  if (hit) {
    localConvMiss.delete(conv);
    return hit;
  }
  return { appData: null, swarm: null, member: null };
}"""
    else:
        old_resolve = """function resolve(conv) {
  const own = locate(conv);
  if (own) return { appData: own, swarm: conv, member: memberNamed(rosterAt(own, conv), conv) };
  // A remote swarm's dir holds only the anchor: in the coordinator's
  // conversation, or (on another node) in that node's never-run swarm root.
  const anchored = locateRemote(conv);
  if (anchored) {
    const roster = remoteWatch(anchored.anchor).roster;
    return { appData: anchored.appData, swarm: conv, member: memberNamed(roster, conv), remote: anchored.anchor };
  }
  for (const { appData, id } of listSwarmDirs()) {
    const member = memberNamed(rosterAt(appData, id), conv);
    if (member) return { appData, swarm: id, member };
  }
  // A worker of a remote swarm: its board lives under its parent (the
  // coordinator, or this node's swarm root), found by the rosters of the
  // anchored swarms on this host.
  const hit = remoteMemberOf(conv);
  if (hit) return hit;
  return { appData: null, swarm: null, member: null };
}"""
        new_resolve = """const LOCAL_CONV_SWARM_MAX = 512;
const LOCAL_CONV_MISS_TTL_MS = 4000;
const localConvSwarm = new Map(); // conv -> { appData, id }
const localConvMiss = new Map(); // conv -> timestamp ms

function resolve(conv) {
  const own = locate(conv);
  if (own) {
    localConvMiss.delete(conv);
    return { appData: own, swarm: conv, member: memberNamed(rosterAt(own, conv), conv) };
  }
  // A remote swarm's dir holds only the anchor: in the coordinator's
  // conversation, or (on another node) in that node's never-run swarm root.
  const anchored = locateRemote(conv);
  if (anchored) {
    localConvMiss.delete(conv);
    const roster = remoteWatch(anchored.anchor).roster;
    return { appData: anchored.appData, swarm: conv, member: memberNamed(roster, conv), remote: anchored.anchor };
  }
  const cachedLocal = localConvSwarm.get(conv);
  if (cachedLocal) {
    if (existsSync(join(swarmDir(cachedLocal.appData, cachedLocal.id), 'members.json'))) {
      const member = memberNamed(rosterAt(cachedLocal.appData, cachedLocal.id), conv);
      if (member) {
        gmLruSet(localConvSwarm, conv, cachedLocal, LOCAL_CONV_SWARM_MAX);
        return { appData: cachedLocal.appData, swarm: cachedLocal.id, member };
      }
    }
    localConvSwarm.delete(conv);
  }
  const missAt = localConvMiss.get(conv);
  const now = Date.now();
  if (!missAt || now - missAt >= LOCAL_CONV_MISS_TTL_MS) {
    for (const { appData, id } of listSwarmDirs()) {
      const member = memberNamed(rosterAt(appData, id), conv);
      if (member) {
        localConvMiss.delete(conv);
        gmLruSet(localConvSwarm, conv, { appData, id }, LOCAL_CONV_SWARM_MAX);
        return { appData, swarm: id, member };
      }
    }
    gmLruSet(localConvMiss, conv, now, LOCAL_CONV_SWARM_MAX);
  }
  // A worker of a remote swarm: its board lives under its parent (the
  // coordinator, or this node's swarm root), found by the rosters of the
  // anchored swarms on this host.
  const hit = REMOTE ? remoteMemberOf(conv) : null;
  if (hit) {
    localConvMiss.delete(conv);
    return hit;
  }
  return { appData: null, swarm: null, member: null };
}"""
    text = _replace_once(text, old_resolve, new_resolve, "main.mjs resolve localConvSwarm cache")

    # 5c. CJK fullwidth question mark support in replyQuestion()
    old_reply_question = """function replyQuestion(text) {
  const plain = String(text || '')
    .replace(/```[\\s\\S]*?```/g, ' ')
    .replace(/^[ \\t]*<details\\b[\\s\\S]*?<\\/details>/gim, ' ')
    .replace(/^[ \\t]*>.*$/gm, ' ')
    .replace(/^[ \\t]*\\|.*\\|[ \\t]*$/gm, ' ')
    .replace(/^[ \\t]*#{1,6}\\s+.*$/gm, ' ')
    .replace(/`([^`\\n]*)`/g, (_, s) => s.replace(/\\?/g, ''))
    .replace(/!?\\[([^\\]]*)\\]\\([^)]*\\)/g, '$1')
    .replace(/https?:\\/\\/\\S+/g, ' ')
    .replace(/"[^"\\n]*"|“[^”\\n]*”/g, ' ')
    .replace(/(^|[\\s(])'([^'\\n]*)'(?=[\\s.,;:!?)]|$)/g, (_, pre, s) => `${pre}'${s.replace(/\\?/g, '')}'`)
    .replace(/\\*\\*|__/g, '');
  const qs = plain.split(/\\n+|(?<=[.!?])\\s+/).map((x) => x.replace(/^[\\s*-]+/, '').trim()).filter((x) => /\\?$/.test(x) && x.length > 3);
  return qs.length ? oneLine(qs[qs.length - 1], 200) : '';
}"""
    new_reply_question = """function replyQuestion(text) {
  const plain = String(text || '')
    .replace(/```[\\s\\S]*?```/g, ' ')
    .replace(/^[ \\t]*<details\\b[\\s\\S]*?<\\/details>/gim, ' ')
    .replace(/^[ \\t]*>.*$/gm, ' ')
    .replace(/^[ \\t]*\\|.*\\|[ \\t]*$/gm, ' ')
    .replace(/^[ \\t]*#{1,6}\\s+.*$/gm, ' ')
    .replace(/`([^`\\n]*)`/g, (_, s) => s.replace(/[?？]/g, ''))
    .replace(/!?\\[([^\\]]*)\\]\\([^)]*\\)/g, '$1')
    .replace(/https?:\\/\\/\\S+/g, ' ')
    .replace(/"[^"\\n]*"|“[^”\\n]*”/g, ' ')
    .replace(/(^|[\\s(])'([^'\\n]*)'(?=[\\s.,;:!?，。！？；：)]|$)/g, (_, pre, s) => `${pre}'${s.replace(/[?？]/g, '')}'`)
    .replace(/\\*\\*|__/g, '');
  const qs = plain.split(/\\n+|(?<=[.!?])\\s+|(?<=[。！？])\\s*/).map((x) => x.replace(/^[\\s*-]+/, '').trim()).filter((x) => /[?？]$/.test(x) && x.length > 3);
  return qs.length ? oneLine(qs[qs.length - 1], 200) : '';
}"""
    text = _replace_once(text, old_reply_question, new_reply_question, "main.mjs replyQuestion CJK")

    # 6. viewJsonCache LRU cap (512)
    old_view_cache_set = """    c = { key, error, good };
    viewJsonCache.set(id, c);
  }
  return { json: c.good?.json || null, mtime: c.good?.mtime || 0, error: c.error, refs: c.good?.refs || [] };"""
    new_view_cache_set = """    c = { key, error, good };
    gmLruSet(viewJsonCache, id, c, 512);
  } else {
    gmLruSet(viewJsonCache, id, c, 512);
  }
  return { json: c.good?.json || null, mtime: c.good?.mtime || 0, error: c.error, refs: c.good?.refs || [] };"""
    text = _replace_once(text, old_view_cache_set, new_view_cache_set, "main.mjs viewJsonCache LRU")

    # 7. allowedFilesOf() + canonicalFile() Windows path support
    if is_238:
        old_allowed_and_canon = """  const root = brainPrefix(appData);
  if (!root) return out;
  let seen = 0;
  for (const list of VIEW_LISTS) {
    if (!Array.isArray(json[list])) continue;
    for (const item of json[list]) {
      if (!Array.isArray(item?.actions)) continue;
      for (const a of item.actions) {
        if (a?.type !== 'file' || typeof a.target !== 'string' || Object.hasOwn(out, a.target)) continue;
        if (++seen > MAX_FILE_ACTIONS) return out;
        const real = canonicalFile(a.target, root);
        if (real) out[a.target] = pathToFileURL(real).href;
      }
    }
  }
  return out;
}

function canonicalFile(target, root) {
  if (!target || target.length > 4096 || !isAbsolute(target)) return null;
  if (/[%\\0\\\\]/.test(target)) return null;
  if (target.split('/').some((seg) => seg === '.' || seg === '..')) return null;
  try {
    const real = realpathSync(target);
    return real.startsWith(root) && statSync(real).isFile() ? real : null;
  } catch {
    return null;
  }
}"""
        new_allowed_and_canon = """  const root = brainPrefix(appData);
  if (!root) return out;
  let seen = 0;
  for (const list of VIEW_LISTS) {
    if (!Array.isArray(json[list])) continue;
    for (const item of json[list]) {
      if (!Array.isArray(item?.actions)) continue;
      for (const a of item.actions) {
        if (a?.type !== 'file' || typeof a.target !== 'string' || Object.hasOwn(out, a.target)) continue;
        if (++seen > MAX_FILE_ACTIONS) return out;
        const real = canonicalFile(a.target, root);
        if (real) out[a.target] = pathToFileURL(real).href;
      }
    }
  }
  return out;
}

const realpathCanon = (p) => (IS_WIN && typeof realpathSync.native === 'function' ? realpathSync.native(p) : realpathSync(p));

function canonicalFile(target, root) {
  if (!target || target.length > 4096 || !isAbsolute(target)) return null;
  if (IS_WIN) {
    if (/[%\\0]/.test(target)) return null;
    if (/^\\\\\\\\/.test(target) || /^\\/\\//.test(target)) return null;
    if (!/^[A-Za-z]:[\\\\/]/.test(target)) return null;
    if (target.split(/[\\\\/]/).some((seg) => seg === '.' || seg === '..')) return null;
  } else {
    if (/[%\\0\\\\]/.test(target)) return null;
    if (target.split('/').some((seg) => seg === '.' || seg === '..')) return null;
  }
  try {
    const real = realpathCanon(target);
    const underRoot = IS_WIN
      ? real.toLowerCase().startsWith(root.toLowerCase())
      : real.startsWith(root);
    return underRoot && statSync(real).isFile() ? real : null;
  } catch {
    return null;
  }
}"""
    else:
        old_allowed_and_canon = """  let brainReal;
  try {
    brainReal = realpathSync(join(appData, 'brain'));
  } catch {
    return out;
  }
  const root = brainReal.endsWith(sep) ? brainReal : brainReal + sep;
  let seen = 0;
  for (const list of VIEW_LISTS) {
    if (!Array.isArray(json[list])) continue;
    for (const item of json[list]) {
      if (!Array.isArray(item?.actions)) continue;
      for (const a of item.actions) {
        if (a?.type !== 'file' || typeof a.target !== 'string' || Object.hasOwn(out, a.target)) continue;
        if (++seen > MAX_FILE_ACTIONS) return out;
        const real = canonicalFile(a.target, root);
        if (real) out[a.target] = pathToFileURL(real).href;
      }
    }
  }
  return out;
}

function canonicalFile(target, root) {
  if (!target || target.length > 4096 || !isAbsolute(target)) return null;
  if (/[%\\0\\\\]/.test(target)) return null;
  if (target.split('/').some((seg) => seg === '.' || seg === '..')) return null;
  try {
    const real = realpathSync(target);
    return real.startsWith(root) && statSync(real).isFile() ? real : null;
  } catch {
    return null;
  }
}"""
        new_allowed_and_canon = """  let brainReal;
  try {
    brainReal = realpathCanon(join(appData, 'brain'));
  } catch {
    return out;
  }
  const root = brainReal.endsWith(sep) ? brainReal : brainReal + sep;
  let seen = 0;
  for (const list of VIEW_LISTS) {
    if (!Array.isArray(json[list])) continue;
    for (const item of json[list]) {
      if (!Array.isArray(item?.actions)) continue;
      for (const a of item.actions) {
        if (a?.type !== 'file' || typeof a.target !== 'string' || Object.hasOwn(out, a.target)) continue;
        if (++seen > MAX_FILE_ACTIONS) return out;
        const real = canonicalFile(a.target, root);
        if (real) out[a.target] = pathToFileURL(real).href;
      }
    }
  }
  return out;
}

const realpathCanon = (p) => (IS_WIN && typeof realpathSync.native === 'function' ? realpathSync.native(p) : realpathSync(p));

function canonicalFile(target, root) {
  if (!target || target.length > 4096 || !isAbsolute(target)) return null;
  if (IS_WIN) {
    if (/[%\\0]/.test(target)) return null;
    if (/^\\\\\\\\/.test(target) || /^\\/\\//.test(target)) return null;
    if (!/^[A-Za-z]:[\\\\/]/.test(target)) return null;
    if (target.split(/[\\\\/]/).some((seg) => seg === '.' || seg === '..')) return null;
  } else {
    if (/[%\\0\\\\]/.test(target)) return null;
    if (target.split('/').some((seg) => seg === '.' || seg === '..')) return null;
  }
  try {
    const real = realpathCanon(target);
    const underRoot = IS_WIN
      ? real.toLowerCase().startsWith(root.toLowerCase())
      : real.startsWith(root);
    return underRoot && statSync(real).isFile() ? real : null;
  } catch {
    return null;
  }
}"""
    text = _replace_once(text, old_allowed_and_canon, new_allowed_and_canon, "main.mjs allowedFilesOf/canonicalFile")

    # 8. snapshot() and derivedBoard() use readRosterFile() to retain last-good roster on transient lock/torn JSON
    if is_238:
        old_snapshot = """function snapshot(appData, id) {
  const dir = swarmDir(appData, id);
  const membersFile = readBrainFile(appData, dir && join(dir, 'members.json'));
  const board = readBrainBoard(appData, dir && join(dir, 'board.jsonl'));
  return buildSnapshot(appData, id, dir, {
    roster: parseRoster(membersFile.text || '') || { title: '', members: {} },
    msgs: board.msgs,
    sourceKey: `${membersFile.mtime}:${membersFile.size}:${membersFile.ino}|${board.mtime}:${board.size}:${board.ino}:${board.epoch}`,
    boardKey: `${board.mtime}:${board.size}:${board.ino}`,
    boardEpoch: board.epoch,
  });
}"""
        new_snapshot = """function snapshot(appData, id) {
  const dir = swarmDir(appData, id);
  const { file: membersFile, roster } = readRosterFile(appData, id);
  const board = readBrainBoard(appData, dir && join(dir, 'board.jsonl'));
  return buildSnapshot(appData, id, dir, {
    roster: roster || { title: '', members: {} },
    msgs: board.msgs,
    sourceKey: `${membersFile.mtime}:${membersFile.size}:${membersFile.ino}|${board.mtime}:${board.size}:${board.ino}:${board.epoch}`,
    boardKey: `${board.mtime}:${board.size}:${board.ino}`,
    boardEpoch: board.epoch,
  });
}"""
    else:
        old_snapshot = """function snapshot(appData, id) {
  const dir = swarmDir(appData, id);
  const membersFile = readCached(join(dir, 'members.json'));
  const board = readBoardCached(join(dir, 'board.jsonl'));
  return buildSnapshot(appData, id, dir, {
    roster: parseRoster(membersFile.text || '') || { title: '', members: {} },
    msgs: board.msgs,
    sourceKey: `${membersFile.mtime}:${membersFile.size}:${membersFile.ino}|${board.mtime}:${board.size}:${board.ino}:${board.epoch}`,
    boardKey: `${board.mtime}:${board.size}:${board.ino}`,
    boardEpoch: board.epoch,
  });
}"""
        new_snapshot = """function snapshot(appData, id) {
  const dir = swarmDir(appData, id);
  const { file: membersFile, roster } = readRosterFile(join(dir, 'members.json'));
  const board = readBoardCached(join(dir, 'board.jsonl'));
  return buildSnapshot(appData, id, dir, {
    roster: roster || { title: '', members: {} },
    msgs: board.msgs,
    sourceKey: `${membersFile.mtime}:${membersFile.size}:${membersFile.ino}|${board.mtime}:${board.size}:${board.ino}:${board.epoch}`,
    boardKey: `${board.mtime}:${board.size}:${board.ino}`,
    boardEpoch: board.epoch,
  });
}"""
    text = _replace_once(text, old_snapshot, new_snapshot, "main.mjs snapshot")

    if is_238:
        old_derived_board = """  const dir = swarmDir(appData, id);
  const membersFile = readBrainFile(appData, dir && join(dir, 'members.json'));
  const board = readBrainBoard(appData, dir && join(dir, 'board.jsonl'));
  return derivedBoardOf(appData, id, {
    roster: parseRoster(membersFile.text || '') || { title: '', members: {} },
    msgs: board.msgs, boardKey: `${board.mtime}:${board.size}:${board.ino}`, boardEpoch: board.epoch,
  });"""
        new_derived_board = """  const dir = swarmDir(appData, id);
  const { roster } = readRosterFile(appData, id);
  const board = readBrainBoard(appData, dir && join(dir, 'board.jsonl'));
  return derivedBoardOf(appData, id, {
    roster: roster || { title: '', members: {} },
    msgs: board.msgs, boardKey: `${board.mtime}:${board.size}:${board.ino}`, boardEpoch: board.epoch,
  });"""
    else:
        old_derived_board = """  const dir = swarmDir(appData, id);
  const membersFile = readCached(join(dir, 'members.json'));
  const board = readBoardCached(join(dir, 'board.jsonl'));
  return derivedBoardOf(appData, id, {
    roster: parseRoster(membersFile.text || '') || { title: '', members: {} },
    msgs: board.msgs, boardKey: `${board.mtime}:${board.size}:${board.ino}`, boardEpoch: board.epoch,
  });"""
        new_derived_board = """  const dir = swarmDir(appData, id);
  const { roster } = readRosterFile(join(dir, 'members.json'));
  const board = readBoardCached(join(dir, 'board.jsonl'));
  return derivedBoardOf(appData, id, {
    roster: roster || { title: '', members: {} },
    msgs: board.msgs, boardKey: `${board.mtime}:${board.size}:${board.ino}`, boardEpoch: board.epoch,
  });"""
    text = _replace_once(text, old_derived_board, new_derived_board, "main.mjs derivedBoard")

    # 9. swarmCLI() Windows path.delimiter + /[\\/]/ + PATHEXT resolution
    old_swarm_cli = """let cliPath = { at: 0, path: '' };
function swarmCLI() {
  const override = REMOTE.cliEnv && process.env[REMOTE.cliEnv];
  if (override && (!override.includes('/') || executable(override))) return override;
  if (Date.now() - cliPath.at < PROBE_TTL_MS) return cliPath.path;
  let path = '';
  for (const c of REMOTE.cli) {
    const hits = c.includes('/') ? [c] : (process.env.PATH || '').split(':').filter(Boolean).map((d) => join(d, c));
    path = hits.find(executable) || '';
    if (path) break;
  }
  cliPath = { at: Date.now(), path: path || REMOTE.cli[REMOTE.cli.length - 1] };
  return cliPath.path;
}"""
    new_swarm_cli = """function resolveExecutable(candidate) {
  if (!IS_WIN || extname(candidate)) return executable(candidate) ? candidate : '';
  const exts = [...new Set(
    (process.env.PATHEXT || '.EXE;.CMD;.BAT;.COM')
      .split(';').map((e) => e.trim().toLowerCase()).filter(Boolean)
  )];
  for (const p of [candidate, ...exts.map((e) => candidate + e)]) {
    if (executable(p)) return p;
  }
  return '';
}

let cliPath = { at: 0, path: '' };
function swarmCLI() {
  const override = REMOTE.cliEnv && process.env[REMOTE.cliEnv];
  if (override) {
    if (!/[\\\\/]/.test(override)) return override;
    const hit = resolveExecutable(override);
    if (hit) return hit;
  }
  if (Date.now() - cliPath.at < PROBE_TTL_MS) return cliPath.path;
  let path = '';
  const pathDirs = (process.env.PATH || '').split(delimiter).filter(Boolean);
  for (const c of REMOTE.cli) {
    if (/[\\\\/]/.test(c)) {
      path = resolveExecutable(c);
    } else {
      for (const d of pathDirs) {
        path = resolveExecutable(join(d, c));
        if (path) break;
      }
    }
    if (path) break;
  }
  cliPath = { at: Date.now(), path: path || REMOTE.cli[REMOTE.cli.length - 1] };
  return cliPath.path;
}"""
    text = _replace_once(text, old_swarm_cli, new_swarm_cli, "main.mjs swarmCLI")

    # 10. Remote watcher resync(), startWatch() buf cap + stdin error/end, idle reaper stdin.end()
    old_resync = """function resync(w, why) {
  console.warn(`[swarm_board] resyncing the watcher of ${w.anchor.swarmId}: ${why}`);
  const c = w.child;
  w.child = null;
  w.exitedAt = Date.now();
  c?.kill();
}"""
    new_resync = """const WATCH_MAX_BUF_CHARS = 16 * 1024 * 1024;

function resync(w, why) {
  console.warn(`[swarm_board] resyncing the watcher of ${w.anchor.swarmId}: ${why}`);
  const c = w.child;
  w.child = null;
  w.exitedAt = Date.now();
  if (!w.loaded) {
    w.error = oneLine(String(why || 'swarm watcher resync'), 240);
    w.version++;
  }
  try { c?.stdin?.end(); } catch {}
  try { c?.kill(); } catch {}
}"""
    text = _replace_once(text, old_resync, new_resync, "main.mjs resync")

    old_start_watch_stdout = """  w.child = child;
  let buf = '';
  let errTail = '';
  child.stdout.setEncoding('utf-8');
  child.stdout.on('data', (chunk) => {
    if (w.child !== child) return; // replaced or resynced: ignore its tail
    buf += chunk;
    let i;
    while ((i = buf.indexOf('\\n')) >= 0) {
      const line = buf.slice(0, i);
      buf = buf.slice(i + 1);
      if (!line.trim()) continue;
      let doc;
      try {
        doc = JSON.parse(line);
      } catch (e) {
        resync(w, `bad line: ${e}`);
        return;
      }
      if (!applyDoc(w, doc)) {
        resync(w, `delta since #${doc?.since} does not follow the held messages`);
        return;
      }
    }
  });"""
    new_start_watch_stdout = """  w.child = child;
  child.stdin?.on('error', () => {});
  let buf = '';
  let errTail = '';
  child.stdout.setEncoding('utf-8');
  child.stdout.on('data', (chunk) => {
    if (w.child !== child) return; // replaced or resynced: ignore its tail
    buf += chunk;
    let i;
    while ((i = buf.indexOf('\\n')) >= 0) {
      if (i > WATCH_MAX_BUF_CHARS) {
        buf = '';
        resync(w, `watcher line exceeded ${WATCH_MAX_BUF_CHARS} chars`);
        return;
      }
      const line = buf.slice(0, i);
      buf = buf.slice(i + 1);
      if (!line.trim()) continue;
      let doc;
      try {
        doc = JSON.parse(line);
      } catch (e) {
        resync(w, `bad line: ${e}`);
        return;
      }
      if (!applyDoc(w, doc)) {
        resync(w, `delta since #${doc?.since} does not follow the held messages`);
        return;
      }
    }
    if (buf.length > WATCH_MAX_BUF_CHARS) {
      buf = '';
      resync(w, `watcher buffer exceeded ${WATCH_MAX_BUF_CHARS} chars`);
      return;
    }
  });"""
    text = _replace_once(text, old_start_watch_stdout, new_start_watch_stdout, "main.mjs startWatch stdout")

    old_idle_reaper = """    if (w.child) {
      const c = w.child;
      w.child = null;
      c.kill();
    }
    watches.delete(id);
  }
}, 10 * 1000).unref();"""
    new_idle_reaper = """    if (w.child) {
      const c = w.child;
      w.child = null;
      try { c.stdin?.end(); } catch {}
      try { c.kill(); } catch {}
    }
    watches.delete(id);
  }
}, 10 * 1000).unref();

function cleanupWatches() {
  for (const [id, w] of watches) {
    if (w.child) {
      const c = w.child;
      w.child = null;
      try { c.stdin?.end(); } catch {}
      try { c.kill(); } catch {}
    }
    watches.delete(id);
  }
}"""
    text = _replace_once(text, old_idle_reaper, new_idle_reaper, "main.mjs idle watcher reaper")

    # 11. convSwarm LRU cap (512)
    old_conv_swarm_hit = """  const cached = convSwarm.get(conv);
  if (cached) {
    const roster = remoteWatch(cached.anchor).roster;"""
    new_conv_swarm_hit = """  const cached = convSwarm.get(conv);
  if (cached) {
    gmLruSet(convSwarm, conv, cached, 512);
    const roster = remoteWatch(cached.anchor).roster;"""
    text = _replace_once(text, old_conv_swarm_hit, new_conv_swarm_hit, "main.mjs convSwarm hit")

    old_conv_swarm_set = "      convSwarm.set(conv, { appData, id, anchor });"
    new_conv_swarm_set = "      gmLruSet(convSwarm, conv, { appData, id, anchor }, 512);"
    text = _replace_once(text, old_conv_swarm_set, new_conv_swarm_set, "main.mjs convSwarm set")

    # 12. SHOT_RE Windows absolute path support
    old_shot_re = (
        r"const SHOT_RE = /^\s*(?:[-*]\s*)?screenshot:\s*`?(\/[^\s`|]+\.(?:png|jpe?g|webp))`?\s*(?:\|\s*(.+?))?\s*$/gim;"
    )
    new_shot_re = (
        r"const SHOT_RE = /^\s*(?:[-*]\s*)?screenshot:\s*`?((?:\/(?!\/)|[A-Za-z]:[\\/])[^\s`|]+\.(?:png|jpe?g|webp))`?\s*(?:\|\s*(.+?))?\s*$/gim;"
    )
    text = _replace_once(text, old_shot_re, new_shot_re, "main.mjs SHOT_RE")

    # 13. Inject hardened GEMINI_SWARM_SKIN_V1 /api/skin-info & /api/sprite + harden /api/frame
    skin_version_js = json.dumps(str(skin_version))
    sprite_block = (
        f"// === {GEMINI_MARKER} ({MAIN_PATCH_MARKER}): Static sprite & skin-info API ===\n"
        f"const SKIN_VERSION = {skin_version_js};\n"
        r"""const SKIN_SPRITES_DIR = join(__dirname, 'sprites');
const SKIN_ROLE_RE = /^(?:queen|c0[0-9]|c1[01])$/;
const SKIN_STATE_RE = /^(?:idle|working|waiting|resting|needs_you|stuck|done)$/;
const SKIN_MIME = Object.assign(Object.create(null), {
  webp: 'image/webp',
  gif: 'image/gif',
  png: 'image/png',
});
const SKIN_CACHE_MAX_BYTES = 24 * 1024 * 1024;
const SKIN_MAX_SPRITE_BYTES = 8 * 1024 * 1024;
const SKIN_REV_TTL_MS = 5 * 1000;
const SKIN_FORMAT_ORDER = ['webp', 'gif', 'png'];
const skinCache = new Map(); // key -> { statKey, buf, bytes }
let skinCacheBytes = 0;
let skinRevCache = { at: 0, ok: false, rev: '', formats: [] };

function skinCacheDelete(key) {
  const prev = skinCache.get(key);
  if (!prev) return;
  skinCache.delete(key);
  skinCacheBytes = Math.max(0, skinCacheBytes - prev.bytes);
}

function skinCacheGet(key, statKey) {
  const hit = skinCache.get(key);
  if (!hit) return null;
  if (hit.statKey !== statKey) {
    skinCacheDelete(key);
    skinRevCache.at = 0;
    return null;
  }
  skinCache.delete(key);
  skinCache.set(key, hit);
  return hit.buf;
}

function skinCachePut(key, statKey, buf) {
  skinCacheDelete(key);
  const bytes = buf.length;
  if (bytes > SKIN_CACHE_MAX_BYTES) return;
  while (skinCacheBytes + bytes > SKIN_CACHE_MAX_BYTES && skinCache.size > 0) {
    skinCacheDelete(skinCache.keys().next().value);
  }
  skinCache.set(key, { statKey, buf, bytes });
  skinCacheBytes += bytes;
}

function computeSkinRev() {
  const queenIdle = statOf(join(SKIN_SPRITES_DIR, 'queen', 'idle.png'));
  if (queenIdle.size <= 0 || queenIdle.isFile === false) {
    return { ok: false, rev: '', formats: [] };
  }
  const h = createHash('sha256');
  h.update(`${SKIN_VERSION}\0`);
  const foundExts = new Set();
  const scanDir = (relDir) => {
    const fullDir = join(SKIN_SPRITES_DIR, relDir);
    for (const name of safeReaddir(fullDir).sort()) {
      const st = statOf(join(fullDir, name));
      if (st.size > 0 && st.isFile !== false) {
        h.update(`${relDir}/${name}:${st.mtime}:${st.size}:${st.ino}\n`);
        const ext = extname(name).slice(1).toLowerCase();
        if (Object.hasOwn(SKIN_MIME, ext)) foundExts.add(ext);
      }
    }
  };
  scanDir('queen');
  const workersDir = join(SKIN_SPRITES_DIR, 'workers');
  for (const role of safeReaddir(workersDir).sort()) {
    if (SKIN_ROLE_RE.test(role)) scanDir(join('workers', role));
  }
  const formats = SKIN_FORMAT_ORDER.filter((f) => foundExts.has(f));
  return { ok: true, rev: h.digest('hex').slice(0, 12), formats };
}

function getSkinRev(force = false) {
  const now = Date.now();
  if (!force && skinRevCache.at && now - skinRevCache.at < SKIN_REV_TTL_MS) {
    return skinRevCache;
  }
  const next = computeSkinRev();
  skinRevCache = { at: now, ...next };
  return skinRevCache;
}

app.api('/api/skin-info', () => {
  const info = getSkinRev(true);
  return {
    ok: info.ok,
    marker: 'GEMINI_SWARM_SKIN_V1',
    skin: 'gemini-catgirl',
    version: SKIN_VERSION,
    rev: info.rev,
    fps: 25,
    formats: info.formats,
    states: ['idle', 'working', 'waiting', 'resting', 'needs_you', 'stuck', 'done'],
  };
}, 'GET');

app.api('/api/sprite', (data) => {
  const notFound = () => new Response('not found', { status: 404, headers: { 'X-Content-Type-Options': 'nosniff' } });
  const role = typeof data.role === 'string' ? data.role : '';
  const state = typeof data.state === 'string' ? data.state : 'idle';
  const rawFmt = typeof data.fmt === 'string' ? data.fmt.toLowerCase() : (state === 'idle' ? 'png' : 'webp');
  if (!SKIN_ROLE_RE.test(role) || !SKIN_STATE_RE.test(state)) return notFound();
  if (!Object.hasOwn(SKIN_MIME, rawFmt)) return notFound();
  const fmt = state === 'idle' ? 'png' : rawFmt;
  const mime = SKIN_MIME[fmt];
  if (!mime) return notFound();

  const key = `${role}/${state}.${fmt}`;
  const filePath = role === 'queen'
    ? join(SKIN_SPRITES_DIR, 'queen', `${state}.${fmt}`)
    : join(SKIN_SPRITES_DIR, 'workers', role, `${state}.${fmt}`);
  const st = statOf(filePath);
  if (st.size < 0) {
    if (isTransientFsErr(st.code)) {
      const prev = skinCache.get(key);
      if (prev) {
        return new Response(prev.buf, {
          contentType: mime,
          headers: { 'Cache-Control': 'private, no-cache', 'X-Content-Type-Options': 'nosniff' },
        });
      }
      return new Response('sprite temporarily unavailable', {
        status: 503,
        headers: { 'Retry-After': '1', 'Cache-Control': 'no-store', 'X-Content-Type-Options': 'nosniff' },
      });
    }
    skinCacheDelete(key);
    return notFound();
  }
  const regularFile = typeof st.isFile === 'boolean' ? st.isFile : (() => { try { return statSync(filePath).isFile(); } catch { return false; } })();
  if (!regularFile || st.size <= 0 || st.size > SKIN_MAX_SPRITE_BYTES) {
    skinCacheDelete(key);
    return notFound();
  }
  const statKey = `${st.mtime}:${st.size}:${st.ino}`;
  let buf = skinCacheGet(key, statKey);
  if (!buf) {
    try {
      buf = readFileSync(filePath);
      if (buf.length <= 0 || buf.length > SKIN_MAX_SPRITE_BYTES) return notFound();
      skinCachePut(key, statKey, buf);
    } catch (err) {
      if (isTransientFsErr(err)) {
        return new Response('sprite temporarily unavailable', {
          status: 503,
          headers: { 'Retry-After': '1', 'Cache-Control': 'no-store', 'X-Content-Type-Options': 'nosniff' },
        });
      }
      skinCacheDelete(key);
      return notFound();
    }
  }
  const v = typeof data.v === 'string' ? data.v : '';
  const curRev = getSkinRev(false).rev;
  const cacheControl = v && curRev && v === curRev
    ? 'private, max-age=31536000, immutable'
    : (v ? 'private, no-cache' : 'private, max-age=3600');
  return new Response(buf, {
    contentType: mime,
    headers: { 'Cache-Control': cacheControl, 'X-Content-Type-Options': 'nosniff' },
  });
}, 'GET');
// === END GEMINI_SWARM_SKIN_V1 ===
"""
    )

    if is_238:
        old_frame_route_tail = """app.api('/api/frame', (data) => {
  const notFound = () => new Response('not found', { status: 404 });
  const conv = data.conversationId || app.config.conversationId || '';
  const target = typeof data.path === 'string' ? data.path : '';
  if (!isValidId(conv) || !target) return notFound();
  const { appData, swarm, remote } = resolve(conv);
  const dir = swarm ? swarmDir(appData, swarm) : null;
  if (!dir) return notFound();
  // The same view.json /api/swarm shows: the narrator's fallback dir and the
  // last good parse while the file is being rewritten, for file and remote
  // boards. Only the roster is read, not the whole board.
  const roster = remote ? remoteWatch(remote).roster : rosterAt(appData, swarm);
  const narratorName = roster ? pickNarrator(roster) : null;
  const view = readView(appData, swarm, dir, narratorName ? roster.members[narratorName] : null).view?.json;
  const frames = Array.isArray(view?.reel?.frames) ? view.reel.frames : [];
  const listed = frames.some((f) => f && f.path === target) || (BUILTIN_OVERVIEW && !frames.length &&
      postedFrames(roster || { members: {} }, remote ? remoteWatch(remote).messages :
        readBrainBoard(appData, join(dir, 'board.jsonl')).msgs).some((f) => f.path === target));
  if (!listed) return notFound();
  const type = FRAME_EXT[(target.match(/\\.[a-z]+$/i)?.[0] || '').toLowerCase()];
  const root = brainPrefix(appData);
  const real = type && root && canonicalFile(target, root);
  if (!real) return notFound();
  try {
    if (statSync(real).size > MAX_FRAME_BYTES) return notFound();
    return new Response(readFileSync(real), { contentType: type, headers: { 'Cache-Control': 'private, max-age=3600' } });
  } catch {
    return notFound();
  }
}, 'GET');"""
        new_frame_route_tail = sprite_block + "\n" + """app.api('/api/frame', (data) => {
  const notFound = () => new Response('not found', { status: 404, headers: { 'X-Content-Type-Options': 'nosniff' } });
  const conv = data.conversationId || app.config.conversationId || '';
  const target = typeof data.path === 'string' ? data.path : '';
  if (!isValidId(conv) || !target) return notFound();
  const { appData, swarm, remote } = resolve(conv);
  const dir = swarm ? swarmDir(appData, swarm) : null;
  if (!dir) return notFound();
  // The same view.json /api/swarm shows: the narrator's fallback dir and the
  // last good parse while the file is being rewritten, for file and remote
  // boards. Only the roster is read, not the whole board.
  const roster = remote ? remoteWatch(remote).roster : rosterAt(appData, swarm);
  const narratorName = roster ? pickNarrator(roster) : null;
  const view = readView(appData, swarm, dir, narratorName ? roster.members[narratorName] : null).view?.json;
  const frames = Array.isArray(view?.reel?.frames) ? view.reel.frames : [];
  const listed = frames.some((f) => f && f.path === target) || (BUILTIN_OVERVIEW && !frames.length &&
      postedFrames(roster || { members: {} }, remote ? remoteWatch(remote).messages :
        readBrainBoard(appData, join(dir, 'board.jsonl')).msgs).some((f) => f.path === target));
  if (!listed) return notFound();
  const type = FRAME_EXT[(target.match(/\\.[a-z]+$/i)?.[0] || '').toLowerCase()];
  const root = brainPrefix(appData);
  const real = type && root && canonicalFile(target, root);
  if (!real) return notFound();
  try {
    if (statSync(real).size > MAX_FRAME_BYTES) return notFound();
    return new Response(readFileSync(real), { contentType: type, headers: { 'Cache-Control': 'private, max-age=3600', 'X-Content-Type-Options': 'nosniff' } });
  } catch {
    return notFound();
  }
}, 'GET');"""
    else:
        old_frame_route_tail = """app.api('/api/frame', (data) => {
  const notFound = () => new Response('not found', { status: 404 });
  const conv = data.conversationId || app.config.conversationId || '';
  const target = typeof data.path === 'string' ? data.path : '';
  if (!conv || !ID_RE.test(conv) || !target) return notFound();
  const { appData, swarm, remote } = resolve(conv);
  if (!swarm) return notFound();
  // The same view.json /api/swarm shows: the narrator's fallback dir and the
  // last good parse while the file is being rewritten, for file and remote
  // boards. Only the roster is read, not the whole board.
  const roster = remote ? remoteWatch(remote).roster : rosterAt(appData, swarm);
  const narratorName = roster ? pickNarrator(roster) : null;
  const view = readView(appData, swarm, swarmDir(appData, swarm), narratorName ? roster.members[narratorName] : null).view?.json;
  const frames = Array.isArray(view?.reel?.frames) ? view.reel.frames : [];
  const listed = frames.some((f) => f && f.path === target) || (BUILTIN_OVERVIEW && !frames.length &&
      postedFrames(roster || { members: {} }, remote ? remoteWatch(remote).messages :
        readBoardCached(join(swarmDir(appData, swarm), 'board.jsonl')).msgs).some((f) => f.path === target));
  if (!listed) return notFound();
  const type = FRAME_EXT[(target.match(/\\.[a-z]+$/i)?.[0] || '').toLowerCase()];
  let brainReal;
  try { brainReal = realpathSync(join(appData, 'brain')); } catch { return notFound(); }
  const real = type && canonicalFile(target, brainReal.endsWith(sep) ? brainReal : brainReal + sep);
  if (!real) return notFound();
  try {
    if (statSync(real).size > MAX_FRAME_BYTES) return notFound();
    return new Response(readFileSync(real), { contentType: type, headers: { 'Cache-Control': 'private, max-age=3600' } });
  } catch {
    return notFound();
  }
}, 'GET');"""
        new_frame_route_tail = sprite_block + "\n" + """app.api('/api/frame', (data) => {
  const notFound = () => new Response('not found', { status: 404, headers: { 'X-Content-Type-Options': 'nosniff' } });
  const conv = data.conversationId || app.config.conversationId || '';
  const target = typeof data.path === 'string' ? data.path : '';
  if (!conv || !ID_RE.test(conv) || !target) return notFound();
  const { appData, swarm, remote } = resolve(conv);
  if (!swarm) return notFound();
  // The same view.json /api/swarm shows: the narrator's fallback dir and the
  // last good parse while the file is being rewritten, for file and remote
  // boards. Only the roster is read, not the whole board.
  const roster = remote ? remoteWatch(remote).roster : rosterAt(appData, swarm);
  const narratorName = roster ? pickNarrator(roster) : null;
  const view = readView(appData, swarm, swarmDir(appData, swarm), narratorName ? roster.members[narratorName] : null).view?.json;
  const frames = Array.isArray(view?.reel?.frames) ? view.reel.frames : [];
  const listed = frames.some((f) => f && f.path === target) || (BUILTIN_OVERVIEW && !frames.length &&
      postedFrames(roster || { members: {} }, remote ? remoteWatch(remote).messages :
        readBoardCached(join(swarmDir(appData, swarm), 'board.jsonl')).msgs).some((f) => f.path === target));
  if (!listed) return notFound();
  const type = FRAME_EXT[(target.match(/\\.[a-z]+$/i)?.[0] || '').toLowerCase()];
  let brainReal;
  try { brainReal = realpathCanon(join(appData, 'brain')); } catch { return notFound(); }
  const real = type && canonicalFile(target, brainReal.endsWith(sep) ? brainReal : brainReal + sep);
  if (!real) return notFound();
  try {
    if (statSync(real).size > MAX_FRAME_BYTES) return notFound();
    return new Response(readFileSync(real), { contentType: type, headers: { 'Cache-Control': 'private, max-age=3600', 'X-Content-Type-Options': 'nosniff' } });
  } catch {
    return notFound();
  }
}, 'GET');"""
    text = _replace_once(text, old_frame_route_tail, new_frame_route_tail, "main.mjs /api/frame")

    # 14. Clean exit handlers (SIGINT / SIGTERM / beforeExit) for active remote watchers
    old_app_run = "\napp.run();"
    new_app_run = """
let shuttingDown = false;
const shutdownOnSignal = (sig) => {
  if (shuttingDown) return;
  shuttingDown = true;
  cleanupWatches();
  process.exitCode = sig === 'SIGINT' ? 130 : 143;
  setTimeout(() => process.exit(), 500).unref();
  try { app.close().finally(() => process.exit()); } catch { process.exit(); }
};
process.once('SIGINT', () => shutdownOnSignal('SIGINT'));
process.once('SIGTERM', () => shutdownOnSignal('SIGTERM'));
process.on('beforeExit', cleanupWatches);

app.run();"""
    text = _replace_once(text, old_app_run, new_app_run, "main.mjs app.run exit cleanup")

    return text


def patch_board_cache_mjs(src_text: str) -> str:
    """Patch official `sidecars/swarm_board/board_cache.mjs` for Windows paths, bigint ino, and transient lock resilience."""
    text = _norm_lf(src_text)
    if BOARD_CACHE_PATCH_MARKER in text:
        return text

    # 1. statOf(): bigint stats (exact 64-bit NTFS ino as string), isFile, error code + transient err helper
    old_stat_of = """export function statOf(path) {
  try {
    const s = statSync(path);
    return { mtime: s.mtimeMs, size: s.size, ino: s.ino };
  } catch {
    return { mtime: 0, size: -1, ino: 0 };
  }
}"""
    new_stat_of = f"""// {GEMINI_MARKER} ({BOARD_CACHE_PATCH_MARKER}): bigint ino, transient lock resilience, Windows reel paths
const isTransientFsErr = (err) => {{
  const code = typeof err === 'string' ? err : err?.code;
  return code === 'EBUSY' || code === 'EACCES' || code === 'EPERM' || code === 'EMFILE' || code === 'ENFILE';
}};

export function statOf(path) {{
  try {{
    const s = statSync(path, {{ bigint: true }});
    return {{ mtime: Number(s.mtimeNs) / 1e6, size: Number(s.size), ino: String(s.ino), isFile: s.isFile(), code: '' }};
  }} catch (err) {{
    return {{ mtime: 0, size: -1, ino: '0', isFile: false, code: err?.code || '' }};
  }}
}}"""
    text = _replace_once(text, old_stat_of, new_stat_of, "board_cache.mjs statOf")

    # 2. readAppendedTail(): fstatSync with bigint
    old_append_fstat = """    fd = openSync(path, 'r');
    const fs = fstatSync(fd);
    if (fs.ino !== hit.ino || fs.size < hit.size || hit.readOffset > fs.size) return null;
    if (hit.headAnchor.length > 0) {
      const head = readExact(fd, hit.headAnchor.length, 0);
      if (!head || !head.equals(hit.headAnchor)) return null;
    }
    if (hit.anchor.length > 0) {
      const tail = readExact(fd, hit.anchor.length, hit.readOffset - hit.anchor.length);
      if (!tail || !tail.equals(hit.anchor)) return null;
    }
    const slice = readExact(fd, fs.size - hit.readOffset, hit.readOffset);
    if (!slice) return null;
    // Detect in-place mutation of an un-newlined trailing line.
    if (hit.rem.length > 0 && (slice.length < hit.rem.length || !slice.subarray(0, hit.rem.length).equals(hit.rem))) {
      return null;
    }
    const lastNl = slice.lastIndexOf(0x0a);
    let readOffset = hit.readOffset;
    let anchor = hit.anchor;
    let headAnchor = hit.headAnchor;
    let completeBuf = null;
    if (lastNl >= 0) {
      const completeLen = lastNl + 1;
      completeBuf = slice.subarray(0, completeLen);
      readOffset = hit.readOffset + completeLen;
      anchor = nextTailAnchor(hit.anchor, slice, completeLen);
      headAnchor = nextHeadAnchor(hit.headAnchor, slice, completeLen);
    }
    const remBuf = Buffer.from(slice.subarray(lastNl + 1));
    return { size: fs.size, mtime: fs.mtimeMs, ino: fs.ino, readOffset, anchor, headAnchor, completeBuf, remBuf };"""
    new_append_fstat = """    fd = openSync(path, 'r');
    const fs = fstatSync(fd, { bigint: true });
    const fSize = Number(fs.size), fMtime = Number(fs.mtimeNs) / 1e6, fIno = String(fs.ino);
    if (fIno !== hit.ino || fSize < hit.size || hit.readOffset > fSize) return null;
    if (hit.headAnchor.length > 0) {
      const head = readExact(fd, hit.headAnchor.length, 0);
      if (!head || !head.equals(hit.headAnchor)) return null;
    }
    if (hit.anchor.length > 0) {
      const tail = readExact(fd, hit.anchor.length, hit.readOffset - hit.anchor.length);
      if (!tail || !tail.equals(hit.anchor)) return null;
    }
    const slice = readExact(fd, fSize - hit.readOffset, hit.readOffset);
    if (!slice) return null;
    // Detect in-place mutation of an un-newlined trailing line.
    if (hit.rem.length > 0 && (slice.length < hit.rem.length || !slice.subarray(0, hit.rem.length).equals(hit.rem))) {
      return null;
    }
    const lastNl = slice.lastIndexOf(0x0a);
    let readOffset = hit.readOffset;
    let anchor = hit.anchor;
    let headAnchor = hit.headAnchor;
    let completeBuf = null;
    if (lastNl >= 0) {
      const completeLen = lastNl + 1;
      completeBuf = slice.subarray(0, completeLen);
      readOffset = hit.readOffset + completeLen;
      anchor = nextTailAnchor(hit.anchor, slice, completeLen);
      headAnchor = nextHeadAnchor(hit.headAnchor, slice, completeLen);
    }
    const remBuf = Buffer.from(slice.subarray(lastNl + 1));
    return { size: fSize, mtime: fMtime, ino: fIno, readOffset, anchor, headAnchor, completeBuf, remBuf };"""
    text = _replace_once(text, old_append_fstat, new_append_fstat, "board_cache.mjs readAppendedTail")

    # 3. probeFile(): preserve cache entry on transient stat error (only delete on ENOENT / non-transient)
    old_probe = """function probeFile(cache, path, maxAppendBytes = Infinity) {
  const s = statOf(path);
  if (s.size < 0) {
    cache.delete(path);
    return { status: 'missing', s };
  }
  const hit = cache.get(path);
  if (hit && hit.size === s.size && hit.mtime === s.mtime && hit.ino === s.ino) {
    return { status: 'hit', s, hit: touchCache(cache, path, hit) };
  }
  if (hit && hit.readOffset > 0 && s.size >= hit.size && s.ino === hit.ino && s.size - hit.readOffset <= maxAppendBytes) {
    const delta = readAppendedTail(path, hit);
    if (delta) return { status: 'append', s, hit, delta };
  }
  return { status: 'miss', s, hit };
}"""
    new_probe = """function probeFile(cache, path, maxAppendBytes = Infinity) {
  const s = statOf(path);
  const hit = cache.get(path);
  if (s.size < 0) {
    if (isTransientFsErr(s.code) && hit) {
      return { status: 'hit', s: { mtime: hit.mtime, size: hit.size, ino: hit.ino, isFile: true, code: s.code }, hit: touchCache(cache, path, hit) };
    }
    if (!isTransientFsErr(s.code)) cache.delete(path);
    return { status: 'missing', s };
  }
  if (hit && hit.size === s.size && hit.mtime === s.mtime && hit.ino === s.ino) {
    return { status: 'hit', s, hit: touchCache(cache, path, hit) };
  }
  if (hit && hit.readOffset > 0 && s.size >= hit.size && s.ino === hit.ino && s.size - hit.readOffset <= maxAppendBytes) {
    const delta = readAppendedTail(path, hit);
    if (delta) return { status: 'append', s, hit, delta };
  }
  return { status: 'miss', s, hit };
}"""
    text = _replace_once(text, old_probe, new_probe, "board_cache.mjs probeFile")

    # 4. readFullFile(): bigint fstatSync + distinguish transient errors from ENOENT
    old_read_full = """function readFullFile(path) {
  let fd = -1;
  try {
    fd = openSync(path, 'r');
    const fs = fstatSync(fd);
    const buf = readExact(fd, fs.size, 0);
    if (!buf) return null;
    const lastNl = buf.lastIndexOf(0x0a);
    const readOffset = lastNl >= 0 ? lastNl + 1 : 0;
    return {
      size: fs.size, mtime: fs.mtimeMs, ino: fs.ino, readOffset,
      anchor: Buffer.from(buf.subarray(Math.max(0, readOffset - ANCHOR_CHECK_BYTES), readOffset)),
      headAnchor: Buffer.from(buf.subarray(0, Math.min(ANCHOR_CHECK_BYTES, readOffset))),
      completeBuf: lastNl >= 0 ? buf.subarray(0, lastNl + 1) : null,
      remBuf: Buffer.from(buf.subarray(lastNl + 1)),
    };
  } catch {
    return null;
  } finally {
    if (fd >= 0) try { closeSync(fd); } catch {}
  }
}"""
    new_read_full = """function readFullFile(path) {
  let fd = -1;
  try {
    fd = openSync(path, 'r');
    const fs = fstatSync(fd, { bigint: true });
    const fSize = Number(fs.size), fMtime = Number(fs.mtimeNs) / 1e6, fIno = String(fs.ino);
    const buf = readExact(fd, fSize, 0);
    if (!buf) return { _err: true, transient: true, code: 'ESHORT' };
    const lastNl = buf.lastIndexOf(0x0a);
    const readOffset = lastNl >= 0 ? lastNl + 1 : 0;
    return {
      size: fSize, mtime: fMtime, ino: fIno, readOffset,
      anchor: Buffer.from(buf.subarray(Math.max(0, readOffset - ANCHOR_CHECK_BYTES), readOffset)),
      headAnchor: Buffer.from(buf.subarray(0, Math.min(ANCHOR_CHECK_BYTES, readOffset))),
      completeBuf: lastNl >= 0 ? buf.subarray(0, lastNl + 1) : null,
      remBuf: Buffer.from(buf.subarray(lastNl + 1)),
    };
  } catch (err) {
    return { _err: true, transient: isTransientFsErr(err), code: err?.code || '' };
  } finally {
    if (fd >= 0) try { closeSync(fd); } catch {}
  }
}"""
    text = _replace_once(text, old_read_full, new_read_full, "board_cache.mjs readFullFile")

    # 5. readBoardCached(): preserve prior cache entry on transient read error
    old_read_board_err = """  const isAppend = p.status === 'append';
  const chunk = isAppend ? p.delta : readFullFile(path);
  if (!chunk) {
    boardFileCache.delete(path);
    return { msgs: [], epoch: 0, ...p.s };
  }"""
    new_read_board_err = """  const isAppend = p.status === 'append';
  const chunk = isAppend ? p.delta : readFullFile(path);
  if (!chunk || chunk._err) {
    if (chunk?.transient && p.hit) {
      touchCache(boardFileCache, path, p.hit);
      return { msgs: p.hit.msgs, epoch: p.hit.epoch, mtime: p.hit.mtime, size: p.hit.size, ino: p.hit.ino };
    }
    if (!chunk?.transient) boardFileCache.delete(path);
    return { msgs: [], epoch: 0, ...p.s };
  }"""
    text = _replace_once(text, old_read_board_err, new_read_board_err, "board_cache.mjs readBoardCached error handling")

    # 6. readTranscriptTailFromEOF(): bigint fstatSync
    old_tail_eof = """    fd = openSync(path, 'r');
    const fs = fstatSync(fd);
    if (fs.size <= TRANSCRIPT_TAIL_BYTES) return null;
    for (let windowBytes = TRANSCRIPT_TAIL_BYTES; windowBytes < fs.size && windowBytes <= TRANSCRIPT_MAX_TAIL_BYTES; windowBytes *= 2) {
      const startPos = fs.size - windowBytes;
      const buf = readExact(fd, windowBytes, startPos);
      if (!buf) return null;
      const firstNl = buf.indexOf(0x0a);
      if (firstNl < 0) continue; // Single trailing line larger than windowBytes.
      const tailBuf = buf.subarray(firstNl + 1);
      const lastNl = tailBuf.lastIndexOf(0x0a);
      if (lastNl < 0) continue; // No complete line after discarded partial line.
      const completeBuf = tailBuf.subarray(0, lastNl + 1);
      const remBuf = tailBuf.subarray(lastNl + 1);
      const completeLines = nonEmptyLines(completeBuf);
      if (!completeLines.length) continue;
      const rem = remBuf.toString('utf-8');
      const hasRem = Boolean(rem.trim());
      const workLines = hasRem ? completeLines.concat([rem]) : completeLines;
      const inferred = inferStepCountFromTail(workLines);
      if (!inferred.ok) {
        if (inferred.missingIndex) return null;
        continue;
      }
      const totalLines = inferred.count;
      const completeCount = totalLines - (hasRem ? 1 : 0);
      const summary = summarizeLines(workLines, totalLines, fs.mtimeMs, true);
      if (!summary) continue;

      const readOffset = startPos + firstNl + 1 + lastNl + 1;
      const inBufEnd = firstNl + 1 + lastNl + 1;
      const anchor = inBufEnd >= ANCHOR_CHECK_BYTES
        ? Buffer.from(buf.subarray(inBufEnd - ANCHOR_CHECK_BYTES, inBufEnd))
        : readExact(fd, Math.min(ANCHOR_CHECK_BYTES, readOffset), Math.max(0, readOffset - ANCHOR_CHECK_BYTES));
      const headAnchor = readExact(fd, Math.min(ANCHOR_CHECK_BYTES, readOffset), 0);
      if (!anchor || !headAnchor) return null;
      return {
        key: `${fs.mtimeMs}:${fs.size}:${fs.ino}`, size: fs.size, mtime: fs.mtimeMs, ino: fs.ino,
        readOffset, anchor, headAnchor, rem: Buffer.from(remBuf), completeCount,
        tailLines: completeLines.slice(-TRANSCRIPT_TAIL_LINES), isPartial: true, summary,
      };
    }"""
    new_tail_eof = """    fd = openSync(path, 'r');
    const fs = fstatSync(fd, { bigint: true });
    const fSize = Number(fs.size), fMtime = Number(fs.mtimeNs) / 1e6, fIno = String(fs.ino);
    if (fSize <= TRANSCRIPT_TAIL_BYTES) return null;
    for (let windowBytes = TRANSCRIPT_TAIL_BYTES; windowBytes < fSize && windowBytes <= TRANSCRIPT_MAX_TAIL_BYTES; windowBytes *= 2) {
      const startPos = fSize - windowBytes;
      const buf = readExact(fd, windowBytes, startPos);
      if (!buf) return null;
      const firstNl = buf.indexOf(0x0a);
      if (firstNl < 0) continue; // Single trailing line larger than windowBytes.
      const tailBuf = buf.subarray(firstNl + 1);
      const lastNl = tailBuf.lastIndexOf(0x0a);
      if (lastNl < 0) continue; // No complete line after discarded partial line.
      const completeBuf = tailBuf.subarray(0, lastNl + 1);
      const remBuf = tailBuf.subarray(lastNl + 1);
      const completeLines = nonEmptyLines(completeBuf);
      if (!completeLines.length) continue;
      const rem = remBuf.toString('utf-8');
      const hasRem = Boolean(rem.trim());
      const workLines = hasRem ? completeLines.concat([rem]) : completeLines;
      const inferred = inferStepCountFromTail(workLines);
      if (!inferred.ok) {
        if (inferred.missingIndex) return null;
        continue;
      }
      const totalLines = inferred.count;
      const completeCount = totalLines - (hasRem ? 1 : 0);
      const summary = summarizeLines(workLines, totalLines, fMtime, true);
      if (!summary) continue;

      const readOffset = startPos + firstNl + 1 + lastNl + 1;
      const inBufEnd = firstNl + 1 + lastNl + 1;
      const anchor = inBufEnd >= ANCHOR_CHECK_BYTES
        ? Buffer.from(buf.subarray(inBufEnd - ANCHOR_CHECK_BYTES, inBufEnd))
        : readExact(fd, Math.min(ANCHOR_CHECK_BYTES, readOffset), Math.max(0, readOffset - ANCHOR_CHECK_BYTES));
      const headAnchor = readExact(fd, Math.min(ANCHOR_CHECK_BYTES, readOffset), 0);
      if (!anchor || !headAnchor) return null;
      return {
        key: `${fMtime}:${fSize}:${fIno}`, size: fSize, mtime: fMtime, ino: fIno,
        readOffset, anchor, headAnchor, rem: Buffer.from(remBuf), completeCount,
        tailLines: completeLines.slice(-TRANSCRIPT_TAIL_LINES), isPartial: true, summary,
      };
    }"""
    text = _replace_once(text, old_tail_eof, new_tail_eof, "board_cache.mjs readTranscriptTailFromEOF")

    # 7. readTranscriptCached(): preserve prior cache entry on transient read error (2.37.0 dropTail + 2.36.0 compatible)
    old_transcript_err_237 = """  const full = readFullFile(path);
  if (!full) {
    dropTail(path);
    transcriptCache.delete(path);
    return NO_TRANSCRIPT;
  }"""
    new_transcript_err_237 = """  const full = readFullFile(path);
  if (!full || full._err) {
    if (full?.transient && p.hit) {
      return touchCache(transcriptCache, path, p.hit);
    }
    if (!full?.transient) {
      dropTail(path);
      transcriptCache.delete(path);
    }
    return NO_TRANSCRIPT;
  }"""
    old_transcript_err_236 = """  const full = readFullFile(path);
  if (!full) {
    transcriptCache.delete(path);
    return NO_TRANSCRIPT;
  }"""
    new_transcript_err_236 = """  const full = readFullFile(path);
  if (!full || full._err) {
    if (full?.transient && p.hit) {
      return touchCache(transcriptCache, path, p.hit);
    }
    if (!full?.transient) transcriptCache.delete(path);
    return NO_TRANSCRIPT;
  }"""
    if old_transcript_err_237 in text:
        text = _replace_once(text, old_transcript_err_237, new_transcript_err_237, "board_cache.mjs readTranscriptCached error handling (2.37+)")
    else:
        text = _replace_once(text, old_transcript_err_236, new_transcript_err_236, "board_cache.mjs readTranscriptCached error handling")

    # 8. viewReelFrames(): Windows path support
    old_view_reel = """const viewReelFrames = (snap) => Array.isArray(snap.view?.json?.reel?.frames)
  ? snap.view.json.reel.frames.filter((f) => f && typeof f.path === 'string' && f.path.startsWith('/')).slice(0, 40)
  : null;"""
    new_view_reel = """const REEL_ABS_PATH_RE = /^(?:\\/(?!\\/)|[A-Za-z]:[\\\\/])/;
const viewReelFrames = (snap) => Array.isArray(snap.view?.json?.reel?.frames)
  ? snap.view.json.reel.frames.filter((f) => f && typeof f.path === 'string' && REEL_ABS_PATH_RE.test(f.path)).slice(0, 40)
  : null;"""
    text = _replace_once(text, old_view_reel, new_view_reel, "board_cache.mjs viewReelFrames")

    return text


def patch_narrator_bootstrap_js(src_text: str) -> str:
    """Patch official `sidecars/swarm_board/narrator_bootstrap.js` for body-null guard, mouseleave, subs snapshot, and lastHeight sync."""
    text = _norm_lf(src_text)
    if NARRATOR_PATCH_MARKER in text:
        return text

    # 1. Hoist `lastHeight` and update it inside `rendered()` + snapshot `[...subs]` in `deliver()`
    old_rendered_deliver = """  function rendered() {
    send({ type: 'RENDERED', as_of_seq: Number(data?.as_of_seq) || 0, height: height() });
  }

  function call(fn) {
    try {
      fn(data, meta);
    } catch (e) {
      reportError(e);
    }
  }

  let started = false;
  function deliver() {
    for (const fn of subs) call(fn);
    rendered();
  }"""
    new_rendered_deliver = f"""  // {GEMINI_MARKER} ({NARRATOR_PATCH_MARKER}): body guard, mouseleave hide, subs snapshot, lastHeight sync
  let lastHeight = 0;
  function rendered() {{
    const h = height();
    lastHeight = h;
    send({{ type: 'RENDERED', as_of_seq: Number(data?.as_of_seq) || 0, height: h }});
  }}

  function call(fn) {{
    try {{
      fn(data, meta);
    }} catch (e) {{
      reportError(e);
    }}
  }}

  let started = false;
  function deliver() {{
    for (const fn of [...subs]) call(fn);
    rendered();
  }}"""
    text = _replace_once(text, old_rendered_deliver, new_rendered_deliver, "narrator_bootstrap.js rendered/deliver")

    # 2. Guard `if (!document.body) return null;` in ensureButton() + null check in mouseover + mouseleave hide
    old_hover_block = """  function ensureButton() {
    // Templates often re-render the whole body, which drops the button.
    if (btn && btn.isConnected) return btn;
    if (btn) {
      document.body.appendChild(btn);
      return btn;
    }
    btn = document.createElement('button');
    btn.type = 'button';
    btn.textContent = '💬';
    btn.title = 'Give feedback on this item';
    btn.setAttribute('aria-label', 'Give feedback on this item');
    btn.style.cssText = 'position:absolute;z-index:2147483647;display:none;width:24px;height:24px;' +
        'padding:0;border-radius:6px;border:1px solid var(--border, rgba(0,0,0,.15));' +
        'background:var(--card, #fff);color:var(--foreground, #222);font-size:13px;line-height:22px;' +
        'cursor:pointer;box-shadow:0 1px 3px rgba(0,0,0,.15)';
    btn.addEventListener('click', (e) => {
      e.preventDefault();
      e.stopPropagation();
      if (hoverId) send({ type: 'FEEDBACK_INTENT', target_id: hoverId });
    });
    document.body.appendChild(btn);
    return btn;
  }
  document.addEventListener('mouseover', (e) => {
    if (btn && (e.target === btn)) return;
    const el = e.target instanceof Element ? e.target.closest('[data-narrator-id]') : null;
    if (!el) {
      if (btn) btn.style.display = 'none';
      hoverId = '';
      return;
    }
    const b = ensureButton();
    hoverId = el.getAttribute('data-narrator-id') || '';
    const r = el.getBoundingClientRect();
    b.style.top = `${window.scrollY + r.top + 4}px`;
    b.style.left = `${window.scrollX + Math.max(0, r.right - 28)}px`;
    b.style.display = 'block';
  });

  // Keep the parent's frame height in step with the content.
  let lastHeight = 0;"""
    new_hover_block = """  function ensureButton() {
    // Templates often re-render the whole body, which drops the button.
    if (!document.body) return null;
    if (btn && btn.isConnected) return btn;
    if (btn) {
      document.body.appendChild(btn);
      return btn;
    }
    btn = document.createElement('button');
    btn.type = 'button';
    btn.textContent = '💬';
    btn.title = 'Give feedback on this item';
    btn.setAttribute('aria-label', 'Give feedback on this item');
    btn.style.cssText = 'position:absolute;z-index:2147483647;display:none;width:24px;height:24px;' +
        'padding:0;border-radius:6px;border:1px solid var(--border, rgba(0,0,0,.15));' +
        'background:var(--card, #fff);color:var(--foreground, #222);font-size:13px;line-height:22px;' +
        'cursor:pointer;box-shadow:0 1px 3px rgba(0,0,0,.15)';
    btn.addEventListener('click', (e) => {
      e.preventDefault();
      e.stopPropagation();
      if (hoverId) send({ type: 'FEEDBACK_INTENT', target_id: hoverId });
    });
    document.body.appendChild(btn);
    return btn;
  }
  document.addEventListener('mouseover', (e) => {
    if (btn && (e.target === btn)) return;
    const el = e.target instanceof Element ? e.target.closest('[data-narrator-id]') : null;
    if (!el) {
      if (btn) btn.style.display = 'none';
      hoverId = '';
      return;
    }
    const b = ensureButton();
    if (!b) return;
    hoverId = el.getAttribute('data-narrator-id') || '';
    const r = el.getBoundingClientRect();
    b.style.top = `${window.scrollY + r.top + 4}px`;
    b.style.left = `${window.scrollX + Math.max(0, r.right - 28)}px`;
    b.style.display = 'block';
  });
  document.addEventListener('mouseleave', () => {
    if (btn) btn.style.display = 'none';
    hoverId = '';
  });

  // Keep the parent's frame height in step with the content."""
    text = _replace_once(text, old_hover_block, new_hover_block, "narrator_bootstrap.js hover/lastHeight")

    return text


__all__ = [
    "GEMINI_MARKER",
    "MAIN_PATCH_MARKER",
    "BOARD_CACHE_PATCH_MARKER",
    "NARRATOR_PATCH_MARKER",
    "patch_main_mjs",
    "patch_board_cache_mjs",
    "patch_narrator_bootstrap_js",
]
