#!/usr/bin/env python3
"""Pure-Python patcher for Antigravity builtin Swarm board frontend (`app.js`, `index.html`).

Applies GEMINI_SWARM_SKIN_V1 skin integration + Phase 2/3 frontend, CSP,
localization, accessibility, and GIF export enhancements onto official upstream
files while preserving LF line endings, enforcing unambiguous exact anchors
(count == 1), and guaranteeing clean idempotency.
"""

from __future__ import annotations

GEMINI_MARKER = "GEMINI_SWARM_SKIN_V1"
FRONTEND_FIX_MARKER = "GEMINI_SWARM_SKIN_FRONTEND_V2"
FRONTEND_P3_MARKER = "GEMINI_SWARM_SKIN_FRONTEND_V3"
HTML_FIX_MARKER = "GEMINI_SWARM_SKIN_HTML_V1"


def _replace_exact(text: str, old: str, new: str, label: str, target: str = "app.js") -> str:
    count = text.count(old)
    if count == 0:
        raise RuntimeError(f"[patch_frontend] Anchor not found in {target}: {label}")
    if count != 1:
        raise RuntimeError(
            f"[patch_frontend] Anchor matched {count} times (expected 1) in {target}: {label}"
        )
    return text.replace(old, new, 1)


def patch_app_js(src_text: str) -> str:
    """Patch official `sidecars/swarm_board/app.js` with skin hooks & frontend fixes."""
    # Always normalize to LF so output preserves clean Unix line endings.
    text = src_text.replace("\r\n", "\n").replace("\r", "\n")

    if FRONTEND_P3_MARKER in text:
        return text
    if FRONTEND_FIX_MARKER in text or GEMINI_MARKER in text:
        raise RuntimeError(
            "[patch_frontend] Input app.js already contains legacy "
            f"{GEMINI_MARKER}/{FRONTEND_FIX_MARKER} without {FRONTEND_P3_MARKER}; "
            "patch from clean official backup."
        )

    # 1. P1 #5 & Phase 3 CSP: Activate async font stylesheet without inline onload,
    #    and add AbortController + race timeout (10000ms) in getJson() so
    #    a stalled sidecar request can never deadlock pollInFlight forever.
    #    Preserves 2.38.0 `{ backgroundPoll = false }` & `X-Sidecar-Background-Poll: 1`.
    is_238_remote = "isRemoteHost" in text
    old_get_json = (
        """  // GET routes bypass token auth, so plain fetch works both in the iframe and standalone.
  async function getJson(path, { backgroundPoll = false } = {}) {
    const f = window.sidecar?.fetch ? window.sidecar.fetch.bind(window.sidecar) : fetch;
    const init = backgroundPoll
      ? { method: 'GET', headers: { 'X-Sidecar-Background-Poll': '1' } }
      : { method: 'GET' };
    const res = await f(path, init);
    if (!res.ok) throw new Error(`${path}: ${res.status}`);
    return res.json();
  }"""
        if "backgroundPoll = false" in text
        else """  // GET routes bypass token auth, so plain fetch works both in the iframe and standalone.
  async function getJson(path) {
    const f = window.sidecar?.fetch ? window.sidecar.fetch.bind(window.sidecar) : fetch;
    const res = await f(path, { method: 'GET' });
    if (!res.ok) throw new Error(`${path}: ${res.status}`);
    return res.json();
  }"""
    )
    text = _replace_exact(
        text,
        old_get_json,
        """  // GEMINI_SWARM_SKIN_FRONTEND_V3: activate async font stylesheets without inline onload (CSP script-src 'self').
  document.querySelectorAll('link[data-async-stylesheet="1"]').forEach((link) => {
    if (link.media !== 'print') return;
    const activate = () => { link.media = 'all'; };
    if (link.sheet) activate();
    else link.addEventListener('load', activate, { once: true });
  });

  // GET routes bypass token auth, so plain fetch works both in the iframe and standalone.
  // GEMINI_SWARM_SKIN_FRONTEND_V2: enforce fetch timeout so pollInFlight never deadlocks.
  async function getJson(path, optsOrTimeout = {}) {
    const isObj = optsOrTimeout && typeof optsOrTimeout === 'object';
    const backgroundPoll = Boolean(isObj && optsOrTimeout.backgroundPoll);
    const timeoutMs = typeof optsOrTimeout === 'number'
      ? optsOrTimeout
      : (isObj && typeof optsOrTimeout.timeoutMs === 'number' ? optsOrTimeout.timeoutMs : 10000);
    const f = window.sidecar?.fetch ? window.sidecar.fetch.bind(window.sidecar) : fetch;
    const ac = typeof AbortController === 'function' ? new AbortController() : null;
    let tid = 0;
    const timeout = new Promise((_, reject) => {
      tid = setTimeout(() => {
        try { ac?.abort(); } catch {}
        reject(new Error(`${path}: timeout after ${timeoutMs}ms`));
      }, timeoutMs);
    });
    try {
      const req = (async () => {
        const init = backgroundPoll
          ? { method: 'GET', headers: { 'X-Sidecar-Background-Poll': '1' } }
          : { method: 'GET' };
        if (ac) init.signal = ac.signal;
        const res = await f(path, init);
        if (!res.ok) throw new Error(`${path}: ${res.status}`);
        return res.json();
      })();
      req.catch(() => {});
      return await Promise.race([req, timeout]);
    } finally {
      clearTimeout(tid);
    }
  }""",
        "getJson timeout wrapper",
    )

    # 2. P1 #1 & Phase 3 hygiene:
    #    - Observe data-skin and data-gm-palette in addition to style so narrator iframe
    #      receives updated theme tokens on skin/palette changes.
    #    - Remove dead unused STATUS_TIP constant when present (removed upstream in 2.39.0).
    text = _replace_exact(
        text,
        """  new MutationObserver(() => {
    syncScheme();
    postTheme();
  }).observe(document.documentElement, { attributes: true, attributeFilter: ['style'] });""",
        """  new MutationObserver(() => {
    syncScheme();
    postTheme();
  }).observe(document.documentElement, { attributes: true, attributeFilter: ['style', 'data-skin', 'data-gm-palette'] });""",
        "root theme MutationObserver attributes",
    )
    dead_status_tip = "\n  const STATUS_TIP = { working: 'Active: mid-turn (thinking, running a tool, or waiting on the model)', waiting: 'Waiting: turn ended, asleep on the board until a post wakes it', killed: 'Killed: removed from the swarm' };"
    if dead_status_tip in text:
        text = _replace_exact(text, dead_status_tip, "", "dead STATUS_TIP removal")

    # 3. P2 #10: Gate highlightCitations() on seq <= (state.snap?.head || 0) and
    #    placeholder inline `...` code spans in md() before bold/italic regexes
    #    (preserving single-citation `#N` pills).
    text = _replace_exact(
        text,
        """  function highlightCitations(html) {
    return html
      .replace(CITATION_RE, (all, pre, digits) => {
        const seq = Number(digits);
        if (!Number.isInteger(seq) || seq <= 0) return all;
        const target = state.msgBySeq.get(seq);
        const tip = target ? `Go to #${seq} (${target.agent})` : `Go to #${seq}`;
        return `${pre}<button type="button" class="ref seq-ref" data-seq-ref="${seq}" data-ov-seq="${seq}" data-testid="swarm-seq-ref" title="${esc(tip)}">#${seq}</button>`;
      })
      .replace(/<code>(<button\\b[^>]*\\bseq-ref\\b[^>]*>#[0-9]+<\\/button>)<\\/code>/g, '<code class="seq-ref-only">$1</code>');
  }

  // Minimal, escape-first markdown renderer (headings, lists, code, bold, italics) + mentions + #seq citations.
  function md(src) {
    const lines = String(src || '').split('\\n');
    let out = '', inCode = false, code = [], inList = false;
    const inline = (t) => highlightCitations(highlightMentions(esc(t)
      .replace(/`([^`]+)`/g, '<code>$1</code>')
      .replace(/\\*\\*([^*]+)\\*\\*/g, '<strong>$1</strong>')
      .replace(/(^|\\W)\\*([^*]+)\\*(?=\\W|$)/g, '$1<em>$2</em>')));""",
        """  function highlightCitations(html) {
    const head = state.snap?.head || 0;
    return html
      .replace(CITATION_RE, (all, pre, digits) => {
        const seq = Number(digits);
        if (!Number.isInteger(seq) || seq <= 0 || seq > head) return all;
        const target = state.msgBySeq.get(seq);
        const tip = target ? `Go to #${seq} (${target.agent})` : `Go to #${seq}`;
        return `${pre}<button type="button" class="ref seq-ref" data-seq-ref="${seq}" data-ov-seq="${seq}" data-testid="swarm-seq-ref" title="${esc(tip)}">#${seq}</button>`;
      })
      .replace(/<code>(<button\\b[^>]*\\bseq-ref\\b[^>]*>#[0-9]+<\\/button>)<\\/code>/g, '<code class="seq-ref-only">$1</code>');
  }

  // Minimal, escape-first markdown renderer (headings, lists, code, bold, italics) + mentions + #seq citations.
  function md(src) {
    const lines = String(src || '').split('\\n');
    let out = '', inCode = false, code = [], inList = false;
    const inline = (t) => {
      const escaped = esc(t);
      const codeSpans = [];
      let sentinel = '\\uE000';
      while (escaped.includes(sentinel)) sentinel += '\\uE000';
      const masked = escaped.replace(/`([^`]+)`/g, (_, inner) => {
        const idx = codeSpans.push(inner) - 1;
        return `${sentinel}${idx}${sentinel}`;
      });
      const formatted = highlightCitations(highlightMentions(masked
        .replace(/\\*\\*([^*]+)\\*\\*/g, '<strong>$1</strong>')
        .replace(/(^|\\W)\\*([^*]+)\\*(?=\\W|$)/g, '$1<em>$2</em>')));
      if (!codeSpans.length) return formatted;
      const phRe = new RegExp(`${sentinel}(\\\\d+)${sentinel}`, 'g');
      return formatted.replace(phRe, (_, idxStr) => {
        const inner = codeSpans[Number(idxStr)];
        if (/^#[1-9]\\d{0,8}$/.test(inner)) {
          const cited = highlightCitations(inner);
          if (cited !== inner) return `<code class="seq-ref-only">${cited}</code>`;
        }
        return `<code>${inner}</code>`;
      });
    };""",
        "highlightCitations head check and md inline code placeholder",
    )

    # 4. P1 #4, P1 #2 (setLive), P1 #5 (pollRequested):
    #    - Track pollRequested so scheduleStaleRetry() / wakeIfVisible() triggers a fresh
    #      follow-up poll instead of dropping or burning staleRetried on an older in-flight poll.
    #    - Clear f-search, f-channel, .set classes, and replay.idx/animatedSeq in resetSwarm()
    #      (while preserving initial ?replay=N on first load before any swarm has been loaded).
    #    - Memoize setLive() in JS (lastLiveStale) instead of comparing live DOM textContent.
    text = _replace_exact(
        text,
        """  let wasHidden = isHidden();
  let pollTimer = 0;
  let pollInFlight = false;

  // Forget everything about the shown swarm (the swarm or "you" changed).
  function resetSwarm(id) {
    state.swarm = id;
    state.etag = '';
    state.snap = null;
    state.seenSeqs.clear();
    state.hiddenAgents.clear();
    state.channel = '';
    state.expanded.clear();
    state.firstLoad = true;
    state.stick = true;
    flushHistoryWaiters();
    Object.assign(state, freshCaches());
    $('f-agent').value = '';
    $('f-mention').value = '';
    replayStop();
    closeGifModal();
    frameTeardown();
    frame.failed = null;
    state.tabChosen = urlTabChosen;
  }""",
        """  let wasHidden = isHidden();
  let pollTimer = 0;
  let pollInFlight = false;
  let pollRequested = false;
  const tabScrollY = Object.create(null);

  // Forget everything about the shown swarm (the swarm or "you" changed).
  function resetSwarm(id) {
    const hadSwarm = Boolean(state.swarm || state.snap);
    state.swarm = id;
    state.etag = '';
    state.snap = null;
    state.seenSeqs.clear();
    state.hiddenAgents.clear();
    state.channel = '';
    state.expanded.clear();
    state.firstLoad = true;
    state.stick = true;
    flushHistoryWaiters();
    Object.assign(state, freshCaches());
    $('f-agent').value = '';
    $('f-mention').value = '';
    $('f-search').value = '';
    $('f-agent').classList.remove('set');
    $('f-mention').classList.remove('set');
    const fChan = $('f-channel');
    if (fChan) {
      fChan.value = '';
      fChan.classList.remove('set');
    }
    replayStop();
    if (hadSwarm) {
      replay.idx = null;
      replay.animatedSeq = null;
      for (const k of Object.keys(tabScrollY)) delete tabScrollY[k];
    }
    closeGifModal({ restoreFocus: false });
    frameTeardown();
    frame.failed = null;
    state.tabChosen = urlTabChosen;
  }""",
        "pollRequested declaration and resetSwarm filter/replay cleanup",
    )

    poll_hidden_cond = "isHidden() && (!state.swarm || isRemoteHost())" if is_238_remote else "isHidden() && !state.swarm"
    text = _replace_exact(
        text,
        f"""  function setLive(ok) {{
    const live = $('live');
    const stale = !ok;
    live.classList.toggle('stale', stale);
    const label = stale ? 'Reconnecting' : 'Live';
    if ($('live-label').textContent !== label) $('live-label').textContent = label;
    live.title = stale ? 'Lost contact with the swarm sidecar; retrying' : 'Updates automatically';
  }}

  async function poll() {{
    clearTimeout(pollTimer);
    pollTimer = 0;
    if ({poll_hidden_cond}) {{
      wasHidden = true;
      return;
    }}
    if (pollInFlight) return;
    pollInFlight = true;""",
        f"""  let lastLiveStale = false;
  function setLive(ok) {{
    const stale = !ok;
    if (lastLiveStale === stale) return;
    lastLiveStale = stale;
    const live = $('live');
    live.classList.toggle('stale', stale);
    $('live-label').textContent = stale ? 'Reconnecting' : 'Live';
    live.title = stale ? 'Lost contact with the swarm sidecar; retrying' : 'Updates automatically';
  }}

  async function poll() {{
    clearTimeout(pollTimer);
    pollTimer = 0;
    if ({poll_hidden_cond}) {{
      wasHidden = true;
      pollRequested = false;
      return;
    }}
    if (pollInFlight) {{
      pollRequested = true;
      return;
    }}
    pollInFlight = true;
    pollRequested = false;""",
        "setLive JS memo and pollRequested entry",
    )

    hidden_resched_cond = "state.swarm && !isRemoteHost()" if is_238_remote else "state.swarm"
    live_window_expr = "pollMs * 4" if is_238_remote else "POLL_MS * 4"
    text = _replace_exact(
        text,
        f"""      if (!r.unchanged) {{
        state.etag = r.etag;
        ingest(r);
      }} else {{
        settleParkedHistory(true);
        if (woke && state.snap && state.tab === 'graph') {{
          renderGraph();
        }} else if (woke && state.snap && rawOn() && state.tab === 'raw') {{
          renderRaw();
        }}
      }}
      if (woke && state.snap) {{
        if (feedShown()) {{
          measureClamps();
          keepPinned();
        }} else {{
          state.clampsDirty = true;
        }}
      }}
      showView('board');
    }} catch (e) {{
      console.warn(e);
      settleParkedHistory(false);
    }} finally {{
      pollInFlight = false;
      if (isHidden()) {{
        wasHidden = true;
        if ({hidden_resched_cond}) pollTimer = setTimeout(poll, HIDDEN_POLL_MS);
      }} else {{
        setLive(Date.now() - state.lastOk <= {live_window_expr});
        pollTimer = setTimeout(poll, delay);
      }}
    }}""",
        f"""      if (!r.unchanged) {{
        state.etag = r.etag;
        ingest(r);
      }} else {{
        if (!pollRequested) settleParkedHistory(true);
        if (woke && state.snap && state.tab === 'graph') {{
          renderGraph();
        }} else if (woke && state.snap && rawOn() && state.tab === 'raw') {{
          renderRaw();
        }}
      }}
      if (woke && state.snap) {{
        if (feedShown()) {{
          measureClamps();
          keepPinned();
        }} else {{
          state.clampsDirty = true;
        }}
      }}
      showView('board');
    }} catch (e) {{
      console.warn(e);
      if (!pollRequested) settleParkedHistory(false);
    }} finally {{
      pollInFlight = false;
      if (isHidden()) {{
        wasHidden = true;
        pollRequested = false;
        if ({hidden_resched_cond}) pollTimer = setTimeout(poll, HIDDEN_POLL_MS);
      }} else {{
        setLive(Date.now() - state.lastOk <= {live_window_expr});
        if (pollRequested) {{
          pollRequested = false;
          pollTimer = setTimeout(poll, 0);
        }} else {{
          pollTimer = setTimeout(poll, delay);
        }}
      }}
    }}""",
        "pollRequested settle deferral and follow-up scheduling",
    )

    # 5. P2 #13 & P1 #2:
    #    - Initialize window.SwarmHive = window.SwarmHive || {} before setting .hooks.
    #    - Memoize renderMeta() DOM writes in JS so 5s ticker never overwrites localized
    #      "Untitled swarm" or churns Text nodes.
    text = _replace_exact(
        text,
        """  {
    window.SwarmHive.hooks = {
      members: () => selectTab('members', false, true),
      member: (name) => {
        const target = name === 'coordinator' ? (window.SwarmHive?.leadName || 'coordinator') : name;
        const m = (state.snap?.members || []).find((x) => x.name === target);
        if (m?.conversation_id && canOpenConversation()) {
          openConversation(m.conversation_id);
        } else if (m) {
          $('f-agent').value = m.name;
          $('f-agent').classList.add('set');
          selectTab('feed', false, true);
          renderFeed();
        }
      },
    };
  }

  function renderMeta() {
    const s = state.snap;
    // Role workers (narrator, monitor, ...) are observers, not part of the
    // task-worker team: they are left out of the counts (and the graph).
    const team = s.members.filter((m) => !isRoleWorker(m));
    const visibleTeam = team.filter((m) => !m.killed);
    $('swarm-title').textContent = s.title || 'Untitled swarm';
    $('swarm-title').title = `${s.title || 'Untitled swarm'}\\nswarm ${s.id}\\n${s.dir || ''}`;
    if ($('swarm-meta').innerHTML !== '') $('swarm-meta').innerHTML = '';
    $('tab-count-feed').textContent = s.head ? String(s.head) : '';
    $('tab-count-members').textContent = visibleTeam.length ? String(visibleTeam.length) : '';
  }""",
        """  {
    window.SwarmHive = window.SwarmHive || {};
    window.SwarmHive.hooks = {
      members: () => selectTab('members', false, true),
      member: (name) => {
        const target = name === 'coordinator' ? (window.SwarmHive?.leadName || 'coordinator') : name;
        const m = (state.snap?.members || []).find((x) => x.name === target);
        if (m?.conversation_id && canOpenConversation()) {
          openConversation(m.conversation_id);
        } else if (m) {
          state.hiddenAgents.delete(m.name);
          $('f-agent').value = m.name;
          $('f-agent').classList.add('set');
          renderAgents();
          selectTab('feed', false, true);
          renderFeed();
        }
      },
    };
  }

  const lastMeta = { title: null, titleTip: null, feedCount: null, memCount: null };
  function renderMeta() {
    const s = state.snap;
    // Role workers (narrator, monitor, ...) are observers, not part of the
    // task-worker team: they are left out of the counts (and the graph).
    const team = s.members.filter((m) => !isRoleWorker(m));
    const visibleTeam = team.filter((m) => !m.killed);
    const titleText = s.title || 'Untitled swarm';
    const titleTip = `${titleText}\\nswarm ${s.id}\\n${s.dir || ''}`;
    const feedCount = s.head ? String(s.head) : '';
    const memCount = visibleTeam.length ? String(visibleTeam.length) : '';
    if (lastMeta.title !== titleText) {
      lastMeta.title = titleText;
      $('swarm-title').textContent = titleText;
    }
    if (lastMeta.titleTip !== titleTip) {
      lastMeta.titleTip = titleTip;
      $('swarm-title').title = titleTip;
    }
    if ($('swarm-meta').innerHTML !== '') $('swarm-meta').innerHTML = '';
    if (lastMeta.feedCount !== feedCount) {
      lastMeta.feedCount = feedCount;
      $('tab-count-feed').textContent = feedCount;
    }
    if (lastMeta.memCount !== memCount) {
      lastMeta.memCount = memCount;
      $('tab-count-members').textContent = memCount;
    }
  }""",
        "SwarmHive.hooks safe init and renderMeta JS memo",
    )

    # 6. P1 #2: Memoize renderChannels() and updateFilterToggle() in JS so localized
    #    "All" / "All channels" / "Filters" never cause innerHTML/title overwrite loops.
    text = _replace_exact(
        text,
        """  function renderChannels() {
    const chans = swarmChannels();
    const strip = $('channel-tabs');
    const wrap = $('f-channel-wrap');
    const on = chans.length > 0;
    strip.classList.toggle('hidden', !on);
    wrap.classList.toggle('hidden', !on);
    if (!on) {
      state.channel = '';
      if (strip.innerHTML !== '') strip.innerHTML = '';
      return;
    }
    const names = ['main', ...chans.map((c) => c.name)];
    if (state.channel && !names.includes(state.channel)) state.channel = '';
    const counts = state.channelCounts;
    const serverCounts = state.messagesOffset > 0 ? state.serverChannelCounts : null;
    const tab = (value, label, tip, extra = '') => {
      const sel = state.channel === value;
      return `<button type="button" role="tab" class="channel-tab ${sel ? 'on' : ''} ${extra}" data-channel="${esc(value)}" ` +
          `aria-selected="${sel}" tabindex="${sel ? 0 : -1}" title="${esc(tip)}" data-testid="swarm-channel-tab">${label}</button>`;
    };
    const byName = new Map(chans.map((c) => [c.name, c]));
    const html = tab('', 'All', 'Posts in every channel') + names.map((n) => {
      const c = byName.get(n);
      const count = serverCounts ? (serverCounts[n] || 0) : (counts.get(n) || 0);
      const tip = n === 'main' ? 'main: the whole swarm reads it' :
        `${n}${c?.topic ? ` · ${c.topic}` : ''}${c?.created_by ? `\\ncreated by ${c.created_by}` : ''}${c?.archived ? '\\narchived' : ''}`;
      return tab(n, `#${esc(n)}${count ? `<span class="chip-count">${count}</span>` : ''}`, tip, c?.archived ? 'archived' : '');
    }).join('');
    if (strip.innerHTML !== html) strip.innerHTML = html;
    const sel = $('f-channel');
    const opts = `<option value="">All channels</option>` +
        names.map((n) => `<option value="${esc(n)}">#${esc(n)}${byName.get(n)?.archived ? ' (archived)' : ''}</option>`).join('');
    if (sel.innerHTML !== opts) sel.innerHTML = opts;
    sel.value = state.channel;
    sel.classList.toggle('set', !!state.channel);
  }""",
        """  let lastChannelsHtml = '';
  let lastChannelsOpts = '';
  function renderChannels() {
    const chans = swarmChannels();
    const strip = $('channel-tabs');
    const wrap = $('f-channel-wrap');
    const on = chans.length > 0;
    strip.classList.toggle('hidden', !on);
    wrap.classList.toggle('hidden', !on);
    if (!on) {
      state.channel = '';
      if (lastChannelsHtml !== '' || strip.innerHTML !== '') {
        lastChannelsHtml = '';
        strip.innerHTML = '';
      }
      lastChannelsOpts = '';
      const sel = $('f-channel');
      if (sel) {
        sel.value = '';
        sel.classList.remove('set');
      }
      return;
    }
    const names = ['main', ...chans.map((c) => c.name)];
    if (state.channel && !names.includes(state.channel)) state.channel = '';
    const counts = state.channelCounts;
    const serverCounts = state.messagesOffset > 0 ? state.serverChannelCounts : null;
    const tab = (value, label, tip, extra = '') => {
      const sel = state.channel === value;
      return `<button type="button" role="tab" class="channel-tab ${sel ? 'on' : ''} ${extra}" data-channel="${esc(value)}" ` +
          `aria-selected="${sel}" tabindex="${sel ? 0 : -1}" title="${esc(tip)}" data-testid="swarm-channel-tab">${label}</button>`;
    };
    const byName = new Map(chans.map((c) => [c.name, c]));
    const html = tab('', 'All', 'Posts in every channel') + names.map((n) => {
      const c = byName.get(n);
      const count = serverCounts ? (serverCounts[n] || 0) : (counts.get(n) || 0);
      const tip = n === 'main' ? 'main: the whole swarm reads it' :
        `${n}${c?.topic ? ` · ${c.topic}` : ''}${c?.created_by ? `\\ncreated by ${c.created_by}` : ''}${c?.archived ? '\\narchived' : ''}`;
      return tab(n, `#${esc(n)}${count ? `<span class="chip-count">${count}</span>` : ''}`, tip, c?.archived ? 'archived' : '');
    }).join('');
    if (lastChannelsHtml !== html) {
      lastChannelsHtml = html;
      strip.innerHTML = html;
    }
    const sel = $('f-channel');
    const opts = `<option value="">All channels</option>` +
        names.map((n) => `<option value="${esc(n)}">#${esc(n)}${byName.get(n)?.archived ? ' (archived)' : ''}</option>`).join('');
    if (lastChannelsOpts !== opts) {
      lastChannelsOpts = opts;
      sel.innerHTML = opts;
    }
    sel.value = state.channel;
    sel.classList.toggle('set', !!state.channel);
  }""",
        "renderChannels JS memo",
    )

    text = _replace_exact(
        text,
        """  function updateFilterToggle() {
    const hidden = !!($('f-agent').value || $('f-mention').value || state.hiddenAgents.size);
    const t = $('f-toggle');
    t.classList.toggle('active', hidden);
    t.title = hidden ? 'Filters (active)' : 'Filters';
  }""",
        """  let lastFilterHidden = false;
  function updateFilterToggle() {
    const hidden = !!($('f-agent').value || $('f-mention').value || state.hiddenAgents.size);
    if (lastFilterHidden === hidden) return;
    lastFilterHidden = hidden;
    const t = $('f-toggle');
    t.classList.toggle('active', hidden);
    t.title = hidden ? 'Filters (active)' : 'Filters';
  }""",
        "updateFilterToggle JS memo",
    )

    # 7. P2 #12: Guard programmatic smooth scroll from #jump-latest so intermediate
    #    scroll events don't immediately clear state.stick.
    text = _replace_exact(
        text,
        """  function scrollToLatest(behavior = 'auto') {
    state.stick = true;
    window.scrollTo({ top: document.documentElement.scrollHeight, behavior });
  }""",
        """  let smoothStickTimer = 0;
  function endSmoothStick() {
    clearTimeout(smoothStickTimer);
    smoothStickTimer = 0;
  }
  function scrollToLatest(behavior = 'auto') {
    state.stick = true;
    endSmoothStick();
    if (behavior === 'smooth') {
      smoothStickTimer = setTimeout(endSmoothStick, 1000);
    }
    window.scrollTo({ top: document.documentElement.scrollHeight, behavior });
  }""",
        "scrollToLatest smooth stick guard",
    )

    # 8. P1 #2 (syncBanner memo) & P1 #1 (skinSig in renderFeed baseKey)
    text = _replace_exact(
        text,
        """  function earlierBannerHtml(hiddenCount, opts = {}) {
    if (hiddenCount <= 0) return '';
    return `<div class="feed-earlier"><button type="button" class="ghost-btn" data-load-earlier data-testid="swarm-load-earlier"${opts.loading ? ' disabled' : ''}>` +
        `${earlierBannerLabel(hiddenCount, opts)}</button></div>`;
  }""",
        """  function earlierBannerHtml(hiddenCount, opts = {}) {
    if (hiddenCount <= 0) return '';
    const label = earlierBannerLabel(hiddenCount, opts);
    return `<div class="feed-earlier"><button type="button" class="ghost-btn" data-load-earlier data-raw-label="${esc(label)}" data-testid="swarm-load-earlier"${opts.loading ? ' disabled' : ''}>` +
        `${label}</button></div>`;
  }""",
        "earlierBannerHtml raw-label attribute",
    )

    text = _replace_exact(
        text,
        """          if (btn.textContent !== label) btn.textContent = label;
          if (btn.disabled !== disabled) btn.disabled = disabled;""",
        """          if (btn.dataset.rawLabel !== label) {
            btn.dataset.rawLabel = label;
            btn.textContent = label;
          }
          if (btn.disabled !== disabled) btn.disabled = disabled;""",
        "syncBanner raw-label memo",
    )

    text = _replace_exact(
        text,
        """    const baseKey = [
      filterKey, limit, meSig, state.rosterKey, rosterSig, channelsSig,
      state.msgRewriteRev, state.messagesOffset,
      activeFilters && totalCount === 0 ? (loadingHistory ? 'L' : (state.historyError ? 'E' : '')) : '',
    ].join('\\x1e');""",
        """    const skinSig = window.SwarmHive?.isGeminiSkin?.() ? 'gm' : 'cl';
    const baseKey = [
      filterKey, limit, meSig, state.rosterKey, rosterSig, channelsSig,
      state.msgRewriteRev, state.messagesOffset, skinSig,
      activeFilters && totalCount === 0 ? (loadingHistory ? 'L' : (state.historyError ? 'E' : '')) : '',
    ].join('\\x1e');""",
        "renderFeed baseKey skinSig",
    )

    # 9. P2 #13: Guard SwarmHive.update?.() and SwarmHive.map?.()
    text = _replace_exact(
        text,
        """  function renderMembers() {
    // Drawn by hive.js, which index.html loads before this file.
    window.SwarmHive.update(state.snap, $('members'), { view: 'cards' });
  }""",
        """  function renderMembers() {
    // Drawn by hive.js, which index.html loads before this file.
    window.SwarmHive?.update?.(state.snap, $('members'), { view: 'cards' });
  }""",
        "renderMembers SwarmHive optional chain",
    )

    text = _replace_exact(
        text,
        """    if (hiveOn) {
      const cur = replaying && upto > 0 ? all[upto - 1] : null;
      window.SwarmHive.map(s, $('hive'), { seq: replaying ? (cur ? cur.seq : 0) : null });
      renderReplayBar(all, upto, cur);
      return;
    }""",
        """    if (hiveOn) {
      const cur = replaying && upto > 0 ? all[upto - 1] : null;
      window.SwarmHive?.map?.(s, $('hive'), { seq: replaying ? (cur ? cur.seq : 0) : null });
      renderReplayBar(all, upto, cur);
      return;
    }""",
        "renderGraph SwarmHive.map optional chain",
    )

    # 10. P1 #1 & P2 #7: Mentions Graph node-bee Gemini square icon + esc(beeSrc)
    text = _replace_exact(
        text,
        """        (beeSrc ? `<image class="node-bee" href="${beeSrc}" x="${beeX}" y="${p.y - 9}" width="22" height="18"/>` : '') +""",
        """        (beeSrc ? (window.SwarmHive?.isGeminiSkin?.() ? `<image class="node-bee gm-node-bee" href="${esc(beeSrc)}" x="${beeX}" y="${p.y - 11}" width="22" height="22" preserveAspectRatio="xMidYMid meet"/>` : `<image class="node-bee" href="${esc(beeSrc)}" x="${beeX}" y="${p.y - 9}" width="22" height="18"/>`) : '') +""",
        "Mentions graph node-bee SVG image",
    )

    # 11. P2 #11 & Phase 3 i18n/accessibility/GIF avatars:
    #     - Render `<b>${upto} of ${all.length}</b>` as a single clean text node for Chinese l10n
    #       (steps 0..9) and memoize replay label HTML to prevent MutationObserver churn.
    #     - Stop replay when tab !== 'graph' or pane is hidden inside replayTick().
    #     - Save & restore focus around #gif-modal open/close.
    #     - Preload same-origin/data-URL catgirl/bee sprites for Mention Graph GIF export and draw
    #       circular-clipped Gemini avatars (or crisp classic bees) inside nodes with safe fallback.
    text = _replace_exact(
        text,
        """    const label = $('replay-label');
    if (replay.idx === null) {
      label.innerHTML = `<b>${plural(total, 'post')}</b>` + (total > 1 && all.length ? ` over ${esc(fmtDur(msgMs(all[all.length - 1]) - t0))}` : '');
    } else {
      label.innerHTML = `<b>${upto}</b> of ${all.length}` + (current ? ` · #${current.seq} at ${esc(fmtClock(msgMs(current)))} (+${esc(fmtDur(msgMs(current) - t0))})` : '');
    }""",
        """    const label = $('replay-label');
    const labelHtml = replay.idx === null
      ? `<b>${plural(total, 'post')}</b>` + (total > 1 && all.length ? ` over ${esc(fmtDur(msgMs(all[all.length - 1]) - t0))}` : '')
      : `<b>${upto} of ${all.length}</b>` + (current ? ` · #${current.seq} at ${esc(fmtClock(msgMs(current)))} (+${esc(fmtDur(msgMs(current) - t0))})` : '');
    if (replay.lastLabelHtml !== labelHtml) {
      replay.lastLabelHtml = labelHtml;
      label.innerHTML = labelHtml;
    }""",
        "renderReplayBar single-node counter and memoized label",
    )

    text = _replace_exact(
        text,
        """  function replayTick() {
    const all = graphMsgs();""",
        """  function replayTick() {
    if (state.tab !== 'graph' || isHidden()) {
      replayStop();
      return;
    }
    const all = graphMsgs();""",
        "replayTick off-tab/hidden guard",
    )

    text = _replace_exact(
        text,
        """  // ---------- graph GIF export ----------
  let exportingGif = false;
  let activeGifModalUrl = null;""",
        """  // ---------- graph GIF export ----------
  let exportingGif = false;
  let activeGifModalUrl = null;
  let gifModalPrevFocus = null;""",
        "gifModalPrevFocus declaration",
    )

    text = _replace_exact(
        text,
        """  function closeGifModal() {
    const modal = $('gif-modal');
    if (modal) modal.classList.add('hidden');
    const img = $('gif-modal-img');
    if (img) img.removeAttribute('src');
    const open = $('gif-modal-open');
    if (open) open.removeAttribute('href');
    if (activeGifModalUrl) {
      try { URL.revokeObjectURL(activeGifModalUrl); } catch {}
      activeGifModalUrl = null;
    }
  }

  function showGifModal(blob, filename, title, metaText) {
    closeGifModal();
    const url = URL.createObjectURL(blob);
    activeGifModalUrl = url;
    const modal = $('gif-modal');
    if (!modal) {
      URL.revokeObjectURL(url);
      activeGifModalUrl = null;
      return false;
    }
    const titleEl = $('gif-modal-title');
    if (titleEl) titleEl.textContent = filename;
    const metaEl = $('gif-modal-meta');
    if (metaEl) metaEl.textContent = metaText;
    const img = $('gif-modal-img');
    if (img) {
      img.src = url;
      img.alt = `${title} graph replay`;
    }
    const open = $('gif-modal-open');
    if (open) open.href = url;
    modal.classList.remove('hidden');
    $('gif-modal-close')?.focus();
    return true;
  }""",
        """  function closeGifModal(opts) {
    const restoreFocus = opts && typeof opts === 'object' && 'restoreFocus' in opts ? Boolean(opts.restoreFocus) : true;
    const modal = $('gif-modal');
    const wasOpen = Boolean(modal && !modal.classList.contains('hidden'));
    if (modal) modal.classList.add('hidden');
    const img = $('gif-modal-img');
    if (img) img.removeAttribute('src');
    const open = $('gif-modal-open');
    if (open) open.removeAttribute('href');
    if (activeGifModalUrl) {
      try { URL.revokeObjectURL(activeGifModalUrl); } catch {}
      activeGifModalUrl = null;
    }
    const toRestore = gifModalPrevFocus;
    gifModalPrevFocus = null;
    if (restoreFocus && wasOpen) {
      if (toRestore?.isConnected && typeof toRestore.focus === 'function') {
        try { toRestore.focus(); } catch {}
      } else {
        try { $('graph-export-gif')?.focus(); } catch {}
      }
    }
  }

  function showGifModal(blob, filename, title, metaText) {
    const prevFocus = document.activeElement instanceof Element ? document.activeElement : null;
    closeGifModal({ restoreFocus: false });
    const url = URL.createObjectURL(blob);
    activeGifModalUrl = url;
    const modal = $('gif-modal');
    if (!modal) {
      URL.revokeObjectURL(url);
      activeGifModalUrl = null;
      return false;
    }
    gifModalPrevFocus = prevFocus;
    const titleEl = $('gif-modal-title');
    if (titleEl) titleEl.textContent = filename;
    const metaEl = $('gif-modal-meta');
    if (metaEl) metaEl.textContent = metaText;
    const img = $('gif-modal-img');
    if (img) {
      img.src = url;
      img.alt = `${title} graph replay`;
    }
    const open = $('gif-modal-open');
    if (open) open.href = url;
    modal.classList.remove('hidden');
    $('gif-modal-close')?.focus();
    return true;
  }""",
        "gif modal focus save and restore",
    )

    text = _replace_exact(
        text,
        """  function drawGraphFrame(ctx, {
    width, height, headerH, footerH, graphOffsetY, scale,
    theme, title, g, roster, expandAll, totalPosts, memberCount, totalDurMs,
    dotT, stepLabel, isOverview,
  }) {""",
        """  async function preloadGraphAvatars(nodeIds, timeoutMs = 2500) {
    const map = new Map();
    if (typeof Image !== 'function' || typeof window.SwarmHive?.beeSrc !== 'function') return map;
    const uniqueIds = [...new Set(nodeIds.filter(Boolean))];
    await Promise.allSettled(uniqueIds.map((id) => new Promise((resolve) => {
      let src = '';
      try { src = String(window.SwarmHive.beeSrc(id) || ''); } catch { resolve(); return; }
      // Strictly same-origin relative path or data:image/ URL so canvas getImageData cannot taint.
      if (!src || !((src.startsWith('/') && !src.startsWith('//')) || src.startsWith('data:image/'))) {
        resolve();
        return;
      }
      const img = new Image();
      img.decoding = 'async';
      let done = false;
      let tid = 0;
      const finish = () => {
        if (done) return;
        done = true;
        clearTimeout(tid);
        if (img.complete && img.naturalWidth > 0 && img.naturalHeight > 0) {
          map.set(id, img);
        }
        resolve();
      };
      tid = setTimeout(finish, timeoutMs);
      img.onload = finish;
      img.onerror = finish;
      img.src = src;
      if (typeof img.decode === 'function') {
        img.decode().then(finish, finish);
      } else if (img.complete) {
        finish();
      }
    })));
    return map;
  }

  function drawGraphFrame(ctx, {
    width, height, headerH, footerH, graphOffsetY, scale,
    theme, title, g, roster, expandAll, totalPosts, memberCount, totalDurMs,
    dotT, stepLabel, isOverview, avatars = null, isGemini = false,
  }) {""",
        "preloadGraphAvatars helper and drawGraphFrame signature",
    )

    text = _replace_exact(
        text,
        """    // 2. Nodes.
    for (const n of nodes) {
      const p = pos.get(n.id);
      const status = n.m?.status || '';
      const dotX = p.x - p.w / 2 + 14;
      const labelX = status ? dotX + 9 : p.x - p.w / 2 + 12;""",
        """    // 2. Nodes.
    for (const n of nodes) {
      const p = pos.get(n.id);
      const status = n.m?.status || '';
      const avImg = avatars?.get(n.id) || null;
      const hasAv = Boolean(avImg && avImg.complete && avImg.naturalWidth > 0);
      const beeX = p.x - p.w / 2 + 8;
      const dotX = hasAv ? beeX + 22 : p.x - p.w / 2 + 14;
      const dotY = hasAv ? p.y - 7 : p.y;
      const labelX = hasAv ? beeX + 28 : status ? dotX + 9 : p.x - p.w / 2 + 12;""",
        "drawGraphFrame node avatar coordinates",
    )

    text = _replace_exact(
        text,
        """      if (status) {
        ctx.beginPath();
        ctx.arc(dotX, p.y, 3.25, 0, Math.PI * 2);""",
        """      if (hasAv) {
        ctx.save();
        if (killed) {
          ctx.globalAlpha *= 0.5;
          if ('filter' in ctx) ctx.filter = 'grayscale(1)';
        }
        try {
          if (isGemini) {
            const size = 22;
            const cx = beeX + size / 2;
            const cy = p.y;
            ctx.imageSmoothingEnabled = true;
            ctx.beginPath();
            ctx.arc(cx, cy, size / 2, 0, Math.PI * 2);
            ctx.closePath();
            ctx.clip();
            const fit = Math.min(size / avImg.naturalWidth, size / avImg.naturalHeight);
            const dw = avImg.naturalWidth * fit;
            const dh = avImg.naturalHeight * fit;
            ctx.drawImage(avImg, cx - dw / 2, cy - dh / 2, dw, dh);
          } else {
            ctx.imageSmoothingEnabled = false;
            ctx.drawImage(avImg, beeX, p.y - 9, 22, 18);
          }
        } catch {}
        ctx.restore();
      }

      if (status) {
        ctx.beginPath();
        ctx.arc(dotX, dotY, hasAv ? 3 : 3.25, 0, Math.PI * 2);""",
        "drawGraphFrame draw circular catgirl or classic bee avatar",
    )

    # 12. P2 #13: Pre-open sandboxed GIF export popup synchronously before awaitFullHistory()
    #     and always close undelivered popup on early return or error in finally.
    text = _replace_exact(
        text,
        """    let popup = null;
    try {
      if (state.messagesOffset > 0 && !(await awaitFullHistory({ userAction: true }))) {
        return;
      }
      const cur = state.snap;
      if (!cur || cur.id !== s.id || state.messagesOffset > 0) return;
      const expandAll = $('g-all').checked;
      const hideInactive = $('g-hide-inactive')?.checked || false;
      const speed = parseFloat($('replay-speed').value) || 1;
      // Pin roster and messages to the starting snapshot so poll() updates
      // during async encoding yields cannot mutate Pass 2 mid-animation.
      const roster = (cur.members || []).map((m) => ({ ...m }));
      const snap = { ...cur, members: roster };
      const all = (cur.messages || []).filter((m) => !isControl(m) && !isRoleWorker(m.agent, roster));
      const svgWidth = $('graph')?.clientWidth || 0;
      const logicalW = Math.min(720, Math.max(520, Math.round(svgWidth || 640)));
      const title = cur.title || 'Untitled swarm';
      const filename = gifFilename(title);
      const theme = resolveGraphTheme();""",
        """    let popup = null;
    let popupDelivered = false;
    const theme = resolveGraphTheme();
    const initialFilename = gifFilename(s.title || 'Untitled swarm');
    // Host sidecar iframes omit allow-downloads but grant allow-popups +
    // allow-popups-to-escape-sandbox. Open an unsandboxed tab synchronously
    // inside this click handler before any async awaits consume user activation.
    const sandboxed = isDownloadSandboxed();
    if (sandboxed) {
      try {
        popup = window.open('', '_blank');
      } catch {
        popup = null;
      }
      if (popup) {
        try {
          const doc = popup.document;
          doc.title = `Exporting ${initialFilename}…`;
          doc.body.style.cssText =
            `margin:0;min-height:100vh;display:grid;place-items:center;` +
            `background:${theme.bg};color:${theme.fg};font:13px/1.5 ${theme.font};`;
          doc.body.textContent = `Rendering ${initialFilename}…`;
        } catch {
          try { popup.close(); } catch {}
          popup = null;
        }
      }
    }
    try {
      if (state.messagesOffset > 0 && !(await awaitFullHistory({ userAction: true }))) {
        return;
      }
      const cur = state.snap;
      if (!cur || cur.id !== s.id || state.messagesOffset > 0) return;
      const expandAll = $('g-all').checked;
      const hideInactive = $('g-hide-inactive')?.checked || false;
      const speed = parseFloat($('replay-speed').value) || 1;
      // Pin roster and messages to the starting snapshot so poll() updates
      // during async encoding yields cannot mutate Pass 2 mid-animation.
      const roster = (cur.members || []).map((m) => ({ ...m }));
      const snap = { ...cur, members: roster };
      const all = (cur.messages || []).filter((m) => !isControl(m) && !isRoleWorker(m.agent, roster));
      const svgWidth = $('graph')?.clientWidth || 0;
      const logicalW = Math.min(720, Math.max(520, Math.round(svgWidth || 640)));
      const title = cur.title || 'Untitled swarm';
      const filename = gifFilename(title);""",
        "exportGraphGif pre-open popup before awaitFullHistory",
    )

    text = _replace_exact(
        text,
        """      // Host sidecar iframes omit allow-downloads but grant allow-popups +
      // allow-popups-to-escape-sandbox. Open an unsandboxed tab synchronously
      // inside this click handler before async yields consume user activation.
      const sandboxed = isDownloadSandboxed();
      if (sandboxed) {
        try {
          popup = window.open('', '_blank');
        } catch {
          popup = null;
        }
        if (popup) {
          try {
            const doc = popup.document;
            doc.title = `Exporting ${filename}…`;
            doc.body.style.cssText =
              `margin:0;min-height:100vh;display:grid;place-items:center;` +
              `background:${theme.bg};color:${theme.fg};font:13px/1.5 ${theme.font};`;
            doc.body.textContent = `Rendering ${filename}…`;
          } catch {
            try { popup.close(); } catch {}
            popup = null;
          }
        }
      }""",
        """      if (popup && !popup.closed && filename !== initialFilename) {
        try {
          popup.document.title = `Exporting ${filename}…`;
          popup.document.body.textContent = `Rendering ${filename}…`;
        } catch {}
      }""",
        "exportGraphGif remove duplicate late window.open",
    )

    text = _replace_exact(
        text,
        """      const totalDurMs = all.length > 1 ? Math.max(0, (msgMs(all[all.length - 1]) || 0) - (msgMs(all[0]) || 0)) : 0;

      const renderDescriptor = (f, g) => {
        drawGraphFrame(ctx, {
          width: logicalW,
          height: logicalH,
          headerH,
          footerH,
          graphOffsetY: headerH + padY + (maxGraphH - g.height) / 2,
          scale,
          theme,
          title,
          g,
          roster,
          expandAll,
          totalPosts: all.length,
          memberCount,
          totalDurMs,
          dotT: f.dotT,
          stepLabel: f.stepLabel,
          isOverview: f.isOverview,
        });
        return ctx.getImageData(0, 0, canvasW, canvasH).data;
      };""",
        """      const totalDurMs = all.length > 1 ? Math.max(0, (msgMs(all[all.length - 1]) || 0) - (msgMs(all[0]) || 0)) : 0;
      const isGemini = Boolean(window.SwarmHive?.isGeminiSkin?.());
      const avatarNodeIds = [
        ...roster.filter((m) => !isRoleWorker(m, roster)).map((m) => m.name),
        ...all.map((m) => m.agent).filter((id) => !isRoleWorker(id, roster)),
      ];
      const avatars = await preloadGraphAvatars(avatarNodeIds);

      const renderDescriptor = (f, g) => {
        drawGraphFrame(ctx, {
          width: logicalW,
          height: logicalH,
          headerH,
          footerH,
          graphOffsetY: headerH + padY + (maxGraphH - g.height) / 2,
          scale,
          theme,
          title,
          g,
          roster,
          expandAll,
          totalPosts: all.length,
          memberCount,
          totalDurMs,
          dotT: f.dotT,
          stepLabel: f.stepLabel,
          isOverview: f.isOverview,
          avatars,
          isGemini,
        });
        return ctx.getImageData(0, 0, canvasW, canvasH).data;
      };""",
        "exportGraphGif preloadGraphAvatars and pass to drawGraphFrame",
    )

    text = _replace_exact(
        text,
        """            deliveredInPopup = true;
            toast(`Exported ${filename} (${metaSummary})`);
          } catch {
            try { popup.close(); } catch {}
          }
        }
        if (!deliveredInPopup) {
          const metaText = `${plural(plan.length, 'frame')} · ${fmtBytes(bytes.length)}`;
          if (showGifModal(blob, filename, title, metaText)) {
            toast(`GIF ready (${metaSummary}) — right-click image to save.`);
          } else {
            toast('Could not download GIF from embedded pane.');
          }
        }
      }
    } catch (e) {
      if (popup && !popup.closed) {
        try { popup.close(); } catch {}
      }
      console.warn('[swarm_board] GIF export failed:', e);
      toast('Could not export GIF.');
    } finally {
      exportingGif = false;
      if (btn) btn.disabled = false;
      if (lbl) lbl.textContent = 'Export GIF';
    }""",
        """            deliveredInPopup = true;
            popupDelivered = true;
            toast(`Exported ${filename} (${metaSummary})`);
          } catch {
            try { popup.close(); } catch {}
          }
        }
        if (!deliveredInPopup) {
          const metaText = `${plural(plan.length, 'frame')} · ${fmtBytes(bytes.length)}`;
          if (showGifModal(blob, filename, title, metaText)) {
            toast(`GIF ready (${metaSummary}) — right-click image to save.`);
          } else {
            toast('Could not download GIF from embedded pane.');
          }
        }
      }
    } catch (e) {
      console.warn('[swarm_board] GIF export failed:', e);
      toast('Could not export GIF.');
    } finally {
      if (popup && !popupDelivered && !popup.closed) {
        try { popup.close(); } catch {}
      }
      exportingGif = false;
      if (btn) btn.disabled = false;
      if (lbl) lbl.textContent = 'Export GIF';
    }""",
        "exportGraphGif finally cleanup for undelivered popup",
    )

    # 13. P1 #2 & P2 #13: Memoize renderOverviewChrome() & renderOverview() text/HTML
    #     writes in JS and guard SwarmHive.update?.() calls.
    text = _replace_exact(
        text,
        """  // The trusted chrome around the view: narrator status, freshness, system
  // items, notices, footer. Cheap; re-run on the ticker for the clocks.
  function renderOverviewChrome() {
    const s = state.snap;
    if (!s || !overviewOn()) return;
    const n = s.narrator;
    const v = ov.model?.view;
    // Status line.
    let status = '';
    if (n) {
      const [label, tip] = s.narratorState === 'paused'
        ? [`paused: ${n.reason === 'quota' ? 'quota' : 'error'}`, `The narrator's last step failed: ${n.detail}`]
        : STATE_BADGE[s.narratorState] || ['', ''];
      const read = Math.max(v?.as_of_seq || 0, n.last_read_seq || 0);
      const lag = Math.max(0, s.head - read);
      const idle = Date.now() - (n.transcriptMtime || 0);
      const stale = !!v && s.narratorState !== 'working' &&
          (lag >= STALE_LAG || (lag > 0 && idle > STALE_IDLE_MS));
      const updated = ago(s.view?.jsonMtime);
      status = `<span class="ov-who" title="${esc(`${n.name} · ${n.conversation_id}`)}">◉ ${esc(n.name)}</span>` +
          (label ? `<span class="badge ${esc(s.narratorState)}" data-testid="swarm-overview-badge" title="${esc(tip)}">${esc(label)}</span>` : '') +
          (stale ? `<span class="badge stale" data-testid="swarm-overview-stale" title="${esc(`${plural(lag, 'post')} since the view was updated`)}">stale</span>` : '') +
          '<span class="spacer"></span>' +
          `<span class="ov-fresh" data-testid="swarm-overview-freshness" title="${esc(`Narrator read up to #${read} of ${s.head}`)}">` +
          `read #${read}${updated ? ` · updated ${esc(updated)}` : ''}</span>`;
    }
    if ($('ov-status').innerHTML !== status) $('ov-status').innerHTML = status;
    $('ov-status').classList.toggle('hidden', !status);

    // System items, from rosters and transcripts (not from the narrator).
    const sys = s.systemAttention || [];
    const canOpen = canOpenConversation();
    const sysHtml = sys.map((it) => {
      const since = it.kind === 'stuck' && it.since ? ` for ${fmtDur(Date.now() - it.since)}` : '';
      return `<div class="ov-sys ${esc(it.kind)}" role="listitem" data-testid="swarm-overview-system-item" title="${esc(it.detail || '')}">` +
          `<span class="ov-sys-icon" aria-hidden="true">⚠</span>` +
          `<span class="ov-sys-text"><b>system:</b> ${esc(it.text)}${esc(since)}</span>` +
          (canOpen && it.conversation_id ? `<button type="button" class="ghost-btn sm" data-open="${esc(it.conversation_id)}">Open</button>` : '') +
          `</div>`;
    }).join('');
    if ($('ov-system').innerHTML !== sysHtml) $('ov-system').innerHTML = sysHtml;
    $('ov-system').classList.toggle('hidden', !sysHtml);

    const notice = noticeHtml();
    const lastGood = ov.model && s.view?.jsonError ?
      'Showing the last good view.json; the current file is ' + (s.view.jsonError === 'too_large' ? 'over 64 KB.' : 'not valid JSON.') : '';
    const noticeText = notice || lastGood;
    if ($('ov-notice').innerHTML !== noticeText) $('ov-notice').innerHTML = noticeText;
    $('ov-notice').classList.toggle('hidden', !noticeText);

    // Footer: how to change the view, and the narrator's last acknowledgement.
    $('ov-footer').classList.toggle('hidden', !n && !ov.model);
    $('ov-open-coord').classList.toggle('hidden', !canOpen || !coordinatorConv());
    const ack = v?.feedback_ack;
    const ackHtml = ack ? `Last change: “${esc(ack.text)}”${ack.through_seq ? ` <button type="button" class="ref" data-ov-seq="${ack.through_seq}">#${ack.through_seq}</button>` : ''}` : '';
    if ($('ov-ack').innerHTML !== ackHtml) $('ov-ack').innerHTML = ackHtml;
    $('ov-ack').classList.toggle('hidden', !ackHtml);

    // Tab badge: only the coordinator stopping for the user needs them: its turn
    // ended on a reply with no worker still at work, or it failed or ran out of
    // quota. Workers' asks go to the coordinator.
    const coord = (s.members || []).find((m) => m.role === 'coordinator' && !m.killed);
    const msgs = s.messages || [];
    const lastMsg = msgs[msgs.length - 1];
    const swarmDone = !!coord && lastMsg?.agent === coord.name && /^\\[done\\]/i.test(String(lastMsg.text || '').trim());
    const coordSys = coord ? sys.filter((it) => it.member === coord.name).length : 0;
    const want = swarmDone ? 0 : coordSys + (coord?.status === 'waiting' && coord.replied && coord.replyAsk ? 1 : 0);
    $('tab-badge-overview').textContent = want ? String(want) : '';
    $('tab-badge-overview').classList.toggle('hidden', !want);
  }""",
        """  const ovChromeMemo = { status: null, sys: null, notice: null, ack: null, badge: null, modeText: null, labelText: null };
  // The trusted chrome around the view: narrator status, freshness, system
  // items, notices, footer. Cheap; re-run on the ticker for the clocks.
  function renderOverviewChrome() {
    const s = state.snap;
    if (!s || !overviewOn()) return;
    const n = s.narrator;
    const v = ov.model?.view;
    // Status line.
    let status = '';
    if (n) {
      const [label, tip] = s.narratorState === 'paused'
        ? [`paused: ${n.reason === 'quota' ? 'quota' : 'error'}`, `The narrator's last step failed: ${n.detail}`]
        : STATE_BADGE[s.narratorState] || ['', ''];
      const read = Math.max(v?.as_of_seq || 0, n.last_read_seq || 0);
      const lag = Math.max(0, s.head - read);
      const idle = Date.now() - (n.transcriptMtime || 0);
      const stale = !!v && s.narratorState !== 'working' &&
          (lag >= STALE_LAG || (lag > 0 && idle > STALE_IDLE_MS));
      const updated = ago(s.view?.jsonMtime);
      status = `<span class="ov-who" title="${esc(`${n.name} · ${n.conversation_id}`)}">◉ ${esc(n.name)}</span>` +
          (label ? `<span class="badge ${esc(s.narratorState)}" data-testid="swarm-overview-badge" title="${esc(tip)}">${esc(label)}</span>` : '') +
          (stale ? `<span class="badge stale" data-testid="swarm-overview-stale" title="${esc(`${plural(lag, 'post')} since the view was updated`)}">stale</span>` : '') +
          '<span class="spacer"></span>' +
          `<span class="ov-fresh" data-testid="swarm-overview-freshness" title="${esc(`Narrator read up to #${read} of ${s.head}`)}">` +
          `read #${read}${updated ? ` · updated ${esc(updated)}` : ''}</span>`;
    }
    if (ovChromeMemo.status !== status) {
      ovChromeMemo.status = status;
      $('ov-status').innerHTML = status;
    }
    $('ov-status').classList.toggle('hidden', !status);

    // System items, from rosters and transcripts (not from the narrator).
    const sys = s.systemAttention || [];
    const canOpen = canOpenConversation();
    const sysHtml = sys.map((it) => {
      const since = it.kind === 'stuck' && it.since ? ` for ${fmtDur(Date.now() - it.since)}` : '';
      return `<div class="ov-sys ${esc(it.kind)}" role="listitem" data-testid="swarm-overview-system-item" title="${esc(it.detail || '')}">` +
          `<span class="ov-sys-icon" aria-hidden="true">⚠</span>` +
          `<span class="ov-sys-text"><b>system:</b> ${esc(it.text)}${esc(since)}</span>` +
          (canOpen && it.conversation_id ? `<button type="button" class="ghost-btn sm" data-open="${esc(it.conversation_id)}">Open</button>` : '') +
          `</div>`;
    }).join('');
    if (ovChromeMemo.sys !== sysHtml) {
      ovChromeMemo.sys = sysHtml;
      $('ov-system').innerHTML = sysHtml;
    }
    $('ov-system').classList.toggle('hidden', !sysHtml);

    const notice = noticeHtml();
    const lastGood = ov.model && s.view?.jsonError ?
      'Showing the last good view.json; the current file is ' + (s.view.jsonError === 'too_large' ? 'over 64 KB.' : 'not valid JSON.') : '';
    const noticeText = notice || lastGood;
    if (ovChromeMemo.notice !== noticeText) {
      ovChromeMemo.notice = noticeText;
      $('ov-notice').innerHTML = noticeText;
    }
    $('ov-notice').classList.toggle('hidden', !noticeText);

    // Footer: how to change the view, and the narrator's last acknowledgement.
    $('ov-footer').classList.toggle('hidden', !n && !ov.model);
    $('ov-open-coord').classList.toggle('hidden', !canOpen || !coordinatorConv());
    const ack = v?.feedback_ack;
    const ackHtml = ack ? `Last change: “${esc(ack.text)}”${ack.through_seq ? ` <button type="button" class="ref" data-ov-seq="${ack.through_seq}">#${ack.through_seq}</button>` : ''}` : '';
    if (ovChromeMemo.ack !== ackHtml) {
      ovChromeMemo.ack = ackHtml;
      $('ov-ack').innerHTML = ackHtml;
    }
    $('ov-ack').classList.toggle('hidden', !ackHtml);

    // Tab badge: only the coordinator stopping for the user needs them: its turn
    // ended on a reply with no worker still at work, or it failed or ran out of
    // quota. Workers' asks go to the coordinator.
    const coord = (s.members || []).find((m) => m.role === 'coordinator' && !m.killed);
    const msgs = s.messages || [];
    const lastMsg = msgs[msgs.length - 1];
    const swarmDone = !!coord && lastMsg?.agent === coord.name && /^\\[done\\]/i.test(String(lastMsg.text || '').trim());
    const coordSys = coord ? sys.filter((it) => it.member === coord.name).length : 0;
    const want = swarmDone ? 0 : coordSys + (coord?.status === 'waiting' && coord.replied && coord.replyAsk ? 1 : 0);
    const badgeText = want ? String(want) : '';
    if (ovChromeMemo.badge !== badgeText) {
      ovChromeMemo.badge = badgeText;
      $('tab-badge-overview').textContent = badgeText;
    }
    $('tab-badge-overview').classList.toggle('hidden', !want);
  }""",
        "renderOverviewChrome JS memo",
    )

    text = _replace_exact(
        text,
        """      $('ov-plain').classList.remove('hidden');
      $('tab-overview').classList.add('clean');
      window.SwarmHive.update(s, $('ov-plain'), { view: 'overview' });
      return;
    }
    const reason = plainReason();
    const plain = prefs.plain || !!reason;
    label.classList.remove('hidden');
    const mode = $('ov-mode');
    // The toggle offers the frame back unless it can't be shown at all.
    const canFrame = !!s.view?.html;
    mode.textContent = plain ? (frame.failed && canFrame ? 'Retry narrator\\'s page' : 'Narrator\\'s page') : 'Overview';
    mode.setAttribute('aria-pressed', String(plain));
    // With the built-in Overview it is the only one offered; the toggle shows
    // only to get back from the narrator's page (?narrator=frame or an earlier
    // choice). Otherwise it offers the narrator's page whenever there is one.
    mode.classList.toggle('hidden', s.builtinOverview ? plain : plain && !canFrame);
    label.querySelector('.ov-label-text').textContent = plain ?
      `overview · from the narrator's notes${reason && !prefs.plain ? ` · ${reason}` : ''}` : 'narrator\\'s page · AI-generated';
    $('ov-frame').classList.toggle('hidden', plain);
    $('ov-plain').classList.toggle('hidden', !plain);
    $('tab-overview').classList.toggle('clean', plain);
    if (plain) {
      frameTeardown();
      window.SwarmHive.update(s, $('ov-plain'), { view: 'overview' });
    } else {""",
        """      $('ov-plain').classList.remove('hidden');
      $('tab-overview').classList.add('clean');
      window.SwarmHive?.update?.(s, $('ov-plain'), { view: 'overview' });
      return;
    }
    const reason = plainReason();
    const plain = prefs.plain || !!reason;
    label.classList.remove('hidden');
    const mode = $('ov-mode');
    // The toggle offers the frame back unless it can't be shown at all.
    const canFrame = !!s.view?.html;
    const modeText = plain ? (frame.failed && canFrame ? 'Retry narrator\\'s page' : 'Narrator\\'s page') : 'Overview';
    if (ovChromeMemo.modeText !== modeText) {
      ovChromeMemo.modeText = modeText;
      mode.textContent = modeText;
    }
    mode.setAttribute('aria-pressed', String(plain));
    // With the built-in Overview it is the only one offered; the toggle shows
    // only to get back from the narrator's page (?narrator=frame or an earlier
    // choice). Otherwise it offers the narrator's page whenever there is one.
    mode.classList.toggle('hidden', s.builtinOverview ? plain : plain && !canFrame);
    const labelText = plain ?
      `overview · from the narrator's notes${reason && !prefs.plain ? ` · ${reason}` : ''}` : 'narrator\\'s page · AI-generated';
    if (ovChromeMemo.labelText !== labelText) {
      ovChromeMemo.labelText = labelText;
      label.querySelector('.ov-label-text').textContent = labelText;
    }
    $('ov-frame').classList.toggle('hidden', plain);
    $('ov-plain').classList.toggle('hidden', !plain);
    $('tab-overview').classList.toggle('clean', plain);
    if (plain) {
      frameTeardown();
      window.SwarmHive?.update?.(s, $('ov-plain'), { view: 'overview' });
    } else {""",
        "renderOverview memoized mode/label text and SwarmHive.update guard",
    )

    # 13b. Phase 3 hygiene: deduplicate sanitizeView() between ingest() and renderOverview()
    text = _replace_exact(
        text,
        """    ov.model = overviewOn() && snap.view?.json ? sanitizeView(snap.view.json, snap) : null;
    renderMeta();""",
        """    ov.model = overviewOn() && snap.view?.json ? sanitizeView(snap.view.json, snap) : null;
    ov.modelSnap = snap;
    renderMeta();""",
        "ingest record ov.modelSnap",
    )

    text = _replace_exact(
        text,
        """  const ov = {
    model: null,       // sanitizeView() of the current view.json
    bootstrap: null,   // narrator_bootstrap.js source, once fetched
  };""",
        """  const ov = {
    model: null,       // sanitizeView() of the current view.json
    modelSnap: null,   // snapshot reference ov.model was sanitized against
    bootstrap: null,   // narrator_bootstrap.js source, once fetched
  };""",
        "ov state modelSnap field",
    )

    text = _replace_exact(
        text,
        """  function renderOverview() {
    const s = state.snap;
    if (!s) return;
    ov.model = overviewOn() && s.view?.json ? sanitizeView(s.view.json, s) : null;
    renderOverviewChrome();""",
        """  function renderOverview() {
    const s = state.snap;
    if (!s) return;
    if (ov.modelSnap !== s) {
      ov.model = overviewOn() && s.view?.json ? sanitizeView(s.view.json, s) : null;
      ov.modelSnap = s;
    }
    renderOverviewChrome();""",
        "renderOverview skip duplicate sanitizeView",
    )

    # 14. P2 #11 & Phase 3 Medium: Stop replay when leaving Graph tab + per-tab scroll memory
    text = _replace_exact(
        text,
        """  function selectTab(tab, focus = false, byUser = false) {
    if (byUser) state.tabChosen = true;
    document.querySelectorAll('.tab').forEach((x) => {
      const on = x.dataset.tab === tab;
      x.classList.toggle('active', on);
      x.setAttribute('aria-selected', String(on));
      x.tabIndex = on ? 0 : -1;
      if (on && focus) x.focus();
    });
    document.querySelectorAll('.tab-body').forEach((x) => x.classList.toggle('active', x.id === `tab-${tab}`));
    state.tab = tab;
    if (state.snap && tab === 'graph') renderGraph();
    if (state.snap && tab === 'overview') renderOverview();
    if (state.snap && tab === 'members') renderMembers();
    if (state.snap && tab === 'raw') renderRaw();
    if (state.snap && tab === 'feed') flushFeedLayout();
    syncWatchdog();
    updateJump();
  }""",
        """  function selectTab(tab, focus = false, byUser = false) {
    const prevTab = state.tab;
    if (prevTab && prevTab !== tab && state.view === 'board') {
      tabScrollY[prevTab] = window.scrollY;
    }
    if (prevTab === 'graph' && tab !== 'graph' && replay.playing) replayStop();
    if (byUser) state.tabChosen = true;
    document.querySelectorAll('.tab').forEach((x) => {
      const on = x.dataset.tab === tab;
      x.classList.toggle('active', on);
      x.setAttribute('aria-selected', String(on));
      x.tabIndex = on ? 0 : -1;
      if (on && focus) x.focus();
    });
    document.querySelectorAll('.tab-body').forEach((x) => x.classList.toggle('active', x.id === `tab-${tab}`));
    state.tab = tab;
    if (state.snap && tab === 'graph') renderGraph();
    if (state.snap && tab === 'overview') renderOverview();
    if (state.snap && tab === 'members') renderMembers();
    if (state.snap && tab === 'raw') renderRaw();
    if (state.snap && tab === 'feed') flushFeedLayout();
    if (prevTab && prevTab !== tab && state.view === 'board') {
      const pinnedFeed = tab === 'feed' && state.stick && $('f-autoscroll')?.checked;
      if (!pinnedFeed) {
        window.scrollTo({ top: tabScrollY[tab] || 0, behavior: 'auto' });
      }
      $('tab-feed')?.querySelector('.toolbar')?.classList.toggle('stuck', window.scrollY > 0);
    }
    syncWatchdog();
    updateJump();
  }""",
        "selectTab stop replay and per-tab scroll memory",
    )

    # 15. P2 #12: Guard channel-tabs keydown against empty tabs and i === -1
    text = _replace_exact(
        text,
        """  $('channel-tabs').addEventListener('keydown', (e) => {
    if (!state.snap || !['ArrowRight', 'ArrowLeft'].includes(e.key)) return;
    const tabs = [...$('channel-tabs').querySelectorAll('[data-channel]')];
    const i = tabs.findIndex((t) => t.dataset.channel === state.channel);
    const next = tabs[(i + (e.key === 'ArrowRight' ? 1 : tabs.length - 1)) % tabs.length];
    e.preventDefault();
    setChannel(next.dataset.channel);
    $('channel-tabs').querySelector(`[data-channel="${CSS.escape(next.dataset.channel)}"]`)?.focus();
  });""",
        """  $('channel-tabs').addEventListener('keydown', (e) => {
    if (!state.snap || !['ArrowRight', 'ArrowLeft'].includes(e.key)) return;
    const tabs = [...$('channel-tabs').querySelectorAll('[data-channel]')];
    if (!tabs.length) return;
    const rawIdx = tabs.findIndex((t) => t.dataset.channel === state.channel);
    const i = rawIdx < 0 ? 0 : rawIdx;
    const next = tabs[(i + (e.key === 'ArrowRight' ? 1 : tabs.length - 1)) % tabs.length];
    if (!next) return;
    e.preventDefault();
    setChannel(next.dataset.channel);
    $('channel-tabs').querySelector(`[data-channel="${CSS.escape(next.dataset.channel)}"]`)?.focus();
  });""",
        "channel-tabs keydown guard",
    )

    # 16. P2 #12: Smooth-scroll stick preservation on window scroll
    text = _replace_exact(
        text,
        """  window.addEventListener('scroll', () => {
    // Other tabs share the window's scroll position; only the feed's scrolling
    // says whether the user is following the newest post.
    if (feedShown()) state.stick = nearBottom();
    $('tab-feed').querySelector('.toolbar').classList.toggle('stuck', window.scrollY > 0);
    updateJump();
  }, { passive: true });""",
        """  window.addEventListener('scroll', () => {
    // Other tabs share the window's scroll position; only the feed's scrolling
    // says whether the user is following the newest post.
    if (feedShown()) {
      if (nearBottom()) {
        endSmoothStick();
        state.stick = true;
      } else if (!smoothStickTimer) {
        state.stick = false;
      }
    }
    $('tab-feed').querySelector('.toolbar').classList.toggle('stuck', window.scrollY > 0);
    updateJump();
  }, { passive: true });
  window.addEventListener('scrollend', () => {
    if (smoothStickTimer) {
      endSmoothStick();
      if (feedShown()) state.stick = nearBottom();
    }
  }, { passive: true });
  for (const ev of ['wheel', 'touchstart']) {
    window.addEventListener(ev, endSmoothStick, { passive: true });
  }""",
        "window scroll smooth-stick guard",
    )

    # 17. P1 #3: $('raw-copy') reuse copyText() + clearTimeout(rawCopyTimer)
    text = _replace_exact(
        text,
        """  $('raw-copy').addEventListener('click', async () => {
    const label = $('raw-copy-label');
    try {
      await navigator.clipboard.writeText($('raw').textContent);
      label.textContent = 'Copied';
    } catch {
      label.textContent = 'Copy failed';
    }
    setTimeout(() => { label.textContent = 'Copy'; }, 1200);
  });""",
        """  let rawCopyTimer = 0;
  $('raw-copy').addEventListener('click', async () => {
    const label = $('raw-copy-label');
    const ok = await copyText($('raw').textContent);
    label.textContent = ok ? 'Copied' : 'Copy failed';
    clearTimeout(rawCopyTimer);
    rawCopyTimer = setTimeout(() => { label.textContent = 'Copy'; }, 1200);
  });""",
        "raw-copy copyText fallback and timer cleanup",
    )

    # 18. P2 #12, P2 #11 & Phase 3 modal focus trap: Global keydown hardening + stop replay when hidden
    wake_remote = (
        "      if (isRemoteHost()) {\n"
        "        clearTimeout(pollTimer); pollTimer = 0;\n"
        "        clearTimeout(bootstrapTimer); bootstrapTimer = 0;\n"
        "      }\n"
        if is_238_remote
        else ""
    )
    text = _replace_exact(
        text,
        """  document.addEventListener('keydown', (e) => {
    if (e.key === 'Escape' && $('gif-modal') && !$('gif-modal').classList.contains('hidden')) {
      e.preventDefault();
      closeGifModal();
      return;
    }
    if (state.tab !== 'graph' || !state.snap || e.target.matches('input, select, textarea, button, [role="tab"]')) return;
    if (e.key === ' ') { e.preventDefault(); replayToggle(); }
    else if (e.key === 'ArrowLeft') replaySeek((replay.idx ?? totalGraphCount()) - 1);
    else if (e.key === 'ArrowRight') replaySeek((replay.idx ?? totalGraphCount()) + 1);
  });
  const wakeIfVisible = () => {
    if (isHidden()) {
      wasHidden = true;
""" + wake_remote + """      return false;
    }""",
        """  document.addEventListener('keydown', (e) => {
    const modal = $('gif-modal');
    const modalOpen = Boolean(modal && !modal.classList.contains('hidden'));
    if (modalOpen) {
      if (e.key === 'Escape') {
        e.preventDefault();
        closeGifModal();
        return;
      }
      if (e.key === 'Tab') {
        const focusables = [...modal.querySelectorAll('button:not([disabled]), a[href], [tabindex]:not([tabindex="-1"])')]
          .filter((el) => !el.classList?.contains('hidden'));
        if (focusables.length) {
          const first = focusables[0];
          const last = focusables[focusables.length - 1];
          const cur = document.activeElement;
          const inside = typeof modal.contains === 'function' ? modal.contains(cur) : focusables.includes(cur);
          if (e.shiftKey) {
            if (cur === first || !inside) {
              e.preventDefault();
              last.focus();
            }
          } else if (cur === last || !inside) {
            e.preventDefault();
            first.focus();
          }
        } else {
          e.preventDefault();
        }
        return;
      }
      return;
    }
    if (e.ctrlKey || e.metaKey || e.altKey) return;
    if (state.tab !== 'graph' || !state.snap) return;
    if (e.target instanceof Element && e.target.matches('input, select, textarea, button, [role="tab"]')) return;
    if (e.key === ' ') { e.preventDefault(); replayToggle(); }
    else if (e.key === 'ArrowLeft') { e.preventDefault(); replaySeek((replay.idx ?? totalGraphCount()) - 1); }
    else if (e.key === 'ArrowRight') { e.preventDefault(); replaySeek((replay.idx ?? totalGraphCount()) + 1); }
  });
  const wakeIfVisible = () => {
    if (isHidden()) {
      wasHidden = true;
      if (replay.playing) replayStop();
""" + wake_remote + """      return false;
    }""",
        "global keydown hardening, modal focus trap, and wakeIfVisible replayStop",
    )

    # 19. P1 #1: Anchor window.__geminiSkinRefresh unambiguously inside the main IIFE
    #     right before poll() / final setInterval (NOT blind rfind("})();")).
    text = _replace_exact(
        text,
        """  $('replay-play').innerHTML = ICON.play;
  $('replay-play').dataset.icon = 'play';
  poll();
  // Member state and the date shown on clock times change with the clock, so
  // refresh them on a ticker.
  setInterval(() => {
    if (isHidden() || !state.snap || state.view !== 'board') return;
    renderMeta();
    if (state.tab === 'members') renderMembers();
    if (state.tab === 'overview') renderOverviewChrome();
  }, 5000);""",
        """  // GEMINI_SWARM_SKIN_V1: re-render Board/Graph/Members/Overview safely on skin toggle
  window.__geminiSkinRefresh = () => {
    try {
      postTheme();
      if (!state.snap) return;
      renderFeed(new Set(), { forceFull: true, keepLimit: true });
      if (state.tab === 'members' && !$('members')?.firstElementChild) renderMembers();
      if (graphOn() && state.tab === 'graph' &&
          (state.graphView === 'mentions' || !window.SwarmHive?.map || !$('hive')?.firstElementChild)) {
        renderGraph();
      }
      if (state.tab === 'overview' && !frame.el && !$('ov-plain')?.firstElementChild) {
        renderOverview();
      }
    } catch (e) { console.warn('[GeminiSwarmSkin] refresh error', e); }
  };

  $('replay-play').innerHTML = ICON.play;
  $('replay-play').dataset.icon = 'play';
  poll();
  // Member state and the date shown on clock times change with the clock, so
  // refresh them on a ticker.
  setInterval(() => {
    if (isHidden() || !state.snap || state.view !== 'board') return;
    renderMeta();
    if (state.tab === 'members') renderMembers();
    if (state.tab === 'overview') renderOverviewChrome();
  }, 5000);""",
        "window.__geminiSkinRefresh unambiguous IIFE anchor",
    )

    return text


def patch_index_html(src_text: str) -> str:
    """Patch official `sidecars/swarm_board/index.html` with strict outer CSP, no inline onload, and noreferrer."""
    text = src_text.replace("\r\n", "\n").replace("\r", "\n")

    if HTML_FIX_MARKER in text:
        return text

    # 1. Tighten outer CSP while preserving `frame-src 'none'; child-src 'none'`
    #    (narrator srcdoc iframe load is exempt from frame-src 'none' per CSP3, while
    #    blocking the narrator iframe from navigating itself to any URL including 'self'/data:/blob:).
    text = _replace_exact(
        text,
        """  <!-- No frame may navigate anywhere: blocks the narrator frame from
       navigating itself (its srcdoc load is exempt). See app.js. -->
  <meta http-equiv="Content-Security-Policy" content="frame-src 'none'; child-src 'none'">""",
        """  <!-- GEMINI_SWARM_SKIN_V1 / GEMINI_SWARM_SKIN_HTML_V1:
       Tightened outer CSP (script-src 'self', object-src 'none', base-uri 'none').
       frame-src 'none'; child-src 'none' keeps blocking the narrator frame from
       navigating itself (its srcdoc load is exempt per CSP3). See app.js. -->
  <meta http-equiv="Content-Security-Policy" content="default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline' https://fonts.googleapis.com; font-src 'self' https://fonts.gstatic.com data:; img-src 'self' data: blob:; connect-src 'self'; frame-src 'none'; child-src 'none'; object-src 'none'; base-uri 'none'">""",
        "outer Content-Security-Policy meta tag",
        target="index.html",
    )

    # 2. Remove inline onload="this.media='all'" so script-src 'self' has zero inline handlers;
    #    app.js activates link[data-async-stylesheet="1"] cleanly on sheet/load.
    text = _replace_exact(
        text,
        """  <link rel="stylesheet" media="print" onload="this.media='all'" href="https://fonts.googleapis.com/css2?family=Google+Sans+Flex:ROND,opsz,slnt,wdth,wght@0..100,6..144,-10..0,92..100,100..1000&family=Google+Sans+Code:ital,wght@0,300..800;1,300..800&display=swap">""",
        """  <link id="swarm-fonts-css" rel="stylesheet" media="print" data-async-stylesheet="1" href="https://fonts.googleapis.com/css2?family=Google+Sans+Flex:ROND,opsz,slnt,wdth,wght@0..100,6..144,-10..0,92..100,100..1000&family=Google+Sans+Code:ital,wght@0,300..800;1,300..800&display=swap">""",
        "async Google Fonts stylesheet without inline onload",
        target="index.html",
    )

    # 3. Add noreferrer alongside noopener on GIF modal external tab link.
    text = _replace_exact(
        text,
        """        <a id="gif-modal-open" class="ghost-btn sm" target="_blank" rel="noopener" data-testid="swarm-gif-modal-open">Open in new tab</a>""",
        """        <a id="gif-modal-open" class="ghost-btn sm" target="_blank" rel="noopener noreferrer" data-testid="swarm-gif-modal-open">Open in new tab</a>""",
        "gif-modal-open rel noopener noreferrer",
        target="index.html",
    )

    return text


__all__ = [
    "GEMINI_MARKER",
    "FRONTEND_FIX_MARKER",
    "FRONTEND_P3_MARKER",
    "HTML_FIX_MARKER",
    "patch_app_js",
    "patch_index_html",
]
