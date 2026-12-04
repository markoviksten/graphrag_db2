/* Graafitutkija – Graph Explorer SPA (suomi). Kaikki palvelimelta tuleva teksti sijoitetaan textContent-kautta. */
(() => {
  "use strict";
  const BASE = location.pathname.replace(/\/explorer(\/index\.html|\/)?$/, "");
  const API = BASE + "/explorer-api";
  const $ = (id) => document.getElementById(id);
  const state = { cfg: null, cy: null, hidden: new Set(), findings: [], question: "", node: null, docs: [], map: null, focus: null };

  /** Create an element with text content and optional class / attributes. */
  function el(tag, text, cls, attrs) {
    const e = document.createElement(tag);
    if (text != null) e.textContent = text;
    if (cls) e.className = cls;
    if (attrs) for (const k in attrs) e.setAttribute(k, attrs[k]);
    return e;
  }
  /** Replace the children of a node. */
  function fill(node, ...kids) { node.replaceChildren(...kids.filter(Boolean)); return node; }
  /** JSON fetch helper with Finnish error messages. */
  async function api(path, opts) {
    const r = await fetch(API + path, opts);
    if (!r.ok) {
      let msg = "Pyyntö epäonnistui (" + r.status + ")";
      try { const j = await r.json(); if (j.detail && typeof j.detail === "string") msg = j.detail; } catch (_) {}
      throw new Error(msg);
    }
    return r.json();
  }
  const post = (path, body) => api(path, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
  const colorOf = (t) => (state.cfg.theme.type_colors[t] || "#64748b");
  const labelOf = (t) => (state.cfg.theme.type_labels[t] || t);

  /** Line icons (24x24 viewBox, drawn white) per entity type; unknown types fall back to "other". */
  const ICON_PATHS = {
    person: '<circle cx="12" cy="8" r="4"/><path d="M4 21c0-4.4 3.6-8 8-8s8 3.6 8 8"/>',
    organization: '<path d="M5 21V4h9v17M14 9h5v12M3 21h18M8 8h2M8 12h2M8 16h2"/>',
    event: '<rect x="3" y="5" width="18" height="16" rx="2"/><path d="M3 10h18M8 3v4M16 3v4"/>',
    location: '<path d="M12 21s-7-6.2-7-11a7 7 0 0114 0c0 4.8-7 11-7 11z"/><circle cx="12" cy="10" r="2.5"/>',
    artifact: '<path d="M12 3l8 4.5v9L12 21l-8-4.5v-9L12 3zM4 7.5l8 4.5 8-4.5M12 12v9"/>',
    data: '<ellipse cx="12" cy="6" rx="7" ry="3"/><path d="M5 6v12c0 1.7 3.1 3 7 3s7-1.3 7-3V6M5 12c0 1.7 3.1 3 7 3s7-1.3 7-3"/>',
    concept: '<path d="M9 18h6M10 21h4M12 3a6 6 0 00-3.5 10.9c.9.7 1.5 1.6 1.5 2.6h4c0-1 .6-1.9 1.5-2.6A6 6 0 0012 3z"/>',
    content: '<path d="M6 3h8l5 5v13H6zM14 3v5h5M9 13h7M9 17h7"/>',
    vehicle: '<path d="M3 16h18v-4l-2-5H7l-2 5v4zM7 16v3M17 16v3M6 12h12"/>',
    method: '<circle cx="12" cy="12" r="3.5"/><path d="M12 2v3M12 19v3M2 12h3M19 12h3M5 5l2 2M17 17l2 2M19 5l-2 2M7 17l-2 2"/>',
    creature: '<circle cx="12" cy="12" r="9"/><path d="M9.5 9.5a2.5 2.5 0 115 0c0 1.7-2.5 2-2.5 3.5M12 17h.01"/>',
    other: '<path d="M5 12h.01M12 12h.01M19 12h.01" stroke-width="3.5"/>',
  };
  const iconCache = {};
  /** Data-URI SVG for the entity type (white strokes, for use on a coloured circle). */
  function iconOf(t) {
    const k = ICON_PATHS[t] ? t : "other";
    if (!iconCache[k]) {
      const svg = '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="#fff" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">' + ICON_PATHS[k] + "</svg>";
      iconCache[k] = "data:image/svg+xml;utf8," + encodeURIComponent(svg);
    }
    return iconCache[k];
  }
  /** Small round badge: type colour with the type icon. */
  function typeBadge(t) {
    const b = el("i", null, "ti"); b.style.backgroundColor = colorOf(t); b.style.backgroundImage = 'url("' + iconOf(t) + '")'; return b;
  }

  /* ---------------------------------------------------------- init */
  async function init() {
    try {
      state.cfg = await api("/config");
    } catch (e) {
      fill($("panel"), el("div", "Aineiston lataus epäonnistui: " + e.message, "empty")); openPanel();
      return;
    }
    const th = state.cfg.theme, st = state.cfg.stats;
    document.title = th.title;
    $("brand-name").textContent = "Graafitutkija";
    $("title").textContent = th.title;
    $("subtitle").textContent = th.subtitle;
    $("ask-input").placeholder = th.placeholder;
    renderDataset();
    fill($("examples"), ...th.examples.map((q) => {
      const b = el("button", q, null, { type: "button" });
      b.onclick = () => { $("ask-input").value = q; ask(q); };
      return b;
    }));
    // Single type list: legend with counts; click a row to hide / show that type, "vain" shows only that type, "Kaikki" resets.
    const types = Object.entries(st.types).sort((a, b) => b[1] - a[1]);
    const rows = [];
    /** Sync the legend row styles and the graph with state.hidden. */
    const sync = () => { rows.forEach(([t, d]) => d.classList.toggle("off", state.hidden.has(t))); applyTypeFilter(); };
    const all = el("div", "Näytä kaikki", "lg all", { title: "Näytä kaikki tyypit" });
    all.onclick = () => { state.hidden.clear(); sync(); };
    fill($("legend"), all, ...types.map(([t, n]) => {
      const d = el("div", null, "lg", { title: "Näytä / piilota: " + labelOf(t) });
      const only = el("button", "vain", "only", { type: "button", title: "Näytä vain tämä tyyppi" });
      only.onclick = (ev) => { ev.stopPropagation(); state.hidden = new Set(types.map(([k]) => k).filter((k) => k !== t)); sync(); };
      d.append(typeBadge(t), document.createTextNode(labelOf(t) + " "), el("span", String(n), "muted"), only);
      d.onclick = () => { state.hidden.has(t) ? state.hidden.delete(t) : state.hidden.add(t); sync(); };
      rows.push([t, d]);
      return d;
    }));

    await loadGraph(null);
    renderBottom();
  }

  function renderDataset() {
    const st = state.cfg.stats;
    const rows = [["Dokumentteja", st.documents], ["Entiteettejä", st.entities], ["Suhteita", st.relations], ["Tapahtumia", state.cfg.events], ["Paikkoja", state.cfg.places]];
    fill($("dataset"), el("div", "Aineisto", "muted small"), ...rows.map(([k, v]) => {
      const r = el("div", null, "row"); r.append(el("span", k), el("b", String(v))); return r;
    }));
  }

  /* ---------------------------------------------------------- graph */
  async function loadGraph(label) {
    state.focus = label;
    const cap = state.cfg.theme.max_nodes || 120;
    const q = (label ? "?label=" + encodeURIComponent(label) + "&depth=2&" : "?") + "max_nodes=" + cap;
    const g = await api("/graph" + q);
    const big = g.nodes.length > 150;
    state.huge = g.nodes.length > 400;
    state.big = big;
    const maxDeg = Math.max(1, ...g.nodes.map((n) => n.degree));
    const kwOf = (e) => (e.keywords || "").split(/[,;]/).map((s) => s.trim()).filter(Boolean).slice(0, 3).join(", ");
    const els = [
      ...g.nodes.map((n) => ({ data: { id: n.id, type: n.type, deg: n.degree, icon: iconOf(n.type), size: (big ? 16 : 22) + (big ? 36 : 42) * Math.sqrt(n.degree / maxDeg), color: colorOf(n.type), ec: colorOf(n.type) } })),
      ...g.edges.map((e) => ({ data: { id: e.id, source: e.source, target: e.target, w: e.weight, lbl: kwOf(e), kw: e.keywords || "", desc: e.description || "", docs: e.docs || [] } })),
    ];
    const list = $("entity-list");
    fill(list, ...g.nodes.map((n) => el("option", null, null, { value: n.id })));
    if (state.cy) state.cy.destroy();
    state.cy = cytoscape({
      container: $("cy"), elements: els, wheelSensitivity: 0.25, minZoom: 0.1, maxZoom: 4,
      style: graphStyle(),
    });
    runLayout("cose", big);
    colorize();
    state.cy.on("tap", "node", (ev) => showEntity(ev.target.id()));
    state.cy.on("tap", "edge", (ev) => showRelation(ev.target));
    state.cy.on("dbltap", "node", (ev) => loadGraph(ev.target.id()));
    state.cy.on("tap", (ev) => { if (ev.target === state.cy) { state.node = null; clearHighlight(); closePanel(); } });
    state.cy.on("mouseover", "node", (ev) => { if (ev.target.degree() <= 30) ev.target.connectedEdges().addClass("lbl"); $("cy").style.cursor = "pointer"; });
    state.cy.on("mouseout", "node", () => { state.cy.edges().removeClass("lbl"); markSelectedEdges(); $("cy").style.cursor = ""; });
    state.cy.on("mouseover", "edge", (ev) => showTip(ev));
    state.cy.on("mouseout", "edge", () => $("tip").classList.add("hidden"));
    state.cy.on("pan zoom", () => $("tip").classList.add("hidden"));
    const note = $("graph-note");
    if (label) { note.textContent = "Näkymä: " + label + " ja sen lähiympäristö (kaksoisklikkaa solmua keskittääksesi)"; note.classList.remove("hidden"); }
    else if (g.truncated) { note.textContent = "Näytetään " + g.nodes.length + "/" + state.cfg.stats.entities + " entiteettiä (eniten suhteita). Lähennä nähdäksesi nimet; hae loput hakukentällä."; note.classList.remove("hidden"); }
    else note.classList.add("hidden");
    applyTypeFilter();
  }
  /* ---------------------------------------------------------- theme */
  /** Read a CSS custom property from the root element. */
  function cssv(name) { return getComputedStyle(document.documentElement).getPropertyValue(name).trim(); }
  function isLight() { return document.documentElement.dataset.theme === "light"; }
  /** Apply "light" or "dark", persist the choice and restyle graph and map. */
  function setTheme(t) {
    document.documentElement.dataset.theme = t;
    try { localStorage.setItem("explorer-theme", t); } catch (_) { /* ignore */ }
    const b = $("theme-btn"); if (b) b.textContent = t === "light" ? "☾ Tumma" : "☀ Vaalea";
    if (state.cy) state.cy.style(graphStyle());
  }
  (function initTheme() {
    let t = "dark";
    try { t = localStorage.getItem("explorer-theme") || (window.matchMedia && matchMedia("(prefers-color-scheme: light)").matches ? "light" : "dark"); } catch (_) { /* ignore */ }
    const q = new URLSearchParams(location.search).get("theme");
    if (q === "light" || q === "dark") t = q;
    document.documentElement.dataset.theme = t;
  })();

  /* ---------------------------------------------------------- graph look & controls */
  const PALETTE = ["#3b82f6", "#f59e0b", "#22c55e", "#ef4444", "#a855f7", "#14b8a6", "#ec4899", "#eab308", "#06b6d4", "#f97316", "#84cc16"];
  state.ui = { elabel: false, arrows: true, color: "type" };

  /** Build the Cytoscape stylesheet from the current UI state. */
  function graphStyle() {
    const big = !!state.big, ui = state.ui;
    return [
      { selector: "node", style: {
        "background-color": "data(color)", width: "data(size)", height: "data(size)", label: "data(id)",
        "background-image": "data(icon)", "background-fit": "none", "background-width": "62%", "background-height": "62%",
        "background-position-x": "50%", "background-position-y": "50%", "background-image-containment": "inside",
        color: cssv("--text"), "font-size": "mapData(size, 8, 60, 9, 16)", "min-zoomed-font-size": big ? 9 : 0,
        "text-valign": "bottom", "text-margin-y": 3, "text-wrap": "ellipsis", "text-max-width": 120,
        "text-outline-color": cssv("--canvas2"), "text-outline-width": 2.5, "border-width": 1.5, "border-color": isLight() ? "#334155" : "#ffffff", "border-opacity": 0.55,
      } },
      { selector: "edge", style: {
        width: "mapData(w, 0, 10, 1, 4.5)", "line-color": "data(ec)", opacity: big ? 0.4 : 0.55,
        "curve-style": state.huge ? "straight" : "bezier", "control-point-step-size": 36,
        "target-arrow-shape": ui.arrows && !state.huge ? "triangle" : "none", "target-arrow-color": "data(ec)", "arrow-scale": 0.8,
        label: ui.elabel ? "data(lbl)" : "", "font-size": 9, color: cssv("--text"), "min-zoomed-font-size": 7,
        "text-rotation": "autorotate", "text-background-color": cssv("--canvas2"), "text-background-opacity": 0.8, "text-background-padding": 2, "text-background-shape": "roundrectangle",
      } },
      { selector: "edge.lbl", style: { label: "data(lbl)", opacity: 0.95, "z-index": 9, "min-zoomed-font-size": 0 } },
      { selector: ".dim", style: { opacity: 0.1, "text-opacity": 0.2 } },
      { selector: "node.hl", style: { "border-width": 3, "border-color": "#f59e0b", "border-opacity": 1, "underlay-color": "#f59e0b", "underlay-opacity": 0.3, "underlay-padding": 7 } },
      { selector: "edge.hl", style: { "line-color": "#f59e0b", "target-arrow-color": "#f59e0b", width: 3.5, opacity: 1, label: "data(lbl)", "min-zoomed-font-size": 0, "z-index": 10 } },
      { selector: "node:selected", style: { "border-width": 3, "border-color": "#fff", "border-opacity": 1 } },
    ];
  }

  /**
   * Pack disconnected components (incl. isolated nodes) into a compact shelf grid
   * so they don't stretch the viewport into one long row beside the main cluster.
   */
  function packComponents(cy) {
    const bbOf = (c) => c.boundingBox({ includeLabels: false, includeOverlays: false });
    const comps = cy.elements().components().map((c) => ({ c, bb: bbOf(c) }));
    if (comps.length < 2) return;
    comps.sort((a, b) => b.c.length - a.c.length);
    const main = comps[0], rest = comps.slice(1), gap = 18, pad = 40;
    const box = $("cy"), panel = (box.clientWidth || 1000) / (box.clientHeight || 600);
    const area = rest.reduce((s, o) => s + (o.bb.w + gap) * (o.bb.h + gap), 0) * 1.2;
    const maxW = Math.max(...rest.map((o) => o.bb.w));
    // Wide panel: square-ish block to the right of the main cluster; otherwise a block below it.
    const right = panel >= main.bb.w / Math.max(1, main.bb.h);
    const rowW = Math.max(maxW, Math.sqrt(area));
    const ox = right ? main.bb.x2 + pad : main.bb.x1, oy = right ? main.bb.y1 : main.bb.y2 + pad;
    let x = 0, y = 0, rowH = 0;
    cy.batch(() => rest.forEach((o) => {
      if (x > 0 && x + o.bb.w > rowW) { x = 0; y += rowH + gap; rowH = 0; }
      const dx = ox + x - o.bb.x1, dy = oy + y - o.bb.y1;
      o.c.nodes().positions((n) => ({ x: n.position("x") + dx, y: n.position("y") + dy }));
      x += o.bb.w + gap; rowH = Math.max(rowH, o.bb.h);
    }));
  }

  /** Run the named layout; for force-directed layout also compact the components and refit. */
  function runLayout(name, big) {
    const cy = state.cy;
    if (!cy) return;
    const lay = cy.layout(layoutOpts(name, big));
    if (name === "cose" || !["concentric", "circle", "breadthfirst"].includes(name)) {
      lay.on("layoutstop", () => { packComponents(cy); cy.fit(undefined, 30); });
    }
    lay.run();
  }

  /** Layout options for the named Cytoscape layout. */
  function layoutOpts(name, big) {
    const base = { fit: true, padding: 30, animate: false };
    if (name === "concentric") return { ...base, name, concentric: (n) => n.data("deg"), levelWidth: () => 2, minNodeSpacing: big ? 8 : 24, animate: !big, animationDuration: 500 };
    if (name === "circle") return { ...base, name, animate: !big, animationDuration: 500 };
    if (name === "breadthfirst") return { ...base, name, directed: false, spacingFactor: big ? 0.7 : 1.1, animate: !big, animationDuration: 500 };
    return { ...base, name: "cose", nodeRepulsion: big ? 12000 : 14000, idealEdgeLength: big ? 55 : 110, gravity: big ? 2.2 : 1.8, componentSpacing: big ? 10 : 40, numIter: big ? 1000 : 1800, randomize: true, padding: 24 };
  }

  /** Light-weight label propagation; returns Map(nodeId -> community index, 0 = largest). */
  function communities(cy) {
    const label = new Map(), ids = cy.nodes().map((n) => n.id());
    ids.forEach((id) => label.set(id, id));
    for (let it = 0; it < 12; it++) {
      let changed = false;
      for (const id of ids.slice().sort(() => Math.random() - 0.5)) {
        const cnt = new Map();
        cy.getElementById(id).connectedEdges().forEach((e) => {
          const o = e.source().id() === id ? e.target().id() : e.source().id();
          const l = label.get(o); cnt.set(l, (cnt.get(l) || 0) + (e.data("w") || 1));
        });
        let best = label.get(id), bw = -1;
        cnt.forEach((w, l) => { if (w > bw) { bw = w; best = l; } });
        if (best !== label.get(id)) { label.set(id, best); changed = true; }
      }
      if (!changed) break;
    }
    const size = new Map(); label.forEach((l) => size.set(l, (size.get(l) || 0) + 1));
    const rank = [...size.entries()].sort((a, b) => b[1] - a[1]).map(([l]) => l);
    const out = new Map(); label.forEach((l, id) => out.set(id, rank.indexOf(l)));
    return out;
  }

  /** Apply node colors (by type or community) and tint edges with the source node color. */
  function colorize() {
    const cy = state.cy; if (!cy) return;
    const byComm = state.ui.color === "community";
    const comm = byComm ? communities(cy) : null;
    cy.batch(() => {
      cy.nodes().forEach((n) => {
        const c = byComm ? (comm.get(n.id()) < PALETTE.length ? PALETTE[comm.get(n.id())] : "#64748b") : colorOf(n.data("type"));
        n.data("color", c);
      });
      cy.edges().forEach((e) => e.data("ec", e.source().data("color")));
    });
    $("legend").classList.toggle("hidden", byComm);
  }

  /** Keep relation names visible on the edges of the selected node. */
  function markSelectedEdges() {
    if (!state.cy || !state.node) return;
    const n = state.cy.getElementById(state.node);
    if (n.length) n.connectedEdges().addClass("lbl");
  }

  /** Floating tooltip for an edge under the cursor. */
  function showTip(ev) {
    const d = ev.target.data(), tip = $("tip");
    tip.replaceChildren(el("b", d.source + " → " + d.target), el("div", d.kw || "(ei avainsanoja)", "small"));
    const p = ev.renderedPosition;
    tip.style.left = Math.min(p.x + 12, $("cy").clientWidth - 260) + "px"; tip.style.top = p.y + 12 + "px";
    tip.classList.remove("hidden");
  }

  /** Show / hide the floating detail panel inside the graph canvas. */
  function openPanel() { $("panel-wrap").classList.remove("hidden"); $("panel").scrollTop = 0; }
  function closePanel() { $("panel-wrap").classList.add("hidden"); }

  /** Show the clicked relation in the floating panel. */
  function showRelation(edge) {
    openPanel();
    const d = edge.data();
    state.cy.elements().removeClass("hl lbl").addClass("dim");
    edge.removeClass("dim").addClass("hl"); edge.connectedNodes().removeClass("dim").addClass("hl");
    const p = $("panel");
    const mk = (id) => { const b = el("button", id, "ghost"); b.onclick = () => showEntity(id); return b; };
    const kws = el("div"); (d.kw || "").split(/[,;]/).map((s) => s.trim()).filter(Boolean).forEach((k) => kws.append(el("span", k, "kind")));
    fill(p, el("h2", "Suhde"), el("div", null, "rel-ends"), el("h4", "Avainsanat / suhteen nimi"), kws, el("h4", "Kuvaus"), el("p", d.desc || "Ei kuvausta."), el("h4", "Lähteet"));
    p.querySelector(".rel-ends").append(mk(d.source), el("span", "  →  "), mk(d.target));
    (d.docs || []).forEach((x) => p.append(srcChip(x)));
  }

  /** Wire the zoom / layout / display controls on the canvas. */
  function wireGraphControls() {
    const cy = () => state.cy;
    const zoom = (f) => { const c = cy(); if (!c) return; c.animate({ zoom: { level: c.zoom() * f, renderedPosition: { x: c.width() / 2, y: c.height() / 2 } }, duration: 150 }); };
    const toggle = (id, key, on) => { const b = $(id); b.onclick = () => { state.ui[key] = on(state.ui[key]); b.classList.toggle("active", !!state.ui[key] && state.ui[key] !== "type"); if (cy()) { cy().style(graphStyle()); if (key === "color") colorize(); } }; };
    $("z-in").onclick = () => zoom(1.4);
    $("z-out").onclick = () => zoom(1 / 1.4);
    $("z-fit").onclick = () => cy() && cy().animate({ fit: { eles: cy().elements(":visible"), padding: 30 }, duration: 250 });
    $("g-layout").onchange = (e) => runLayout(e.target.value, state.big);
    toggle("g-elabel", "elabel", (v) => !v);
    toggle("g-arrows", "arrows", (v) => !v);
    toggle("g-color", "color", (v) => (v === "type" ? "community" : "type"));
    $("g-arrows").classList.add("active");
    $("g-png").onclick = () => {
      if (!cy()) return;
      const a = el("a", null, null, { href: cy().png({ full: true, scale: 2, bg: cssv("--canvas2") }), download: "graafi.png" }); a.click();
    };
    $("g-full").onclick = () => { const w = document.querySelector(".canvas-wrap"); if (document.fullscreenElement) document.exitFullscreen(); else w.requestFullscreen && w.requestFullscreen(); };
    document.addEventListener("fullscreenchange", () => cy() && setTimeout(() => { cy().resize(); cy().fit(undefined, 30); }, 100));
  }



  function applyTypeFilter() {
    if (!state.cy) return;
    state.cy.nodes().forEach((n) => n.style("display", state.hidden.has(n.data("type")) ? "none" : "element"));
  }
  function clearHighlight() { if (!state.cy) return; state.cy.elements().removeClass("dim hl"); }
  /** Highlight given node ids and edge ids, dim the rest. */
  function highlight(nodeIds, edgeIds) {
    if (!state.cy) return;
    clearHighlight();
    const ns = state.cy.nodes().filter((n) => nodeIds.includes(n.id()));
    const es = state.cy.edges().filter((e) => edgeIds.includes(e.id()) || (nodeIds.includes(e.source().id()) && nodeIds.includes(e.target().id()) && edgeIds === null));
    if (!ns.length) return;
    state.cy.elements().addClass("dim");
    ns.removeClass("dim").addClass("hl");
    es.removeClass("dim").addClass("hl");
    state.cy.animate({ fit: { eles: ns, padding: 60 }, duration: 300 });
  }

  /* ---------------------------------------------------------- entity panel */
  function srcChip(d) {
    const s = el("span", d.name, "src");
    if (d.id) s.onclick = () => openDoc(d.id);
    return s;
  }

  async function showEntity(name, tab) {
    state.node = name;
    const p = $("panel");
    openPanel();
    fill(p, el("div", "Ladataan…", "muted"));
    let d;
    try { d = await api("/entity?name=" + encodeURIComponent(name)); }
    catch (e) { fill(p, el("div", e.message, "empty")); return; }
    const n = d.node;
    if (state.cy) {
      const node = state.cy.getElementById(name);
      if (node.length) {
        clearHighlight();
        const hood = node.closedNeighborhood();
        state.cy.elements().addClass("dim"); hood.removeClass("dim"); node.addClass("hl");
        if (node.degree() <= 30) node.connectedEdges().addClass("lbl");
      }
    }
    const tag = el("span", labelOf(n.type), "type-tag"); tag.style.background = colorOf(n.type);
    tag.prepend(el("i", null, "ti-mini", { style: 'background-image:url("' + iconOf(n.type) + '")' }));
    const head = el("div");
    head.append(el("h2", n.id), tag, el("span", "  " + n.degree + " suhdetta", "muted small"));
    const tabs = el("div", null, "tabs");
    const body = el("div");
    const views = {
      "Yhteenveto": () => {
        const w = el("div");
        w.append(el("p", n.summary || "Ei kuvausta."));
        if (n.descriptions.length > 1) {
          w.append(el("h4", "Lähdekohtaiset kuvaukset"));
          n.descriptions.forEach((t) => w.append(el("p", t, "small muted")));
        }
        if (d.events.length) {
          w.append(el("h4", "Tapahtumat"));
          d.events.forEach((ev) => w.append(el("div", [ev.date, ev.time].filter(Boolean).join(" ") + " – " + ev.description, "small")));
        }
        const focus = el("button", "Keskitä graafi tähän", "ghost"); focus.onclick = () => loadGraph(n.id);
        w.append(el("div", null, null), focus);
        return w;
      },
      ["Suhteet (" + d.relations.length + ")"]: () => {
        const w = el("div");
        if (!d.relations.length) w.append(el("div", "Ei suhteita.", "empty"));
        d.relations.forEach((r) => {
          const row = el("div", null, "rel");
          const a = el("a", r.other); a.onclick = () => showEntity(r.other);
          row.append(el("span", r.direction === "out" ? n.id + " → " : "", "muted small"), a, el("span", r.direction === "in" ? " → " + n.id : "", "muted small"));
          row.append(el("div", r.description || r.keywords || "", "d"));
          r.docs.forEach((x) => row.append(srcChip(x)));
          w.append(row);
        });
        return w;
      },
      ["Dokumentit (" + n.docs.length + ")"]: () => {
        const w = el("div");
        if (!n.docs.length) w.append(el("div", "Ei lähdedokumentteja.", "empty"));
        n.docs.forEach((x) => { const r = el("div", null, "rel"); r.append(srcChip(x)); w.append(r); });
        return w;
      },
    };
    const names = Object.keys(views);
    const select = (k) => { [...tabs.children].forEach((b) => b.classList.toggle("active", b.textContent === k)); fill(body, views[k]()); };
    names.forEach((k) => { const b = el("button", k, null, { type: "button" }); b.onclick = () => select(k); tabs.append(b); });
    fill(p, head, tabs, body);
    select(tab ? names.find((k) => k.startsWith(tab)) : names[0]);
  }

  /* ---------------------------------------------------------- documents */
  async function openDoc(id) {
    switchView("docs");
    await renderDocs(id);
  }

  async function renderDocs(openId) {
    const v = $("view-docs");
    fill(v, el("div", "Ladataan…", "muted"));
    try {
      state.docs = await api("/documents");
      const t = el("table");
      const head = el("tr"); ["Dokumentti", "Merkkejä", "Entiteettejä"].forEach((h) => head.append(el("th", h)));
      t.append(head);
      state.docs.forEach((d) => {
        const tr = el("tr"); const a = el("a", d.name, "link"); a.onclick = () => showDoc(d.id);
        const c1 = el("td"); c1.append(a);
        tr.append(c1, el("td", String(d.chars)), el("td", String(d.entities))); t.append(tr);
      });
      const detail = el("div", null, null, { id: "doc-detail" });
      fill(v, t, detail);
      if (openId) await showDoc(openId);
    } catch (e) { fill(v, el("div", e.message, "empty")); }
  }

  async function showDoc(id) {
    const box = $("doc-detail");
    fill(box, el("div", "Ladataan…", "muted"));
    try {
      const d = await api("/document?id=" + encodeURIComponent(id));
      const chips = el("div");
      d.entities.slice(0, 40).forEach((e) => { const s = el("span", e, "src"); s.onclick = () => { switchView("graph"); showEntity(e); }; chips.append(s); });
      fill(box, el("h4", d.name), el("div", d.content, "doc-text"), el("h4", "Dokumentissa mainitut entiteetit"), chips);
      box.scrollIntoView({ behavior: "smooth", block: "nearest" });
    } catch (e) { fill(box, el("div", e.message, "empty")); }
  }

  /* ---------------------------------------------------------- admin */
  const putJson = (path, body) => api(path, { method: "PUT", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });

  /** Show a status line (ok / error) inside an admin box. */
  function adminMsg(box, text, bad) {
    let m = box.querySelector(".admin-msg");
    if (!m) { m = el("div", null, "admin-msg"); box.append(m); }
    m.textContent = text; m.className = "admin-msg " + (bad ? "bad" : "ok");
  }

  /** Labelled form field helper: returns [wrapper, control]. */
  function field(label, ctl, hint) {
    const w = el("label", null, "af"); w.append(el("span", label, "af-l"), ctl);
    if (hint) w.append(el("span", hint, "af-h"));
    return [w, ctl];
  }

  /** Create an <input> (or <textarea>) with value and optional attributes. */
  function input(value, attrs, area) {
    const c = el(area ? "textarea" : "input", null, null, attrs);
    c.value = value == null ? "" : String(value);
    return c;
  }

  /** Run an admin save/reset call, show feedback, then re-render with fresh values. */
  async function adminDo(box, fn, okText) {
    adminMsg(box, "Tallennetaan…");
    try { state.admin = await fn(); adminMsg(box, okText); return true; }
    catch (e) { adminMsg(box, e.message, true); return false; }
  }

  /** One LLM role box (binding, model, host, limits, write-only API key). */
  function llmBox(a, r) {
    const box = el("div", null, "abox");
    const head = el("div", null, "abox-h");
    head.append(...[el("strong", "Rooli: " + r.role), r.overridden ? el("span", "muokattu", "badge") : null,
      el("span", r.api_key_set ? "API-avain: asetettu" : "API-avain: ei asetettu", "muted")].filter(Boolean));
    const bind = el("select"); a.bindings.forEach((b) => { const o = el("option", b); o.value = b; bind.append(o); });
    bind.value = r.binding;
    const model = input(r.model, { maxlength: 200 }), host = input(r.host, { maxlength: 500, placeholder: "(oletus)" });
    const mx = input(r.max_async, { type: "number", min: 1, max: 64 }), to = input(r.timeout, { type: "number", min: 5, max: 3600 });
    const key = input("", { type: "password", autocomplete: "new-password", maxlength: 500, placeholder: "(ei muutosta)" });
    const grid = el("div", null, "agrid");
    [["Binding", bind], ["Malli", model], ["Host", host], ["Rinnakkaisuus", mx], ["Aikakatkaisu (s)", to], ["API-avain (vain kirjoitus)", key]]
      .forEach(([l, c]) => grid.append(field(l, c)[0]));
    const save = el("button", "Tallenna"), reset = el("button", "Palauta oletus", "ghost");
    save.disabled = reset.disabled = !a.editable;
    save.onclick = async () => {
      const body = { binding: bind.value, model: model.value.trim(), host: host.value.trim() || null, max_async: Number(mx.value), timeout: Number(to.value) };
      if (key.value) body.api_key = key.value;
      if (await adminDo(box, () => putJson("/admin/llm/" + r.role, body), "Tallennettu. Muutos on käytössä heti.")) key.value = "";
    };
    reset.onclick = () => adminDo(box, () => post("/admin/reset", { section: "llm", role: r.role }), "Palautettu oletukseen.");
    const bar = el("div", null, "abar"); bar.append(save, reset);
    box.append(head, grid, bar);
    return box;
  }

  /** Render the "Admin asetukset" view with the current values pre-filled. */
  async function renderAdmin() {
    const v = $("view-admin");
    fill(v, el("div", "Ladataan…", "muted"));
    try {
      const a = state.admin = await api("/admin/settings");
      const root = el("div", null, "admin");
      const warn = !a.editable ? el("div", "Muokkaus on pois käytöstä palvelimella (EXPLORER_ADMIN_ENABLED). Arvot ovat vain luettavissa.", "admin-msg bad") : null;

      const s1 = el("section", null, "asec");
      s1.append(el("h3", "LLM-mallit ja -asetukset"),
        el("div", "Roolit: extract = entiteettien poiminta, keyword = hakusanat, query = vastaukset ja löydökset, vlm = kuvat. Muutos tulee voimaan heti; API-avainta ei koskaan näytetä.", "muted"));
      a.llm.forEach((r) => s1.append(llmBox(a, r)));

      const x = a.extraction, s2 = el("section", null, "asec abox");
      s2.append(el("h3", "Entiteettien poiminta (tuonti)"),
        el("div", "Koskee vain muutoksen jälkeen käsiteltäviä dokumentteja; jo muodostettu graafi ja välimuisti eivät muutu. " +
          "Tila: " + (a.json_mode ? "JSON" : "teksti") + ". Pakolliset paikkamerkit säilytettävä, esim. {language}, {input_text}.", "muted"));
      const lang = input(x.language, { maxlength: 60 });
      const gd = input(x.entity_types_guidance, { rows: 8, maxlength: 6000 }, true);
      const pr = { system: input(x.prompts.system.value, { rows: 12, maxlength: 20000 }, true),
        user: input(x.prompts.user.value, { rows: 8, maxlength: 20000 }, true),
        continue: input(x.prompts.continue.value, { rows: 8, maxlength: 20000 }, true) };
      s2.append(field("Kieli (poimittujen entiteettien ja kuvausten kieli)", lang, "Oletus: " + x.language_default)[0],
        field("Entiteettityypit (ohje)", gd)[0],
        field("Järjestelmäkehote" + (x.prompts.system.overridden ? " (muokattu)" : ""), pr.system)[0],
        field("Käyttäjäkehote" + (x.prompts.user.overridden ? " (muokattu)" : ""), pr.user)[0],
        field("Jatkokehote" + (x.prompts.continue.overridden ? " (muokattu)" : ""), pr.continue)[0]);
      const sv2 = el("button", "Tallenna"), rs2 = el("button", "Palauta oletukset", "ghost");
      sv2.disabled = rs2.disabled = !a.editable;
      sv2.onclick = async () => {
        const body = { language: lang.value.trim(), entity_types_guidance: gd.value, system_prompt: pr.system.value, user_prompt: pr.user.value, continue_prompt: pr.continue.value };
        Object.keys(body).forEach((k) => { if (!body[k]) delete body[k]; });
        await adminDo(s2, () => putJson("/admin/extraction", body), "Tallennettu. Voimassa seuraavista tuotavista dokumenteista alkaen.");
      };
      rs2.onclick = async () => { if (await adminDo(s2, () => post("/admin/reset", { section: "extraction" }), "Palautettu oletuksiin.")) renderAdmin(); };
      const b2 = el("div", null, "abar"); b2.append(sv2, rs2); s2.append(b2);

      const f = a.findings, s3 = el("section", null, "asec abox");
      s3.append(el("h3", "Keskeiset löydökset – kehote"),
        el("div", "Järjestelmäkehote löydösten muodostukseen. Vastauksen on pysyttävä JSON-muodossa avaimella \"findings\". Data annetaan erillisessä <data>-lohkossa.", "muted"));
      const fp = input(f.prompt, { rows: 8, maxlength: 4000 }, true);
      s3.append(field("Kehote" + (f.overridden ? " (muokattu)" : ""), fp)[0]);
      const sv3 = el("button", "Tallenna"), rs3 = el("button", "Palauta oletus", "ghost");
      sv3.disabled = rs3.disabled = !a.editable;
      sv3.onclick = () => adminDo(s3, () => putJson("/admin/findings-prompt", { prompt: fp.value }), "Tallennettu. Käytössä seuraavasta löydösten muodostuksesta.");
      rs3.onclick = async () => { if (await adminDo(s3, () => post("/admin/reset", { section: "findings" }), "Palautettu oletukseen.")) renderAdmin(); };
      const b3 = el("div", null, "abar"); b3.append(sv3, rs3); s3.append(b3);

      fill(v, root); root.append(...[warn, s1, s2, s3].filter(Boolean));
    } catch (e) { fill(v, el("div", e.message, "empty")); }
  }

  /* ---------------------------------------------------------- views */
  function switchView(v) {
    document.querySelectorAll("#nav button").forEach((b) => b.classList.toggle("active", b.dataset.view === v));
    ["graph", "network", "timeline", "map", "docs", "admin"].forEach((k) => $("view-" + k).classList.toggle("hidden", k !== v));
    if (v === "network") renderNetwork();
    if (v === "timeline") renderTimeline();
    if (v === "map") renderMap();
    if (v === "docs") renderDocs();
    if (v === "admin") renderAdmin();
    if (v === "graph" && state.cy) setTimeout(() => state.cy.resize(), 0);
  }

  async function renderNetwork() {
    const v = $("view-network");
    fill(v, el("div", "Lasketaan…", "muted"));
    try {
      const d = await api("/network");
      const t1 = el("table"); const h1 = el("tr");
      ["Entiteetti", "Tyyppi", "Suhteita", "Välillisyys"].forEach((h) => h1.append(el("th", h))); t1.append(h1);
      d.central.forEach((c) => {
        const tr = el("tr"); const a = el("a", c.id, "link"); a.onclick = () => { switchView("graph"); showEntity(c.id); };
        const td = el("td"); td.append(a);
        tr.append(td, el("td", labelOf(c.type)), el("td", String(c.degree)), el("td", String(c.betweenness))); t1.append(tr);
      });
      const comm = el("div");
      d.communities.forEach((c) => {
        const box = el("div", null, "rel"); box.append(el("b", "Ryhmä " + (c.index + 1) + " (" + c.size + " entiteettiä)"));
        const chips = el("div");
        c.members.forEach((m) => { const s = el("span", m, "src"); s.onclick = () => { switchView("graph"); showEntity(m); }; chips.append(s); });
        box.append(chips); comm.append(box);
      });
      const t2 = el("table"); const h2 = el("tr"); ["Suhde", "Paino"].forEach((h) => h2.append(el("th", h))); t2.append(h2);
      d.relations.forEach((r) => { const tr = el("tr"); tr.append(el("td", r.source + " ↔ " + r.target), el("td", String(r.weight))); t2.append(tr); });
      const g = el("div", null, "grid2"); const l = el("div"), r = el("div");
      l.append(el("h4", "Keskeisimmät entiteetit"), t1); r.append(el("h4", "Vahvimmat suhteet"), t2);
      g.append(l, r);
      fill(v, g, el("h4", "Yhteisöt (automaattinen ryhmittely)"), comm, el("p", "Laskettu graafin rakenteesta (ei LLM).", "muted small"));
    } catch (e) { fill(v, el("div", e.message, "empty")); }
  }

  const WD_SHORT = ["ma", "ti", "ke", "to", "pe", "la", "su"];
  const WD_LONG = ["maanantai", "tiistai", "keskiviikko", "torstai", "perjantai", "lauantai", "sunnuntai"];
  const MONTHS = ["tammikuu", "helmikuu", "maaliskuu", "huhtikuu", "toukokuu", "kesäkuu", "heinäkuu", "elokuu", "syyskuu", "lokakuu", "marraskuu", "joulukuu"];

  /** Parse "YYYY-MM-DD" to a UTC Date, or null when missing/invalid. */
  function parseDay(s) {
    const m = /^(\d{4})-(\d{2})-(\d{2})$/.exec(s || "");
    if (!m) return null;
    const d = new Date(Date.UTC(+m[1], +m[2] - 1, +m[3]));
    return d.getUTCMonth() === +m[2] - 1 ? d : null;
  }
  /** Weekday index with Monday = 0. */
  function wdIdx(d) { return (d.getUTCDay() + 6) % 7; }
  /** ISO 8601 week number. */
  function isoWeek(d) {
    const t = new Date(Date.UTC(d.getUTCFullYear(), d.getUTCMonth(), d.getUTCDate()));
    t.setUTCDate(t.getUTCDate() + 4 - (t.getUTCDay() || 7));
    return Math.ceil(((t - Date.UTC(t.getUTCFullYear(), 0, 1)) / 864e5 + 1) / 7);
  }
  /** Format a UTC date as d.m.yyyy. */
  function fiDate(d) { return d.getUTCDate() + "." + (d.getUTCMonth() + 1) + "." + d.getUTCFullYear(); }

  /** Calendar timeline: month grids with a per-day heat map plus a day-grouped agenda. */
  async function renderTimeline() {
    const v = $("view-timeline");
    fill(v, el("div", "Ladataan…", "muted"));
    try {
      const d = await api("/events");
      if (!d.items.length) { fill(v, enrichBox("Aikajanaa ei ole vielä muodostettu.")); return; }
      const q = el("input", null, "tl-filter", { type: "search", placeholder: "Suodata tapahtumia (teksti, henkilö, dokumentti)…" });
      const cal = el("div", null, "cal-wrap"), agenda = el("div", null, "agenda");
      const head = el("div", null, "tl-head");
      head.append(el("div", "LLM-poimittu aikajana dokumenteista – tarkista lähteistä.", "badge"), q);
      fill(v, head, cal, agenda);

      /** One event row (time, text, source and entity chips). */
      const row = (e) => {
        const r = el("div", null, "ev");
        r.append(el("div", e.time || "", "t"), el("div", e.description));
        const s = el("span", e.doc, "src"); s.onclick = () => openDoc(e.doc_id); r.append(s);
        (e.entities || []).forEach((n) => { const c = el("span", n, "src"); c.onclick = () => { switchView("graph"); showEntity(n); }; r.append(c); });
        return r;
      };

      /** Rebuild calendar and agenda for the current text filter. */
      const draw = () => {
        const f = q.value.trim().toLowerCase();
        const items = d.items.filter((e) => !f || (e.description + " " + (e.doc || "") + " " + (e.entities || []).join(" ")).toLowerCase().includes(f));
        const days = new Map(), undated = [];
        items.forEach((e) => {
          if (!parseDay(e.date)) { undated.push(e); return; }
          if (!days.has(e.date)) days.set(e.date, []);
          days.get(e.date).push(e);
        });
        const keys = [...days.keys()].sort();
        if (!keys.length && !undated.length) { fill(cal, el("div", "Ei hakua vastaavia tapahtumia.", "muted small")); fill(agenda); return; }
        const max = Math.max(1, ...[...days.values()].map((a) => a.length));

        const agendaDays = new Map();
        const pick = (k) => {
          const t = agendaDays.get(k); if (!t) return;
          agenda.querySelectorAll(".day.sel").forEach((x) => x.classList.remove("sel"));
          t.classList.add("sel"); t.scrollIntoView({ behavior: "smooth", block: "start" });
        };

        // calendar: one grid per month that has events
        const months = [...new Set(keys.map((k) => k.slice(0, 7)))];
        fill(cal, ...months.map((ym) => {
          const [y, m] = ym.split("-").map(Number);
          const first = new Date(Date.UTC(y, m - 1, 1)), len = new Date(Date.UTC(y, m, 0)).getUTCDate();
          const box = el("div", null, "month");
          box.append(el("div", MONTHS[m - 1] + " " + y, "mh"));
          const grid = el("div", null, "mgrid");
          grid.append(el("span", "vko", "wk h"), ...WD_SHORT.map((w, i) => el("span", w, "h" + (i > 4 ? " we" : ""))));
          let col = wdIdx(first);
          grid.append(el("span", String(isoWeek(first)), "wk"));
          for (let i = 0; i < col; i++) grid.append(el("span"));
          for (let day = 1; day <= len; day++) {
            if (col === 7) { col = 0; grid.append(el("span", String(isoWeek(new Date(Date.UTC(y, m - 1, day)))), "wk")); }
            const k = ym + "-" + String(day).padStart(2, "0"), n = (days.get(k) || []).length;
            const c = el("span", String(day), "d" + (col > 4 ? " we" : "") + (n ? " has" : ""));
            if (n) {
              c.style.background = "color-mix(in srgb, var(--accent) " + Math.round(18 + 62 * n / max) + "%, transparent)";
              c.title = n + " tapahtumaa"; c.append(el("i", String(n)));
              c.onclick = () => pick(k);
            }
            grid.append(c); col++;
          }
          box.append(grid);
          return box;
        }));

        // agenda grouped by day (weekday + week number)
        const blocks = keys.map((k) => {
          const dt = parseDay(k), evs = days.get(k).slice().sort((a, b) => (a.time || "").localeCompare(b.time || ""));
          const wrap = el("section", null, "day"); agendaDays.set(k, wrap);
          const h = el("div", null, "dayhead" + (wdIdx(dt) > 4 ? " we" : ""));
          h.append(el("b", WD_LONG[wdIdx(dt)] + " " + fiDate(dt)), el("span", "viikko " + isoWeek(dt), "muted small"), el("span", evs.length + " tapahtumaa", "cnt"));
          const list = el("div");
          wrap.append(h, list);
          const LIM = 8;
          evs.slice(0, LIM).forEach((e) => list.append(row(e)));
          if (evs.length > LIM) {
            const more = el("button", "Näytä kaikki " + evs.length, "more", { type: "button" });
            more.onclick = () => { evs.slice(LIM).forEach((e) => list.append(row(e))); more.remove(); };
            wrap.append(more);
          }
          return wrap;
        });
        if (undated.length) {
          const wrap = el("section", null, "day");
          const h = el("div", null, "dayhead"); h.append(el("b", "Ajankohta ei tiedossa"), el("span", undated.length + " tapahtumaa", "cnt"));
          wrap.append(h, ...undated.map(row));
          blocks.push(wrap);
        }
        fill(agenda, ...blocks);
      };
      q.oninput = draw; draw();
    } catch (e) { fill(v, el("div", e.message, "empty")); }
  }

  /** Box with a button that runs the one-time LLM enrichment and polls progress. */
  function enrichBox(msg) {
    const w = el("div", null, "empty");
    const status = el("div", "", "muted small");
    const b = el("button", "Muodosta aikajana ja paikat (LLM)", null, { type: "button" });
    b.onclick = async () => {
      b.disabled = true; status.textContent = "Käynnistetään…";
      try {
        await api("/enrich", { method: "POST" });
        const poll = async () => {
          const s = await api("/enrich/status");
          if (s.status === "running") { status.textContent = "Käsitellään dokumentteja " + (s.done || 0) + "/" + (s.total || "?"); setTimeout(poll, 2500); }
          else if (s.status === "done") { status.textContent = "Valmis."; state.cfg = await api("/config"); renderDataset(); renderBottom(); renderTimeline(); }
          else { status.textContent = "Käsittely epäonnistui."; b.disabled = false; }
        };
        poll();
      } catch (e) { status.textContent = e.message; b.disabled = false; }
    };
    w.append(el("p", msg), el("p", "Yksittäinen LLM-ajo lukee dokumentit ja poimii päivämäärälliset tapahtumat ja paikat. Kestää noin minuutin.", "muted small"), b, status);
    return w;
  }

  async function renderMap() {
    const v = $("view-map");
    fill(v, el("div", "Ladataan…", "muted"));
    try {
      const d = await api("/places");
      if (!d.items.length) { fill(v, enrichBox("Paikkoja ei ole vielä muodostettu.")); return; }
      const mapDiv = el("div", null, null, { id: "map" });
      const list = el("div");
      const located = d.items.some((p) => p.lat != null && p.lon != null);
      fill(v, el("div", located ? "Koordinaatit ovat LLM:n arvioita – tarkista ennen käyttöä." : "Aineiston paikat ovat kuvitteellisia tai yleisluontoisia – koordinaatteja ei voitu arvioida.", "badge"), located ? mapDiv : null, el("h4", "Paikat"), list);
      if (state.map) { state.map.remove(); state.map = null; }
      if (!located) {
        d.items.forEach((p) => {
          const row = el("div", null, "rel"); row.append(el("b", p.name), el("div", p.description, "d"));
          const s = el("span", p.doc, "src"); s.onclick = () => openDoc(p.doc_id); row.append(s); list.append(row);
        });
        return;
      }
      const m = L.map(mapDiv, { zoomControl: true, scrollWheelZoom: true }); state.map = m;
      L.tileLayer("https://tile.openstreetmap.org/{z}/{x}/{y}.png", { attribution: "© OpenStreetMap-tekijät", maxZoom: 19 }).addTo(m);
      L.control.scale({ metric: true, imperial: false }).addTo(m);
      const pts = [], markers = new Map();
      d.items.forEach((p) => {
        const row = el("div", null, "rel place-row");
        row.append(el("b", p.name), el("div", p.description, "d"));
        const has = p.lat != null && p.lon != null;
        if (!has) row.append(el("div", "Ei karttasijaintia", "d"));
        const s = el("span", p.doc, "src"); s.onclick = (ev) => { ev.stopPropagation(); openDoc(p.doc_id); }; row.append(s);
        list.append(row);
        if (has) {
          pts.push([p.lat, p.lon]);
          const mk = L.circleMarker([p.lat, p.lon], { radius: 8, color: "#ffffff", weight: 2, fillColor: "#ef4444", fillOpacity: 0.9 }).addTo(m);
          const pop = el("div"); pop.append(el("b", p.name), el("div", p.description || ""), el("div", p.geo_note || "Sijainti on arvio", "small muted"));
          mk.bindPopup(pop); mk.bindTooltip(p.name);
          markers.set(row, mk);
          row.style.cursor = "pointer";
          row.onclick = () => { m.flyTo([p.lat, p.lon], Math.max(m.getZoom(), 16), { duration: 0.6 }); mk.openPopup(); };
        }
      });
      const c = d.geo && d.geo.center;
      if (c) m.setView(c, d.geo.zoom || 12);
      else if (pts.length) m.fitBounds(pts, { padding: [30, 30], maxZoom: 12 });
      else m.setView([62, 25], 5);
      if (pts.length && c) m.fitBounds(pts, { padding: [40, 40], maxZoom: 15 });
      setTimeout(() => m.invalidateSize(), 50);
    } catch (e) { fill(v, el("div", e.message, "empty")); }
  }

  /* ---------------------------------------------------------- bottom row */
  /** Render the findings card (left column). */
  function renderBottom() { renderFindings(); }

  function renderFindings() {
    const body = document.querySelector("#b-findings .body");
    if (!state.findings.length) { fill(body, el("div", "Paina ”Muodosta löydökset” – löydökset tuottaa kielimalli ja niissä on lähdeviitteet.", "muted small")); return; }
    fill(body, ...state.findings.map((f) => {
      const d = el("div", null, "finding");
      const t = el("b"); t.append(el("span", f.kind, "kind " + f.kind), document.createTextNode(f.title));
      d.append(t, el("div", f.text, "small"));
      f.sources.forEach((s) => { const c = el("span", s, "src"); const doc = state.docs.find((x) => x.name === s); if (doc) c.onclick = () => openDoc(doc.id); d.append(c); });
      f.entities.forEach((n) => { const c = el("span", n, "src"); c.onclick = () => { switchView("graph"); showEntity(n); }; d.append(c); });
      return d;
    }));
  }

  async function makeFindings() {
    const b = $("findings-btn"); b.disabled = true; b.textContent = "Analysoidaan…";
    try {
      if (!state.docs.length) state.docs = await api("/documents");
      const r = await post("/findings", { question: state.question || null });
      state.findings = r.findings; renderFindings();
      $("report-btn").disabled = !state.findings.length;
    } catch (e) { fill(document.querySelector("#b-findings .body"), el("div", e.message, "empty")); }
    b.disabled = false; b.textContent = "Muodosta löydökset";
  }

  async function makeReport() {
    const b = $("report-btn"); b.disabled = true; b.textContent = "Luodaan…";
    try {
      const r = await post("/report", { question: state.question || null, findings: state.findings });
      $("modal-body").textContent = r.markdown; $("modal").classList.remove("hidden");
    } catch (e) { alert(e.message); }
    b.disabled = false; b.textContent = "Luo raportti";
  }

  /* ---------------------------------------------------------- markdown */
  /** Append inline markdown (**bold**, *italic*, `code`, [text](http-url), [n] refs) as DOM nodes; no HTML is ever parsed. */
  function inlineMd(parent, s) {
    const re = /(\*\*([^*]+)\*\*|__([^_]+)__|`([^`]+)`|\*([^*\s][^*]*)\*|\[([^\]]+)\]\((https?:\/\/[^\s)]+)\)|\[(\d{1,3})\])/g;
    let last = 0, m;
    while ((m = re.exec(s))) {
      if (m.index > last) parent.append(document.createTextNode(s.slice(last, m.index)));
      if (m[2] || m[3]) parent.append(el("strong", m[2] || m[3]));
      else if (m[4]) parent.append(el("code", m[4]));
      else if (m[5]) parent.append(el("em", m[5]));
      else if (m[6]) { const a = el("a", m[6], "link", { href: m[7], target: "_blank", rel: "noopener noreferrer" }); parent.append(a); }
      else parent.append(el("sup", "[" + m[8] + "]", "cite"));
      last = re.lastIndex;
    }
    if (last < s.length) parent.append(document.createTextNode(s.slice(last)));
  }

  /** Render a markdown subset (headings, lists, tables, code blocks, quotes, rules, paragraphs) into `target`. */
  function renderMd(text, target) {
    const lines = String(text).replace(/\r\n?/g, "\n").split("\n");
    const out = [];
    let i = 0, para = [];
    const flush = () => { if (para.length) { const p = el("p"); inlineMd(p, para.join(" ")); out.push(p); para = []; } };
    const isTableSep = (l) => /^\s*\|?\s*:?-{2,}:?\s*(\|\s*:?-{2,}:?\s*)*\|?\s*$/.test(l);
    const cells = (l) => l.trim().replace(/^\|/, "").replace(/\|$/, "").split("|").map((c) => c.trim());
    while (i < lines.length) {
      const line = lines[i];
      let m;
      if (/^\s*```/.test(line)) {
        flush(); const buf = []; i++;
        while (i < lines.length && !/^\s*```/.test(lines[i])) buf.push(lines[i++]);
        i++; out.push(el("pre", buf.join("\n"))); continue;
      }
      if (!line.trim()) { flush(); i++; continue; }
      if ((m = line.match(/^\s{0,3}(#{1,6})\s+(.*?)\s*#*\s*$/))) {
        flush(); const h = el("h" + Math.min(6, m[1].length + 1)); inlineMd(h, m[2]); out.push(h); i++; continue;
      }
      if (/^\s{0,3}([-*_])(\s*\1){2,}\s*$/.test(line)) { flush(); out.push(el("hr")); i++; continue; }
      if (line.includes("|") && i + 1 < lines.length && isTableSep(lines[i + 1])) {
        flush(); const head = cells(line); i += 2;
        const t = el("table"), thead = el("thead"), tr = el("tr");
        head.forEach((c) => { const th = el("th"); inlineMd(th, c); tr.append(th); }); thead.append(tr); t.append(thead);
        const tb = el("tbody");
        while (i < lines.length && lines[i].includes("|") && lines[i].trim()) {
          const r = el("tr"); cells(lines[i++]).forEach((c) => { const td = el("td"); inlineMd(td, c); r.append(td); }); tb.append(r);
        }
        t.append(tb); const wrap = el("div", null, "md-table"); wrap.append(t); out.push(wrap); continue;
      }
      if (/^\s*>\s?/.test(line)) {
        flush(); const buf = [];
        while (i < lines.length && /^\s*>\s?/.test(lines[i])) buf.push(lines[i++].replace(/^\s*>\s?/, ""));
        const q = el("blockquote"); inlineMd(q, buf.join(" ")); out.push(q); continue;
      }
      if (/^\s*([-*+]|\d+[.)])\s+/.test(line)) {
        flush();
        const ordered = /^\s*\d+[.)]\s+/.test(line);
        const list = el(ordered ? "ol" : "ul"); let li = null;
        while (i < lines.length) {
          const l = lines[i], mm = l.match(/^(\s*)([-*+]|\d+[.)])\s+(.*)$/);
          if (mm) { li = el("li"); inlineMd(li, mm[3]); li.style.marginLeft = Math.min(3, Math.floor(mm[1].length / 2)) * 14 + "px"; list.append(li); i++; }
          else if (li && l.trim() && /^\s{2,}\S/.test(l)) { li.append(document.createTextNode(" ")); inlineMd(li, l.trim()); i++; }
          else if (!l.trim() && i + 1 < lines.length && /^\s*([-*+]|\d+[.)])\s+/.test(lines[i + 1])) i++;
          else break;
        }
        out.push(list); continue;
      }
      para.push(line.trim()); i++;
    }
    flush();
    target.replaceChildren(...out);
  }


  /* ---------------------------------------------------------- ask */
  async function ask(q) {
    q = (q || "").trim(); if (q.length < 2) return;
    state.question = q;
    const box = $("answer"), body = $("answer-body"), refs = $("answer-refs");
    box.classList.remove("hidden"); body.textContent = "Haetaan…"; fill(refs);
    switchView("graph");
    post("/ask-data", { query: q }).then((r) => {
      highlight(r.entities, r.relations);
      const note = $("graph-note"); note.textContent = "Korostettu: kysymykseen liittyvät " + r.entities.length + " entiteettiä"; note.classList.remove("hidden");
    }).catch(() => {});
    try {
      const resp = await fetch(BASE + "/query/stream", {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ query: q, mode: "mix", stream: true, include_references: true, response_type: "Multiple Paragraphs", user_prompt: "Vastaa suomeksi ja viittaa lähdedokumentteihin." }),
      });
      if (!resp.ok) throw new Error("Vastaus epäonnistui (" + resp.status + ")");
      const reader = resp.body.getReader(), dec = new TextDecoder();
      let buf = "", text = "", refList = [];
      body.textContent = "";
      for (;;) {
        const { done, value } = await reader.read(); if (done) break;
        buf += dec.decode(value, { stream: true });
        let i;
        while ((i = buf.indexOf("\n")) >= 0) {
          const line = buf.slice(0, i).trim(); buf = buf.slice(i + 1); if (!line) continue;
          let j; try { j = JSON.parse(line); } catch (_) { continue; }
          if (j.references) refList = j.references;
          if (j.response) { text += j.response; renderMd(text, body); }
          if (j.error) text += "\n[Virhe: kielimallin vastaus keskeytyi]";
        }
      }
      if (text) renderMd(text, body); else body.textContent = "Ei vastausta.";
      fill(refs, ...refList.map((r) => {
        const name = (r.file_path || "").split(/[\\/]/).pop();
        const s = el("span", "[" + r.reference_id + "] " + name, "src");
        const doc = state.docs.find((x) => x.name === name); if (doc) s.onclick = () => openDoc(doc.id);
        return s;
      }));
    } catch (e) { body.textContent = e.message; }
  }

  /* ---------------------------------------------------------- path */
  async function findPath() {
    const a = $("path-a").value.trim(), b = $("path-b").value.trim(); if (!a || !b) return;
    const note = $("graph-note");
    try {
      const r = await api("/path?source=" + encodeURIComponent(a) + "&target=" + encodeURIComponent(b));
      if (!r.paths.length) { note.textContent = "Polkua ei löytynyt."; note.classList.remove("hidden"); return; }
      const p = r.paths[0];
      const missing = p.nodes.filter((n) => !state.cy.getElementById(n).length);
      if (missing.length) { await loadGraph(a); }
      highlight(p.nodes, p.steps.map((s) => s.edge));
      note.textContent = "Lyhin polku: " + p.nodes.join(" → ") + (r.paths.length > 1 ? " (+" + (r.paths.length - 1) + " vaihtoehtoa)" : "");
      note.classList.remove("hidden");
      openPanel();
      fill($("panel"), el("h2", "Polku"), ...r.paths.map((pp, i) => {
        const d = el("div", null, "rel"); d.append(el("b", "Vaihtoehto " + (i + 1) + ": " + pp.nodes.length + " solmua"));
        pp.steps.forEach((s) => d.append(el("div", s.from + " → " + s.to + (s.description ? ": " + s.description : ""), "small")));
        return d;
      }));
    } catch (e) { note.textContent = e.message; note.classList.remove("hidden"); }
  }

  /* ---------------------------------------------------------- wiring */
  document.querySelectorAll("#nav button").forEach((b) => (b.onclick = () => switchView(b.dataset.view)));

  /** Draggable / collapsible splitter between the question column and the work area; width persists. */
  function initSplitter() {
    const layout = document.querySelector(".layout"), sp = $("splitter"), tg = $("split-toggle");
    const MIN = 200, MAX = 700;
    const clamp = (w) => Math.max(MIN, Math.min(MAX, Math.round(w)));
    const fit = () => { if (state.cy) { state.cy.resize(); state.cy.fit(undefined, 30); } };
    const save = (k, v) => { try { localStorage.setItem(k, v); } catch (_) { /* ignore */ } };
    const setW = (w) => { layout.style.setProperty("--askw", clamp(w) + "px"); };
    const setCollapsed = (c) => {
      layout.classList.toggle("collapsed", c);
      tg.textContent = c ? "›" : "‹";
      save("explorer-ask-collapsed", c ? "1" : "0");
      setTimeout(fit, 0);
    };
    try {
      const w = parseInt(localStorage.getItem("explorer-ask-width"), 10);
      if (w) setW(w);
      setCollapsed(localStorage.getItem("explorer-ask-collapsed") === "1");
    } catch (_) { /* ignore */ }
    sp.addEventListener("pointerdown", (e) => {
      if (e.target === tg || e.button > 0) return;
      e.preventDefault();
      layout.classList.remove("collapsed");
      sp.setPointerCapture(e.pointerId);
      sp.classList.add("drag"); document.body.classList.add("resizing");
      const left = layout.getBoundingClientRect().left;
      const move = (ev) => setW(ev.clientX - left - 7);
      const up = () => {
        sp.removeEventListener("pointermove", move); sp.removeEventListener("pointerup", up); sp.removeEventListener("pointercancel", up);
        sp.classList.remove("drag"); document.body.classList.remove("resizing");
        tg.textContent = "‹"; save("explorer-ask-collapsed", "0");
        save("explorer-ask-width", String(clamp(parseInt(layout.style.getPropertyValue("--askw"), 10) || 300)));
        fit();
      };
      sp.addEventListener("pointermove", move); sp.addEventListener("pointerup", up); sp.addEventListener("pointercancel", up);
    });
    sp.addEventListener("dblclick", (e) => { if (e.target !== tg) setCollapsed(!layout.classList.contains("collapsed")); });
    tg.onclick = () => setCollapsed(!layout.classList.contains("collapsed"));
  }
  initSplitter();
  $("ask-form").onsubmit = (e) => { e.preventDefault(); ask($("ask-input").value); };
  $("answer-close").onclick = () => { $("answer").classList.add("hidden"); clearHighlight(); };
  $("panel-close").onclick = () => { closePanel(); state.node = null; clearHighlight(); if (state.cy) state.cy.edges().removeClass("lbl"); };
  wireGraphControls();
  $("theme-btn").onclick = () => setTheme(isLight() ? "dark" : "light");
  setTheme(document.documentElement.dataset.theme);
  $("path-btn").onclick = findPath;
  $("reset-btn").onclick = () => { $("path-a").value = ""; $("path-b").value = ""; loadGraph(null); };
  $("findings-btn").onclick = makeFindings;
  $("report-btn").onclick = makeReport;
  $("modal-close").onclick = () => $("modal").classList.add("hidden");
  $("modal-copy").onclick = () => navigator.clipboard && navigator.clipboard.writeText($("modal-body").textContent);
  $("modal-dl").onclick = () => {
    const a = el("a", null, null, { href: URL.createObjectURL(new Blob([$("modal-body").textContent], { type: "text/markdown" })), download: "raportti.md" });
    a.click();
  };
  init();
})();
