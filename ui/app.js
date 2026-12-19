/* RegTweaker — logique de l'interface. Toutes les actions passent par window.pywebview.api (moteur Python). */
"use strict";

const $ = (s, root = document) => root.querySelector(s);
const api = () => window.pywebview.api;
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) =>
({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" } [c]));
const nb = (s) => String(s ?? "").replace(/ ([:;!?»])/g, " $1").replace(/« /g, "« ");
const plural = (n, s = "s") => (n > 1 ? s : "");
const icon = (id, cls = "") => `<svg class="${cls}"><use href="#${id}"/></svg>`;

const S = {
  ready: false,
  page: "home",
  admin: true,
  tweaks: [],
  byId: {},
  cats: [],
  statuses: {},
  errors: {},
  pending: { session: 0, reboot: 0 },
  dismissed: "",
  backup: null,
  restorePoint: { enabled: true },
  startup: null,
  cleanupItems: [],
  cleanup: {},
  cleanSel: new Set(),
  cleanScanning: true,
  cleanResult: null,
  history: [],
  lastSeq: 0,
  busy: new Set(),
  openDetails: new Set(),
  openAdvanced: new Set(),
  bilan: null,
  bilanTimer: 0,
  app: {},
  windows: "",
  update: null,
  partie: null,
  pScan: null,
  pLive: null,
  pApps: new Set(),
  pOthers: new Set(),
  pOpts: {},
  pTimer: 0,
};

/* ================================================================ démarrage */
window.addEventListener("pywebviewready", boot);

async function boot() {
  const st = await api().init();
  document.documentElement.dataset.theme = st.theme;
  S.admin = st.admin;
  S.cats = st.categories;
  S.tweaks = st.tweaks;
  S.statuses = st.statuses;
  S.tweaks.forEach((t) => (S.byId[t.id] = t));
  S.backup = st.backup;
  S.pending = st.pending;
  S.restorePoint = st.restorePoint;
  S.history = st.history || [];
  S.lastSeq = S.history.reduce((m, e) => Math.max(m, e.seq || 0), 0);
  S.cleanupItems = st.cleanupItems;
  S.cleanupItems.forEach((i) => i.default && !i.locked && S.cleanSel.add(i.id));
  S.app = st.app;
  S.windows = `${st.windows} · build ${st.build}`;
  document.title = `${st.app.name} ${st.app.version}`;
  $("#brandSub").textContent = `${st.windows} · v${st.app.version}`;
  const pill = $("#adminPill");
  if (!S.admin) {
    pill.classList.add("limited");
    pill.querySelector("span").textContent = "Mode limité";
    pill.title = "Relancer en administrateur";
    pill.onclick = elevate;
  }
  $("#btnSite").onclick = () => api().open_site();
  $("#btnSupport").onclick = () => api().open_support();
  $("#nav").addEventListener("click", (ev) => {
    const item = ev.target.closest("[data-page]");
    if (item) go(item.dataset.page);
  });
  $("#page").addEventListener("click", onPageClick);
  partieInit(st.partie);
  render();
  poll();
}

// le bilan relit le PC après chaque changement, une fois l'activité retombée
function refreshBilan() {
  clearTimeout(S.bilanTimer);
  S.bilanTimer = setTimeout(() => api().bilan(), 900);
}

function poll() {
  api().poll().then((events) => events.forEach(onEvent)).catch(() => {}).finally(() => setTimeout(poll, 120));
}

function onEvent(e) {
  switch (e.kind) {
    case "bilan":
      S.bilan = e.items;
      render();
      break;
    case "ready":
      S.ready = true;
      api().bilan();
      setTimeout(() => $("#splash").classList.add("done"), 200);
      render();
      break;
    case "statuses":
      S.statuses = e.statuses;
      render();
      break;
    case "tweak":
      S.busy.delete("t:" + e.id);
      refreshBilan();
      if (e.status) S.statuses[e.id] = e.status;
      if (e.error) {
        S.errors[e.id] = e.error;
        if (!e.quiet) toast(`${S.byId[e.id].name} : ${e.error}`, "error");
      } else delete S.errors[e.id];
      render();
      break;
    case "pending":
      S.pending = { session: e.session, reboot: e.reboot };
      render();
      break;
    case "backup":
      S.backup = e;
      render();
      break;
    case "startup":
      S.startup = e.items;
      render();
      break;
    case "startup_item": {
      S.busy.delete("s:" + e.item.id);
      const index = (S.startup || []).findIndex((i) => i.id === e.item.id);
      if (index >= 0) S.startup[index] = e.item;
      if (e.error) toast(`${e.item.display} : ${e.error}`, "error");
      render();
      break;
    }
    case "cleanup_item":
      S.cleanup[e.id] = e;
      render();
      break;
    case "cleanup_done":
      S.cleanScanning = false;
      render();
      break;
    case "job":
      onJob(e);
      break;
    case "result":
      onResult(e);
      break;
    case "log":
      if (e.seq && e.seq <= S.lastSeq) break; // déjà reçu avec l'état initial
      S.lastSeq = Math.max(S.lastSeq, e.seq || 0);
      S.history.push(e);
      if (S.history.length > 300) S.history.shift();
      if (S.page === "backup") render();
      break;
    case "toast":
      toast(e.text, e.level === "error" ? "error" : "info");
      break;
    case "partie_scan":
    case "partie_live":
    case "partie_state":
      onPartieEvent(e);
      break;
  }
}

/* ================================================================ navigation et rendu */
const statusOf = (t) => S.statuses[t.id] || "unknown";
const isOn = (t) => statusOf(t) === "on";
const locked = (t) => t.hklm && !S.admin;

function go(page) {
  S.page = page;
  const el = $("#page");
  el.style.animation = "none";
  el.offsetHeight; // relance l'animation d'apparition
  el.style.animation = "";
  $("#content").scrollTop = 0;
  if (page === "jeu" && S.partie && S.partie.state === "idle") api().partie_scan();
  render();
}

function render() {
  renderNav();
  const cat = S.cats.find((c) => c.id === S.page);
  const body = cat ? pageCategory(cat) :
    S.page === "jeu" ? pageJeu() :
    S.page === "bilan" ? pageBilan() :
    S.page === "startup" ? pageStartup() :
    S.page === "cleanup" ? pageCleanup() :
    S.page === "backup" ? pageBackup() :
    S.page === "about" ? pageAbout() :
    pageHome();
  $("#page").innerHTML = banners() + body;
}

function renderNav() {
  const items = [
    ["home", "Accueil", "i-home"],
    ["bilan", "Bilan de performance", "i-pulse"],
    ["§", "Réglages"]
  ];
  for (const c of S.cats) items.push([c.id, c.name, c.icon, S.ready ? bank(S.tweaks.filter((t) => t.category === c.id)) : ""]);
  items.push(["§", "Outils"], ["startup", "Applications au démarrage", "i-rocket", ""], ["cleanup", "Nettoyage",
      "i-broom", ""
    ],
    ["backup", "Sauvegarde", "i-shield", ""], ["about", "À propos", "i-info", ""]);
  $("#nav").innerHTML = items.map(([id, name, ic, extra]) => id === "§" ?
    `<div class="nav-section">${esc(name)}</div>` :
    `<button class="nav-item${S.page === id ? " active" : ""}" data-page="${id}">${icon(ic)}<span class="label">${esc(name)}</span>${extra || ""}</button>`
  ).join("");
  renderLaunch();
}

/* rangée de témoins : un carré par réglage, plein quand il est en marche */
function bank(list) {
  return `<span class="bank" aria-hidden="true">${list.map((t) => `<i class="${statusOf(t)}"></i>`).join("")}</span>`;
}

function banners() {
  let html = partieBanner();
  if (!S.admin) {
    html +=
      `<div class="banner danger">${icon("i-lock")}<div class="text"><b>Mode limité</b><span>Sans droits administrateur, les réglages du système sont verrouillés.</span></div>
      <div class="actions"><button class="btn small primary" data-action="elevate">Relancer en administrateur</button></div></div>`;
  }
  const key = `${S.pending.reboot}:${S.pending.session}`;
  if (S.dismissed !== key && (S.pending.reboot || S.pending.session)) {
    const reboot = S.pending.reboot > 0;
    const n = reboot ? S.pending.reboot + S.pending.session : S.pending.session;
    html +=
      `<div class="banner warn">${icon(reboot ? "i-restart" : "i-logout")}<div class="text">
      <b>${reboot ? "Redémarrage nécessaire" : "Reconnexion nécessaire"}</b>
      <span>${n} modification${plural(n)} prendr${n > 1 ? "ont" : "a"} effet ${reboot ? "après le redémarrage du PC" : "à votre prochaine ouverture de session"}.</span></div>
      <div class="actions"><button class="btn small ghost" data-action="dismiss">Plus tard</button>
      <button class="btn small primary" data-action="${reboot ? "reboot" : "logoff"}">${reboot ? "Redémarrer" : "Se déconnecter"}</button></div></div>`;
  }
  return html;
}

/* ---------------------------------------------------------------- accueil */
function pageHome() {
  const total = S.tweaks.length;
  const on = S.tweaks.filter(isOn).length;
  const todo = S.tweaks.filter((t) => t.recommended && !isOn(t) && !locked(t));
  let heading, text, actions;
  if (!S.ready) {
    heading = "Analyse de votre PC…";
    text = "RegTweaker vérifie l'état de chaque réglage.";
    actions = "";
  } else if (todo.length) {
    heading = `${todo.length} réglage${plural(todo.length)} recommandé${plural(todo.length)} à activer`;
    text =
      "Moins de publicités et de sollicitations, une recherche plus rapide, des fichiers plus sûrs. Tout est sauvegardé : vous pouvez revenir en arrière à tout moment.";
    actions = `<button class="btn primary" data-action="recommended">${icon("i-spark")}Activer les recommandations</button>
               <button class="btn ghost" data-action="rec-list">Voir la liste</button>`;
  } else {
    heading = "Les réglages recommandés sont actifs";
    text = "Parcourez les catégories pour aller plus loin, ou utilisez les outils ci-dessous.";
    actions = `<button class="btn secondary" data-go="privacy">Parcourir les réglages</button>`;
  }
  const startupOn = S.startup ? S.startup.filter((i) => i.enabled).length : 0;
  const cleanTotal = selectedCleanSize();
  const warn = S.bilan ? S.bilan.filter((b) => b.state === "warn").length : null;
  const tiles = [
    ["bilan", "i-pulse", "Bilan", warn === null ? "Mesure en cours…" : warn ? `${warn} point${plural(warn)} à corriger` :
      "Rien à corriger", warn ? "Corriger" : "Voir"
    ],
    ["startup", "i-rocket", "Démarrage", S.startup ?
      `${startupOn} application${plural(startupOn)} sur ${S.startup.length} au démarrage` : "Analyse…", "Gérer"
    ],
    ["cleanup", "i-broom", "Nettoyage", S.cleanScanning && cleanTotal === null ? "Analyse…" :
      `${formatSize(cleanTotal || 0)} à libérer`, "Nettoyer"
    ],
    ["backup", "i-shield", "Sauvegarde", S.backup ? `${S.backup.captured} valeurs d'origine conservées` : "…",
    "Voir"],
  ];
  const banks = S.cats.map((c) => {
    const list = S.tweaks.filter((t) => t.category === c.id);
    const n = list.filter(isOn).length;
    return `<button class="circuit" data-go="${c.id}"><span class="circuit-name">${icon(c.icon)}${esc(c.name)}</span>
      ${bank(list)}<span class="circuit-n">${S.ready ? `${n}<small>/${list.length}</small>` : "–"}</span></button>`;
  }).join("");
  return `<div class="page-head"><span class="plate">Tableau général</span><h1>${S.ready ? `${on} réglage${plural(on)} en marche` : "Analyse du PC…"}</h1>
      <p>${S.ready ? `Sur ${total} disponibles. Chaque carré est un réglage : plein, il est appliqué.` : "&nbsp;"}</p></div>
    <section class="board${S.ready && !todo.length ? " done" : ""}">
      <div class="circuits">${banks}</div>
      <div class="board-msg"><div><h2>${esc(heading)}</h2><p>${esc(nb(text))}</p></div><div class="actions">${actions}</div></div>
    </section>
    ${jeuCard()}
    <div class="section-title">Mesures et outils</div>
    <div class="tiles">${tiles.map(([page, ic, title, value, cta]) => `<button class="tile" data-go="${page}">
      <span class="tile-title">${icon(ic)}${title}</span><span class="tile-value">${esc(value)}</span>
      <span class="tile-go">${cta}${icon("i-chevron")}</span></button>`).join("")}</div>`;
}

/* ---------------------------------------------------------------- bilan de performance */
function pageBilan() {
  const head = `<div class="page-head"><span class="plate">Relevé</span><h1>Bilan de performance</h1>
    <p>Ce qui freine réellement ce PC, mesuré à l'instant. Chaque correction est sauvegardée et annulable.</p></div>`;
  if (!S.bilan) return head + `<div class="group"><div class="empty"><span class="spin"></span>Mesure du PC…</div></div>`;
  const warn = S.bilan.filter((b) => b.state === "warn");
  const fixable = warn.filter((b) => b.fix && !(b.action && b.action.type === "tweak" && locked(S.byId[b.action.id] || {})));
  const ok = S.bilan.filter((b) => b.state === "ok").length;
  const summary = warn.length ?
    `<section class="board bilan-hero"><div class="strip">${strip()}<span>${ok} sur ${S.bilan.length} au bon réglage</span></div>
      <div><h2>${warn.length} point${plural(warn.length)} à améliorer</h2><p>${fixable.length ?
        fixable.length === warn.length ? `${warn.length > 1 ? "Tous se corrigent" : "Il se corrige"} ici en un clic.` :
        `${fixable.length} se corrige${fixable.length > 1 ? "nt" : ""} ici en un clic ; les autres se règlent hors de RegTweaker (Windows, BIOS ou matériel) : chaque ligne renvoie au guide.` :
        `${warn.length > 1 ? "Ils se règlent" : "Il se règle"} hors de RegTweaker (Windows, BIOS ou matériel) : ${warn.length > 1 ? "chaque ligne renvoie" : "la ligne renvoie"} au guide qui explique comment.`}</p>
      <div class="actions">${fixable.length ? `<button class="btn primary" data-action="fix-all" ${S.admin ? "" : "disabled"}>${icon("i-spark")}Tout corriger</button>` : ""}
      <button class="btn ghost" data-action="bilan-refresh">Mesurer à nouveau</button></div></div></section>` :
    `<section class="board done bilan-hero"><div class="strip">${strip()}<span>Tout est au bon réglage</span></div>
      <div><h2>Rien ne freine ce PC</h2><p>Les points mesurés sont au bon réglage. Le bilan se met à jour après chaque changement.</p>
      <div class="actions"><button class="btn ghost" data-action="bilan-refresh">Mesurer à nouveau</button></div></div></section>`;
  const row = (b) => {
    const a = b.action;
    const btn = !a ? "" : a.type === "fix" || a.type === "power" || (a.type === "tweak" && b.fix) ?
      `<button class="btn small primary" data-fix="${esc(b.fix)}" ${S.admin ? "" : "disabled"}>${esc(a.label)}</button>` :
      a.type === "tweak" ? `<button class="btn small ghost" data-go="${esc((S.byId[a.id] || {}).category || "gaming")}" data-open="${esc(a.id)}">${esc(a.label)}</button>` :
      a.type === "page" ? `<button class="btn small ghost" data-go="${esc(a.page)}">${esc(a.label)}</button>` :
      a.type === "action" ? `<button class="btn small primary" data-action="${esc(a.action)}">${esc(a.label)}</button>` :
      a.type === "overlay" ? `<button class="btn small ghost" data-overlay="${esc(a.id)}">${esc(a.label)}</button>` :
      `<button class="btn small ghost" data-uri="${esc(a.uri || a.url)}">${esc(a.label)}${a.type === "guide" ? icon("i-ext") : ""}</button>`;
    // le guide du site qui explique ce point, sauf si le bouton y mène déjà
    const guide = b.guide && !(a && a.url === b.guide.url) ?
      `<button class="linkish guide-link" data-uri="${esc(b.guide.url)}">${esc(nb(b.guide.title))}${icon("i-ext")}</button>` : "";
    // overlays : la page d'aide de l'éditeur (son adresse reste côté Python)
    const help = b.help ?
      `<button class="linkish guide-link" data-overlay-help="${esc(b.id.replace(/^overlay-/, ""))}">${esc(nb(b.help.label))}${icon("i-ext")}</button>` : "";
    const mark = b.state === "warn" ? icon("i-warning") : b.state === "ok" ? icon("i-check") : icon("i-info");
    return `<div class="row bilan-row ${b.state}"><div class="bilan-mark">${mark}</div>
      <div class="row-main"><div class="row-title">${esc(nb(b.title))}</div><div class="row-desc">${esc(nb(b.detail))}</div>${guide}${help}</div>
      <div class="reading">${esc(b.reading || "")}</div><div class="row-side">${btn}</div></div>`;
  };
  const groups = [];
  for (const b of S.bilan) {
    let g = groups.find((x) => x.name === b.group);
    if (!g) groups.push(g = { name: b.group || "Bilan", items: [] });
    g.items.push(b);
  }
  return head + summary + groups.map((g) => {
    const n = g.items.filter((b) => b.state === "warn").length;
    return `<div class="section-title">${esc(g.name)}${n ? `<span class="todo">${n} à corriger</span>` : ""}</div>
      <div class="group">${g.items.map(row).join("")}</div>`;
  }).join("") + `<div class="section-title">Demander de l'aide</div><div class="group"><div class="row"><div class="row-main">
      <div class="row-title">Rapport de ce PC</div>
      <div class="row-desc">Le bilan et les réglages en marche, en texte, à coller sur le Discord ou dans une demande d'assistance. Il ne contient ni nom d'utilisateur ni nom de PC.</div></div>
      <div class="row-side"><button class="btn small primary" data-action="report-copy">${icon("i-copy")}Copier</button>
      <button class="btn small ghost" data-action="report-save">Enregistrer (.txt)</button></div></div></div>
    <p class="hint">Le bilan reprend les vérifications des guides de helloptimizer.fr. Il ne fait que lire : rien ne
    change tant que vous ne cliquez pas sur une correction. Le test réseau échange 20 pings avec votre box, sans passer par Internet.</p>`;
}

/* une case par point mesuré, dans l'ordre du relevé */
function strip() {
  return `<span class="bank big" aria-hidden="true">${S.bilan.map((b) => `<i class="${b.state === "ok" ? "on" : b.state}"></i>`).join("")}</span>`;
}

/* ---------------------------------------------------------------- catégories de réglages */
function pageCategory(cat) {
  const list = S.tweaks.filter((t) => t.category === cat.id);
  const normal = list.filter((t) => !t.advanced);
  const advanced = list.filter((t) => t.advanced);
  const open = S.openAdvanced.has(cat.id);
  let html = `<div class="page-head"><h1>${esc(cat.name)}</h1><p>${esc(nb(cat.subtitle))}</p></div>
    <div class="group">${normal.map(rowTweak).join("")}</div>`;
  if (advanced.length) {
    html += `<button class="adv-toggle${open ? " open" : ""}" data-adv="${cat.id}">${icon("i-chevron")}Réglages avancés (${advanced.length})
      <small>à réserver aux utilisateurs avertis</small></button>`;
    if (open) html += `<div class="group">${advanced.map(rowTweak).join("")}</div>`;
  }
  html +=
    `<p class="hint">Chaque valeur est sauvegardée avant d'être modifiée. Désactiver un réglage rétablit la valeur d'origine.</p>`;
  return html;
}

function rowTweak(t) {
  const st = statusOf(t);
  const on = st === "on";
  const busy = S.busy.has("t:" + t.id);
  const lock = locked(t);
  const meta = [];
  meta.push(`<span>${icon(t.restart ? "i-restart" : "i-check")}${esc(t.restartLabel)}</span>`);
  if (st === "partial") meta.push(`<span class="partial">${icon("i-warning")}Partiellement appliqué</span>`);
  if (st === "denied") meta.push(`<span class="error">${icon("i-lock")}Lecture refusée</span>`);
  if (S.errors[t.id]) meta.push(`<span class="error">${icon("i-warning")}${esc(S.errors[t.id])}</span>`);
  meta.push(
    `<button class="linkish" data-details="${t.id}">${S.openDetails.has(t.id) ? "Masquer les détails" : "Détails"}</button>`
    );
  const details = S.openDetails.has(t.id) ?
    `<div class="details">${t.note ? `<div class="note">${esc(nb(t.note))}</div>` : ""}${t.details.map((d) =>
        `<div><code>${esc(d.key)}</code><br><code>${esc(d.name)} = ${esc(d.value)}</code></div>`).join("")}</div>` :
    "";
  const disabled = lock || !S.ready || st === "unknown";
  return `<div class="item"><div class="row"><div class="row-main">
      <div class="row-title">${esc(nb(t.name))}${t.recommended ? `<span class="pill">Recommandé</span>` : ""}</div>
      <div class="row-desc">${esc(nb(t.description))}</div>
      <div class="row-meta">${t.details[0] ? `<code class="tag" title="${esc(t.details[0].key)}">${esc(t.details[0].name)} = ${esc(String(t.details[0].value).replace(/ \(0x[0-9a-f]+\)$/i, ""))}${t.details.length > 1 ? ` +${t.details.length - 1}` : ""}</code>` : ""}${meta.join("")}</div></div>
    <div class="row-side">${lock ? `<span class="lock" title="Droits administrateur requis">${icon("i-lock")}</span>` : ""}
      <button class="switch${on ? " on" : ""}${busy ? " busy" : ""}" role="switch" aria-checked="${on}" aria-label="${esc(t.name)}"
        data-tweak="${t.id}" ${disabled ? "disabled" : ""} title="${lock ? "Droits administrateur requis" : on ? "Désactiver" : "Activer"}"><i></i><span>I</span><span>O</span></button></div></div>
    ${details}</div>`;
}

/* ---------------------------------------------------------------- démarrage */
function pageStartup() {
  let html =
    `<div class="page-head"><h1>Applications au démarrage</h1>
    <p>Choisissez ce qui se lance à l'ouverture de session. Une application désactivée reste utilisable normalement.</p></div>`;
  if (!S.startup) return html + `<div class="group"><div class="empty"><span class="spin"></span></div></div>`;
  if (!S.startup.length) return html +
    `<div class="group"><div class="empty">Aucune application ne se lance au démarrage.</div></div>`;
  const on = S.startup.filter((i) => i.enabled).length;
  html +=
    `<p class="hint" style="margin:0 0 12px">${on} application${plural(on)} sur ${S.startup.length} se lance${on > 1 ? "nt" : ""} au démarrage.</p>`;
  html += `<div class="group">${S.startup.map((item) => {
    const busy = S.busy.has("s:" + item.id);
    const lock = item.admin && !S.admin;
    const hue = [...item.display].reduce((h, ch) => (h * 31 + ch.charCodeAt(0)) % 360, 7);
    const who = [item.publisher, item.scope === "machine" ? "tous les utilisateurs" : ""].filter(Boolean).join(" · ");
    return `<div class="row"><div class="row-icon avatar" style="--h:${hue}">${esc(item.display.trim().charAt(0).toUpperCase())}</div>
      <div class="row-main"><div class="row-title">${esc(item.display)}</div>
        <div class="row-desc" title="${esc(item.command)}">${esc(who || "Éditeur inconnu")}</div></div>
      <div class="row-side">${lock ? `<span class="lock" title="Droits administrateur requis">${icon("i-lock")}</span>` : ""}
        <button class="switch${item.enabled ? " on" : ""}${busy ? " busy" : ""}" role="switch" aria-checked="${item.enabled}"
          aria-label="${esc(item.display)}" data-startup="${esc(item.id)}" ${lock ? "disabled" : ""}><i></i><span>I</span><span>O</span></button></div></div>`;
  }).join("")}</div>`;
  html +=
    `<p class="hint">C'est le même réglage que l'onglet Démarrage du Gestionnaire des tâches : les deux restent synchronisés.</p>`;
  return html;
}

/* ---------------------------------------------------------------- nettoyage */
function selectedCleanSize() {
  let total = 0,
    known = false;
  for (const id of S.cleanSel) {
    const r = S.cleanup[id];
    if (r && r.size != null) { total += r.size;
      known = true; }
  }
  return known ? total : null;
}

function pageCleanup() {
  let html =
    `<div class="page-head"><h1>Nettoyage</h1><p>Libérez de l'espace en supprimant uniquement des fichiers inutiles.</p></div>`;
  if (S.cleanResult) html += `<div class="result">${icon("i-check")}${esc(S.cleanResult)}</div>`;
  html += `<div class="group">${S.cleanupItems.map((item) => {
    const r = S.cleanup[item.id];
    const selected = S.cleanSel.has(item.id);
    const side = item.locked ? `<span class="size" title="Droits administrateur requis">${icon("i-lock")}</span>`
      : !r ? `<span class="size"><span class="spin"></span></span>`
      : `<span class="size">${r.size == null ? "—" : r.size === 0 ? "Vide" : esc(r.sizeText)}</span>`;
    return `<div class="row${item.locked ? "" : " clickable"}" ${item.locked ? "" : `data-clean="${item.id}"`}>
      <button class="check${selected && !item.locked ? " on" : ""}" ${item.locked ? "disabled" : ""} aria-label="${esc(item.name)}" tabindex="-1">${icon("i-check")}</button>
      <div class="row-main"><div class="row-title">${esc(item.name)}</div><div class="row-desc">${esc(nb(item.description))}</div></div>
      <div class="row-side">${side}</div></div>`;
  }).join("")}</div>`;
  const total = selectedCleanSize();
  html +=
    `<div class="clean-bar"><div><b>${total == null ? "…" : formatSize(total)}</b> <span>à libérer</span></div>
    <div style="display:flex;gap:8px"><button class="btn ghost" data-action="rescan" ${S.cleanScanning ? "disabled" : ""}>Analyser à nouveau</button>
    <button class="btn primary" data-action="clean" ${!S.cleanSel.size || S.cleanScanning ? "disabled" : ""}>${icon("i-broom")}Nettoyer</button></div></div>`;
  html +=
    `<p class="hint">Les fichiers en cours d'utilisation et les fichiers temporaires de moins de 24 heures sont conservés.</p>`;
  return html;
}

/* ---------------------------------------------------------------- sauvegarde */
function pageBackup() {
  const b = S.backup;
  const date = b && b.created_at ? new Date(b.created_at).toLocaleDateString("fr-FR", { day: "numeric", month: "long",
    year: "numeric" }) : "";
  let html =
  `<div class="page-head"><h1>Sauvegarde</h1><p>Avant chaque modification, RegTweaker enregistre la valeur d'origine. Vous pouvez tout annuler à tout moment.</p></div>
    <div class="status-card"><div class="big-icon">${icon("i-shield")}</div>
      <div class="text"><b>Sauvegarde active</b><span>${b ? `${b.captured} valeurs d'origine conservées${date ? ` depuis le ${date}` : ""}` : "Préparation…"}</span></div>
      <div class="actions"><button class="btn secondary small" data-action="export">${icon("i-download")}Exporter (.reg)</button>
        <button class="btn ghost small" data-action="folder">${icon("i-folder")}Ouvrir le dossier</button></div></div>`;
  html += `<div class="section-title">Sécurité</div><div class="group"><div class="row"><div class="row-main">
      <div class="row-title">Point de restauration système</div>
      <div class="row-desc">Créé avant la première modification de chaque session. Windows en accepte un par 24 heures.</div></div>
    <div class="row-side"><button class="switch${S.restorePoint.enabled ? " on" : ""}" role="switch" aria-checked="${S.restorePoint.enabled}"
      data-action="rp" ${S.admin ? "" : "disabled"}><i></i><span>I</span><span>O</span></button></div></div></div>`;
  if (b && b.legacy) {
    html += `<div class="section-title">Anciens réglages</div><div class="banner warn">${icon("i-warning")}<div class="text">
      <b>${b.legacy} valeur${plural(b.legacy)} d'anciens réglages</b><span>Écrites par une version précédente de RegTweaker, ces valeurs ne correspondent plus à aucun réglage proposé.</span></div>
      <div class="actions"><button class="btn small primary" data-action="legacy">Les annuler</button></div></div>`;
  }
  const onCount = S.tweaks.filter(isOn).length;
  html += `<div class="section-title">Réinstallation ou autre PC</div><div class="group"><div class="row"><div class="row-main">
      <div class="row-title">Mes réglages dans un fichier</div>
      <div class="row-desc">Exportez la liste des ${onCount} réglage${plural(onCount)} en marche. Après une réinstallation de Windows, ou sur un autre PC, importez le fichier pour tout remettre en une fois.</div></div>
    <div class="row-side"><button class="btn small secondary" data-action="sel-export" ${onCount ? "" : "disabled"}>${icon("i-download")}Exporter</button>
      <button class="btn small ghost" data-action="sel-import">${icon("i-upload")}Importer</button></div></div></div>`;
  html +=
    `<div class="section-title">Annuler</div><div class="group"><div class="row"><div class="row-main">
      <div class="row-title">Annuler toutes les modifications</div>
      <div class="row-desc">Rétablit toutes les valeurs d'origine, y compris les applications au démarrage.</div></div>
    <div class="row-side"><button class="btn danger" data-action="undo-all">${icon("i-undo")}Tout annuler</button></div></div></div>`;
  const entries = S.history.slice().reverse().slice(0, 150);
  html += `<div class="section-title" style="display:flex;justify-content:space-between;align-items:center">Historique
      <button class="btn ghost small" data-action="logs">${icon("i-folder")}Fichiers journaux</button></div>
    <div class="group history">${entries.length ? entries.map((e) =>
      `<div class="row"><time>${esc(e.time)}</time><span class="${esc(e.level)}">${esc(e.text)}</span></div>`).join("")
      : `<div class="empty">Aucune action pour le moment.</div>`}</div>`;
  return html;
}

/* ---------------------------------------------------------------- à propos, mises à jour, soutien */
function updateBlock() {
  const u = S.update;
  const date = (iso) => iso ? new Date(iso + "T12:00:00").toLocaleDateString("fr-FR", { day: "numeric", month: "long",
    year: "numeric" }) : "";
  let title = "Mises à jour",
    text = "RegTweaker ne se connecte à Internet que si vous le demandez : la recherche interroge GitHub, sans rien envoyer sur votre PC.",
    actions = `<button class="btn secondary" data-action="update-check">${icon("i-refresh")}Rechercher une mise à jour</button>`,
    tone = "";
  if (u && u.checking) {
    title = "Recherche en cours…";
    text = "Interrogation de GitHub.";
    actions = `<span class="spin"></span>`;
  } else if (u && !u.ok) {
    title = "Recherche impossible";
    text = u.error;
    tone = " failed";
    actions = `<button class="btn secondary" data-action="update-check">${icon("i-refresh")}Réessayer</button>`;
  } else if (u && u.newer) {
    title = `La version ${u.latest} est disponible`;
    text = `Publiée le ${date(u.date)}. Vous utilisez la version ${S.app.version}. Téléchargez-la sur helloptimizer.fr : vos réglages et votre sauvegarde sont conservés.`;
    tone = " newer";
    actions = `<button class="btn primary" data-action="update-get">${icon("i-download")}Télécharger</button>
      ${u.release ? `<button class="btn ghost" data-action="update-notes">Nouveautés${icon("i-ext")}</button>` : ""}`;
  } else if (u && u.ok) {
    title = "Vous avez la dernière version";
    text = u.latest === S.app.version && u.date ? `RegTweaker ${S.app.version}, publiée le ${date(u.date)}.` :
      `RegTweaker ${S.app.version}. Dernière version publiée sur GitHub : ${u.latest}.`;
    actions = `<button class="btn ghost" data-action="update-check">${icon("i-refresh")}Vérifier à nouveau</button>`;
  }
  return `<div class="board-msg update${tone}"><div><h2>${esc(title)}</h2><p>${esc(nb(text))}</p></div><div class="actions">${actions}</div></div>`;
}

function pageAbout() {
  const a = S.app;
  const links = [
    ["Page de RegTweaker", "Téléchargement, empreintes SHA-256 et historique des versions.", a.download],
    ["Code source et versions publiées", "Sur GitHub, sous licence MIT : vérifiez ce que fait chaque réglage.", `https://github.com/${a.repo}/`],
    ["Assistance", "Une question, un souci après un réglage : écrivez-nous depuis le site.", "https://helloptimizer.fr/support"],
  ];
  return `<div class="page-head"><span class="plate">Plaque signalétique</span><h1>À propos de RegTweaker</h1>
      <p>Réglages Windows simples, sauvegardés et réversibles, par Hell Optimizer.</p></div>
    <section class="board about">
      <div class="about-id"><img src="logo.png" alt=""><dl>
        <div><dt>Version</dt><dd>${esc(a.version)}</dd></div>
        <div><dt>Système</dt><dd>${esc(S.windows)}</dd></div>
        <div><dt>Licence</dt><dd>MIT, code ouvert</dd></div>
        <div><dt>Prix</dt><dd>Gratuit, sans publicité</dd></div>
      </dl></div>
      ${updateBlock()}
    </section>
    <div class="section-title">Soutenir</div>
    <section class="support-card"><div class="support-mark">${icon("i-heart")}</div>
      <div class="support-text"><h2>RegTweaker est gratuit et le restera</h2>
        <p>${esc(nb("Pas de publicité, pas de version payante, aucune donnée collectée. RegTweaker est développé par une seule personne, comme les guides de helloptimizer.fr. S'il vous a fait gagner du temps, un don, même petit, aide à continuer."))}</p>
        <div class="actions"><button class="btn primary" data-action="support">${icon("i-heart")}Faire un don</button>
          <span class="support-ways">PayPal, carte bancaire ou soutien mensuel, sur helloptimizer.fr</span></div></div>
    </section>
    <div class="section-title">Liens</div>
    <div class="group">${links.map(([title, desc, url]) => `<button class="row clickable" data-uri="${esc(url)}">
      <div class="row-main"><div class="row-title">${esc(title)}</div><div class="row-desc">${esc(nb(desc))}</div></div>
      <div class="row-side">${icon("i-ext", "go")}</div></button>`).join("")}</div>`;
}

/* ================================================================ actions */
function onPageClick(ev) {
  const el = ev.target.closest(
    "[data-tweak],[data-startup],[data-clean],[data-go],[data-details],[data-adv],[data-action],[data-fix],[data-uri]," +
    "[data-overlay],[data-overlay-help],[data-papp],[data-pother],[data-popt]");
  if (!el || el.disabled) return;
  if (el.dataset.papp || el.dataset.pother) {
    const [set, id] = el.dataset.papp ? [S.pApps, el.dataset.papp] : [S.pOthers, el.dataset.pother];
    set.has(id) ? set.delete(id) : set.add(id);
    savePartiePrefs();
    return render();
  }
  if (el.dataset.popt) {
    S.pOpts[el.dataset.popt] = !S.pOpts[el.dataset.popt];
    savePartiePrefs();
    return render();
  }
  if (el.dataset.tweak) return toggleTweak(el.dataset.tweak);
  if (el.dataset.startup) return toggleStartup(el.dataset.startup);
  if (el.dataset.clean) {
    S.cleanSel.has(el.dataset.clean) ? S.cleanSel.delete(el.dataset.clean) : S.cleanSel.add(el.dataset.clean);
    S.cleanResult = null;
    return render();
  }
  if (el.dataset.fix) return fixBilan([el.dataset.fix]);
  if (el.dataset.uri) return api().open_uri(el.dataset.uri);
  if (el.dataset.overlay) return api().open_overlay(el.dataset.overlay);
  if (el.dataset.overlayHelp) return api().open_overlay_help(el.dataset.overlayHelp);
  if (el.dataset.open) { S.openDetails.add(el.dataset.open);
    const cat = S.cats.find((c) => c.id === el.dataset.go);
    if (cat && S.byId[el.dataset.open]?.advanced) S.openAdvanced.add(cat.id); }
  if (el.dataset.go) return go(el.dataset.go);
  if (el.dataset.details) {
    const id = el.dataset.details;
    S.openDetails.has(id) ? S.openDetails.delete(id) : S.openDetails.add(id);
    return render();
  }
  if (el.dataset.adv) {
    const id = el.dataset.adv;
    S.openAdvanced.has(id) ? S.openAdvanced.delete(id) : S.openAdvanced.add(id);
    return render();
  }
  const actions = {
    recommended: applyRecommended,
    "rec-list": showRecommended,
    elevate,
    reboot: askReboot,
    logoff: askLogoff,
    dismiss: () => { S.dismissed = `${S.pending.reboot}:${S.pending.session}`;
      render(); },
    export: exportBackup,
    "sel-export": exportSelection,
    "sel-import": importSelection,
    "report-copy": copyReport,
    "report-save": saveReport,
    "update-check": checkUpdate,
    "update-get": () => api().open_uri(S.app.download),
    "update-notes": () => S.update && S.update.release && api().open_uri(S.update.release),
    support: () => api().open_support(),
    folder: () => api().open_folder("backup"),
    logs: () => api().open_folder("logs"),
    rp: toggleRestorePoint,
    legacy: undoLegacy,
    "undo-all": undoAll,
    "fix-all": () => fixBilan(S.bilan.filter((b) => b.state === "warn" && b.fix).map((b) => b.fix)),
    "bilan-refresh": () => { S.bilan = null;
      render();
      api().bilan(); },
    clean: runCleanup,
    "partie-start": partieStart,
    "partie-stop": partieStop,
    "partie-rescan": () => { S.pScan = null;
      render();
      api().partie_scan(); },
    rescan: () => { S.cleanScanning = true;
      S.cleanup = {};
      S.cleanResult = null;
      render();
      api().scan_cleanup(); },
  };
  const action = actions[el.dataset.action];
  if (action) action();
}

function fixBilan(ids) {
  if (!ids.length || !S.admin) return;
  api().fix(ids);
}

function toggleTweak(id) {
  const t = S.byId[id];
  if (!t || S.busy.has("t:" + id) || locked(t)) return;
  S.busy.add("t:" + id);
  delete S.errors[id];
  render();
  api().set_tweak(id, !isOn(t));
}

function toggleStartup(id) {
  const item = (S.startup || []).find((i) => i.id === id);
  if (!item || S.busy.has("s:" + id)) return;
  S.busy.add("s:" + id);
  render();
  api().set_startup(id, !item.enabled);
}

function recommendedTodo() {
  return S.tweaks.filter((t) => t.recommended && !isOn(t) && !locked(t));
}

function recommendedList() {
  return `<ul>${recommendedTodo().map((t) => `<li>${esc(nb(t.name))}</li>`).join("")}</ul>`;
}

async function showRecommended() {
  const choice = await modal({
    icon: "i-spark",
    title: "Réglages recommandés",
    body: `<p>Ces réglages conviennent à tous les PC, portables compris :</p>${recommendedList()}`,
    actions: [
      ["close", "Fermer", "ghost"],
      ["ok", "Tout activer", "primary"]
    ]
  });
  if (choice === "ok") api().apply_recommended();
}

async function applyRecommended() {
  const todo = recommendedTodo();
  if (!todo.length) return;
  const later = todo.filter((t) => t.restart).length;
  const choice = await modal({
    icon: "i-spark",
    title: `Activer ${todo.length} réglage${plural(todo.length)} ?`,
    body: `${recommendedList()}<p style="margin-top:12px">Les valeurs d'origine sont sauvegardées avant toute modification.
      ${later ? `${later} réglage${plural(later)} prendr${later > 1 ? "ont" : "a"} effet après reconnexion.` : ""}</p>`,
    actions: [
      ["cancel", "Annuler", "ghost"],
      ["ok", "Activer", "primary"]
    ]
  });
  if (choice === "ok") api().apply_recommended();
}

async function askReboot() {
  const choice = await modal({
    icon: "i-restart",
    color: "var(--amber)",
    title: "Redémarrer maintenant ?",
    body: "<p>Enregistrez votre travail : le PC redémarrera dans 10 secondes.</p>",
    actions: [
      ["cancel", "Annuler", "ghost"],
      ["ok", "Redémarrer", "primary"]
    ]
  });
  if (choice === "ok") api().reboot();
}

async function askLogoff() {
  const choice = await modal({
    icon: "i-logout",
    color: "var(--amber)",
    title: "Se déconnecter maintenant ?",
    body: "<p>Enregistrez votre travail : toutes les applications seront fermées.</p>",
    actions: [
      ["cancel", "Annuler", "ghost"],
      ["ok", "Se déconnecter", "primary"]
    ]
  });
  if (choice === "ok") api().logoff();
}

async function undoAll() {
  const choice = await modal({
    icon: "i-undo",
    color: "var(--red)",
    title: "Annuler toutes les modifications ?",
    body: `<p>Toutes les valeurs sauvegardées (${S.backup ? S.backup.captured : 0}) seront rétablies, y compris les applications au démarrage. Un redémarrage peut être nécessaire.</p>`,
    actions: [
      ["cancel", "Garder mes réglages", "ghost"],
      ["ok", "Tout annuler", "primary"]
    ]
  });
  if (choice === "ok") api().undo_all();
}

async function undoLegacy() {
  const choice = await modal({
    icon: "i-undo",
    title: "Annuler les anciens réglages ?",
    body: "<p>Ces valeurs écrites par une version précédente de RegTweaker reviendront à leur état d'origine.</p>",
    actions: [
      ["cancel", "Annuler", "ghost"],
      ["ok", "Rétablir", "primary"]
    ]
  });
  if (choice === "ok") api().undo_legacy();
}

async function toggleRestorePoint() {
  S.restorePoint = await api().set_restore_point(!S.restorePoint.enabled);
  render();
}

async function runCleanup() {
  const ids = [...S.cleanSel];
  if (!ids.length) return;
  if (ids.includes("recycle_bin")) {
    const choice = await modal({
      icon: "i-warning",
      color: "var(--amber)",
      title: "Vider la corbeille ?",
      body: "<p>Les fichiers de la corbeille seront supprimés définitivement.</p>",
      actions: [
        ["cancel", "Annuler", "ghost"],
        ["ok", "Nettoyer", "primary"]
      ]
    });
    if (choice !== "ok") return;
  }
  S.cleanResult = null;
  api().clean(ids);
}

async function exportBackup() {
  const res = await api().export_backup();
  if (res.ok) toast(
    `Sauvegarde exportée (${res.count} valeurs). Double-cliquez sur le fichier pour tout restaurer, même sans RegTweaker.`
    );
  else if (!res.cancelled) toast(res.error, "error");
}

/* ---------------------------------------------------------------- réglages dans un fichier, rapport */
async function exportSelection() {
  const res = await api().export_selection();
  if (res.ok) toast(`${res.count} réglage${plural(res.count)} exporté${plural(res.count)}. Gardez le fichier pour votre prochaine installation de Windows.`);
  else if (!res.cancelled) toast(res.error, "error");
}

async function importSelection() {
  const res = await api().import_selection();
  if (!res.ok) {
    if (!res.cancelled) toast(res.error, "error");
    return;
  }
  const todo = res.todo.map((id) => S.byId[id]).filter(Boolean);
  const basic = todo.filter((t) => !t.advanced);
  const advanced = todo.filter((t) => t.advanced);
  const notes = [];
  if (res.already) notes.push(`${res.already} déjà en marche`);
  if (res.locked.length) notes.push(`${res.locked.length} demande${plural(res.locked.length, "nt")} les droits administrateur`);
  if (res.unknown) notes.push(`${res.unknown} inconnu${plural(res.unknown)} de cette version`);
  const noteLine = notes.length ? `<p class="modal-note">Laissés de côté : ${esc(notes.join(" · "))}.</p>` : "";
  if (!todo.length) {
    await modal({ icon: "i-check", title: "Rien à activer",
      body: `<p>Les réglages de « ${esc(res.file)} » sont déjà en marche sur ce PC.</p>${noteLine}`,
      actions: [["ok", "Fermer", "primary"]] });
    return;
  }
  const list = (items) => `<ul>${items.map((t) => `<li>${esc(nb(t.name))}</li>`).join("")}</ul>`;
  const adv = advanced.length ? `<label class="opt-check"><input type="checkbox" id="importAdvanced">
      <span>Activer aussi ${advanced.length > 1 ? `les ${advanced.length} réglages avancés` : "le réglage avancé"} :
      ${esc(advanced.map((t) => nb(t.name)).join(", "))}. Lisez leur description avant de les activer.</span></label>` : "";
  const choice = await modal({
    icon: "i-upload",
    title: basic.length ? `Activer ${basic.length} réglage${plural(basic.length)} ?` : "Réglages avancés",
    body: `<p>Lu dans « ${esc(res.file)} » :</p>${basic.length ? list(basic) : ""}${adv}${noteLine}
      <p class="modal-note">Les valeurs d'origine sont sauvegardées avant toute modification.</p>`,
    actions: [["cancel", "Annuler", "ghost"], ["ok", "Activer", "primary"]]
  });
  if (choice !== "ok") return;
  const ids = basic.concat($("#importAdvanced")?.checked ? advanced : []).map((t) => t.id);
  if (ids.length) api().apply_selection(ids);
}

async function copyReport() {
  const res = await api().copy_report();
  if (res.ok) toast("Rapport copié : collez-le avec Ctrl+V dans votre message.");
  else toast(res.error, "error");
}

async function saveReport() {
  const res = await api().save_report();
  if (res.ok) toast("Rapport enregistré.");
  else if (!res.cancelled) toast(res.error, "error");
}

async function checkUpdate() {
  S.update = { checking: true };
  render();
  S.update = await api().check_update();
  render();
}

async function elevate() {
  const res = await api().relaunch_admin();
  if (!res.ok) toast(res.error, "error");
}

/* ================================================================ opérations longues, résultats */
function onJob(e) {
  const overlay = $("#overlay");
  if (e.state === "start" || e.state === "label") {
    overlay.classList.remove("hidden");
    $("#overlayLabel").textContent = e.label;
    $("#overlayDetail").textContent = e.detail || "";
    if (e.state === "start") { $("#overlayBar").style.width = "0";
      $("#overlayStep").textContent = ""; }
  } else if (e.state === "progress") {
    $("#overlayBar").style.width = Math.round((100 * e.value) / Math.max(1, e.total)) + "%";
    $("#overlayStep").textContent = e.text || "";
  } else if (e.state === "end") {
    overlay.classList.add("hidden");
  }
}

function onResult(e) {
  onPartieResult(e);
  if (e.action === "recommended") {
    if (e.ok) toast(`${e.ok} réglage${plural(e.ok)} activé${plural(e.ok)}.`);
    if (e.failed) toast(
      `${e.failed} réglage${plural(e.failed)} n'${e.failed > 1 ? "ont" : "a"} pas pu être activé${plural(e.failed)} : voir Sauvegarde › Historique.`,
      "error");
  } else if (e.action === "import") {
    if (e.ok) toast(`${e.ok} réglage${plural(e.ok)} importé${plural(e.ok)} et activé${plural(e.ok)}.`);
    if (e.failed) toast(
      `${e.failed} réglage${plural(e.failed)} n'${e.failed > 1 ? "ont" : "a"} pas pu être activé${plural(e.failed)} : voir Sauvegarde › Historique.`,
      "error");
  } else if (e.action === "undo_all") {
    toast(`Modifications annulées : ${e.ok} valeur${plural(e.ok)} rétablie${plural(e.ok)}.`);
    if (e.failed) toast(
      `${e.failed} valeur${plural(e.failed)} n'${e.failed > 1 ? "ont" : "a"} pas pu être rétablie${plural(e.failed)}.`,
      "error");
  } else if (e.action === "undo_legacy") {
    toast(`${e.ok} ancienne${plural(e.ok)} valeur${plural(e.ok)} rétablie${plural(e.ok)}.`);
  } else if (e.action === "cleanup") {
    S.cleanResult = `${e.freedText} libérés` + (e.skipped ?
      ` (${e.skipped} fichier${plural(e.skipped)} en cours d'utilisation conservé${plural(e.skipped)})` : "");
    S.cleanScanning = true;
    S.cleanup = {};
    toast(S.cleanResult);
  }
  render();
}

function formatSize(bytes) {
  if (bytes == null) return "…";
  const units = ["octets", "Ko", "Mo", "Go", "To"];
  let size = bytes,
    unit = 0;
  while (size >= 1024 && unit < units.length - 1) { size /= 1024;
    unit++; }
  // chiffres groupés à la française : « 1 006,1 Mo »
  const text = size.toLocaleString("fr-FR", { minimumFractionDigits: 1, maximumFractionDigits: 1 });
  return unit === 0 ? `${size} octets` : `${text} ${units[unit]}`;
}

/* ================================================================ fenêtres et notifications */
function modal({ icon: ic = "i-info", color, title, body, actions }) {
  return new Promise((resolve) => {
    const wrap = $("#modal");
    $("#modalIcon").innerHTML = icon(ic);
    $("#modalIcon").style.setProperty("--c", color || "var(--accent-text)");
    $("#modalTitle").textContent = nb(title);
    $("#modalBody").innerHTML = body;
    $("#modalActions").innerHTML = actions.map(([id, label, kind]) =>
      `<button class="btn ${kind}" data-id="${id}">${esc(label)}</button>`).join("");
    wrap.classList.remove("hidden");
    const close = (id) => {
      wrap.classList.add("hidden");
      document.removeEventListener("keydown", onKey);
      resolve(id);
    };
    const onKey = (ev) => {
      if (ev.key === "Escape") close("cancel");
      if (ev.key === "Enter") close(actions[actions.length - 1][0]);
    };
    document.addEventListener("keydown", onKey);
    $("#modalActions").querySelectorAll("button").forEach((b) => (b.onclick = () => close(b.dataset.id)));
    wrap.onclick = (ev) => { if (ev.target === wrap) close("cancel"); };
    $("#modalActions button:last-child").focus();
  });
}

function toast(text, kind = "ok") {
  const el = document.createElement("div");
  el.className = "toast";
  el.style.setProperty("--c", kind === "error" ? "var(--red)" : kind === "info" ? "var(--blue)" : "var(--green)");
  el.innerHTML = `${icon(kind === "error" ? "i-warning" : "i-check")}<div>${esc(nb(text))}</div>`;
  $("#toasts").appendChild(el);
  setTimeout(() => { el.classList.add("out");
    setTimeout(() => el.remove(), 320); }, kind === "error" ? 6500 : 4000);
}

/* ================================================================ priorité au jeu
   Avant une partie : fermer ce qui ne sert pas au jeu, mettre en pause l'arrière-plan, puis tout rétablir.
   Le moteur (rtcore/partie.py) fait le travail ; cette page choisit, lance, suit et affiche le bilan. */
const fmtPct = (n) => (n == null ? "—" : `${Number(n).toFixed(1).replace(".", ",")} %`);

function partieInit(p) {
  S.partie = p;
  const prefs = p.prefs || {};
  const saved = prefs.apps || {};
  S.pApps = new Set(p.apps.filter((a) => (a.id in saved ? saved[a.id] : a.default)).map((a) => a.id));
  S.pOthers = new Set(prefs.others || []);
  S.pOpts = { ...(prefs.options || {}) };
  $("#jeuLaunch").onclick = () => go("jeu");
  setInterval(tickChrono, 1000);
  api().partie_scan();
}

function elapsed() {
  const s = S.partie && S.partie.session;
  return s && s.started ? Math.max(0, Date.now() / 1000 - s.started) : 0;
}

function chrono() {
  const t = Math.floor(elapsed());
  const h = Math.floor(t / 3600), m = Math.floor((t % 3600) / 60), s = t % 60;
  const two = (n) => String(n).padStart(2, "0");
  return h ? `${h}:${two(m)}:${two(s)}` : `${two(m)}:${two(s)}`;
}

function tickChrono() {
  if (!S.partie || S.partie.state !== "active") return;
  document.querySelectorAll("[data-chrono]").forEach((el) => (el.textContent = chrono()));
  const sub = $("#jeuLaunchSub");
  if (sub) sub.textContent = `En cours · ${chrono()}`;
}

/* le bouton du menu : toujours à part, en couleur pleine, avec son état */
function renderLaunch() {
  const b = $("#jeuLaunch");
  if (!b || !S.partie) return;
  const st = S.partie.state;
  b.dataset.state = st;
  b.classList.toggle("current", S.page === "jeu");
  b.querySelector("b").textContent = S.partie.name;
  $("#jeuLaunchSub").textContent = st === "active" ? `En cours · ${chrono()}` : st === "interrupted" ?
    "À rétablir" : S.partie.subtitle;
}

function appName(id) {
  const a = S.partie.apps.find((x) => x.id === id);
  return a ? a.name : id;
}

/* ce qui sera fermé, d'après le dernier relevé et les cases cochées */
function jeuPlan() {
  const scan = S.pScan;
  const list = [];
  if (scan) {
    for (const a of scan.apps) if (a.running && !a.protected && S.pApps.has(a.id)) list.push([appName(a.id), a.memory]);
    for (const o of scan.others) if (S.pOthers.has(o.name)) list.push([o.title || o.name, o.memory]);
  }
  return { count: list.length, memory: list.reduce((sum, x) => sum + (x[1] || 0), 0), names: list.map((x) => x[0]) };
}

function partieChoices() {
  return {
    apps: Object.fromEntries(S.partie.apps.map((a) => [a.id, S.pApps.has(a.id)])),
    others: [...S.pOthers],
    options: { ...S.pOpts },
  };
}

function savePartiePrefs() {
  clearTimeout(S.pTimer);
  S.pTimer = setTimeout(() => api().partie_prefs(partieChoices()), 400);
}

function pageJeu() {
  const p = S.partie;
  const head = `<div class="page-head"><span class="plate">Avant la partie</span><h1>${esc(p.name)}</h1>
    <p>${esc(nb("Ferme ce qui ne sert pas au jeu, met en pause ce qui travaille en arrière-plan et donne la priorité au jeu au premier plan. À la fin, tout revient comme avant."))}</p></div>`;
  if (p.state === "active") return head + jeuActive();
  if (p.state === "interrupted") return head + jeuInterrupted();
  return head + jeuIdle();
}

function gauge(label, value, note) {
  return `<div class="gauge"><span>${esc(label)}</span><b>${esc(value)}</b><small>${esc(nb(note))}</small></div>`;
}

function jeuRow(kind, id, name, desc, memory, checked, disabled, badge = "") {
  return `<div class="row${disabled ? "" : " clickable"}" ${disabled ? "" : `data-${kind}="${esc(id)}"`}>
    <button class="check${checked && !disabled ? " on" : ""}" ${disabled ? "disabled" : ""} tabindex="-1" aria-label="${esc(name)}">${icon("i-check")}</button>
    <div class="row-main"><div class="row-title">${esc(name)}${badge}</div>${desc ? `<div class="row-desc">${esc(nb(desc))}</div>` : ""}</div>
    <div class="row-side"><span class="size">${memory ? formatSize(memory) : ""}</span></div></div>`;
}

function jeuOption(o) {
  const on = !!S.pOpts[o.id] && !o.locked;
  return `<div class="item"><div class="row"><div class="row-main"><div class="row-title">${esc(nb(o.name))}</div>
      <div class="row-desc">${esc(nb(o.text))}</div></div>
    <div class="row-side">${o.locked ? `<span class="lock" title="Droits administrateur requis">${icon("i-lock")}</span>` : ""}
      <button class="switch${on ? " on" : ""}" role="switch" aria-checked="${on}" aria-label="${esc(o.name)}" data-popt="${o.id}"
        ${o.locked ? "disabled" : ""} title="${o.locked ? "Droits administrateur requis" : on ? "Désactiver" : "Activer"}"><i></i><span>I</span><span>O</span></button></div></div></div>`;
}

function jeuIdle() {
  const scan = S.pScan;
  const last = S.partie.last ? jeuLast(S.partie.last) : "";
  if (!scan) return last + `<div class="group"><div class="empty"><span class="spin"></span>Relevé des applications ouvertes…</div></div>`;
  const plan = jeuPlan();
  const games = scan.games || [];
  const hero = `<section class="jeu-hero"><div class="jeu-hero-main">
      <div class="jeu-kicker">${icon("i-target")}Prêt pour la partie</div>
      <h2>${plan.count ? `${plan.count} application${plural(plan.count)} à fermer` : "Rien à fermer pour l'instant"}</h2>
      <p>${plan.count ? esc(nb(`${formatSize(plan.memory)} de mémoire utilisée en ce moment par ${plan.names.join(", ")}.`)) :
        esc(nb("Cochez ci-dessous ce qui doit être fermé. Les pauses et réglages de la partie s'appliquent quand même."))}</p>
      <div class="actions"><button class="btn primary big" data-action="partie-start">${icon("i-target")}Démarrer la priorité au jeu</button>
        <button class="btn ghost" data-action="partie-rescan">${icon("i-refresh")}Relever à nouveau</button></div>
      <p class="jeu-hint">${esc(nb("Lancez le jeu avant ou après : RegTweaker le repère quand il passe au premier plan."))}</p></div>
    <div class="jeu-gauges">
      ${gauge("Mémoire disponible", formatSize(scan.memory && scan.memory.avail), `sur ${formatSize(scan.memory && scan.memory.total)}, mesurée à l'instant`)}
      ${gauge("Processus ouverts", String(scan.processes), "dans votre session Windows")}
      ${gauge("Jeu détecté", games.length ? games.map((g) => g.name).join(", ") : "Aucun", games.length ? "protégé : jamais fermé" : "repéré au premier plan pendant la partie")}
    </div></section>`;
  const running = new Map(scan.apps.map((a) => [a.id, a]));
  const elsewhere = [];
  let lists = "";
  for (const g of S.partie.groups.filter((x) => x.id !== "autres")) {
    const apps = S.partie.apps.filter((a) => a.group === g.id);
    const open = apps.filter((a) => running.get(a.id) && running.get(a.id).running);
    apps.filter((a) => !open.includes(a)).forEach((a) => elsewhere.push(a.name));
    if (!open.length) continue;
    lists += `<div class="section-title">${esc(g.name)}</div><p class="jeu-group-text">${esc(nb(g.text))}</p>
      <div class="group">${open.map((a) => {
        const r = running.get(a.id);
        return jeuRow("papp", a.id, a.name, "", r.memory, S.pApps.has(a.id), r.protected,
          r.protected ? `<span class="pill">Conservé : le jeu en dépend</span>` : "");
      }).join("")}</div>`;
  }
  if (scan.others.length) {
    const g = S.partie.groups.find((x) => x.id === "autres");
    lists += `<div class="section-title">${esc(g.name)}</div><p class="jeu-group-text">${esc(nb(g.text))}</p>
      <div class="group">${scan.others.map((o) => jeuRow("pother", o.name, o.title || o.name, o.title ? o.name : "", o.memory,
        S.pOthers.has(o.name), false)).join("")}</div>`;
  }
  if (!lists) lists = `<div class="group"><div class="empty">${icon("i-check")}Aucune application de la liste n'est ouverte.</div></div>`;
  const known = elsewhere.length ? `<p class="hint">${esc(nb(`Également prises en charge quand elles sont ouvertes : ${elsewhere.join(", ")}.`))}</p>` : "";
  const options = `<div class="section-title">Pendant la partie</div><div class="group">${S.partie.options.map(jeuOption).join("")}</div>`;
  return last + hero + `<div class="jeu-first"></div>` + lists + known + options +
    `<p class="hint">${esc(nb("Jamais fermés, même cochés : Windows, la sécurité, les anti-triche, les pilotes, RegTweaker, le jeu et le lanceur dont il dépend. Chaque changement est noté avant d'être fait : si le PC s'éteint pendant la partie, RegTweaker propose de tout rétablir au lancement suivant."))}</p>`;
}

function stat(label, value, note, live = "") {
  return `<div class="stat"><span>${esc(label)}</span><b ${live ? `data-live="${live}"` : ""}>${esc(value)}</b><small>${esc(nb(note))}</small></div>`;
}

function jeuActive() {
  const s = S.partie.session || { closed: [], kept: [], games: [], paused: [], notes: [] };
  const m = s.measures || {};
  const live = S.pLive || {};
  const game = live.game || (s.games.length ? s.games[s.games.length - 1].name : null);
  const prio = live.gamePriority || (s.games.length ? s.games[s.games.length - 1].priority : null);
  const freed = m.memoryFreed;
  const before = m.before || {}, after = m.after || {};
  const lines = [];
  if (s.closed.length) lines.push(["Fermées", s.closed.map((c) => `${c.name} (${formatSize(c.memory)})`).join(", ")]);
  if (s.paused.length) lines.push(["En pause", s.paused.join(", ")]);
  if (s.power) lines.push(["Alimentation", `« ${s.power} »`]);
  if (s.kept.length) lines.push(["Laissées ouvertes", s.kept.map((k) => `${k.name} : ${k.reason}`).join(" ; ")]);
  s.notes.forEach((n) => lines.push(["Note", n]));
  return `<section class="jeu-live">
      <div class="jeu-live-head"><span class="jeu-dot"></span><span>En cours</span><b data-chrono>${chrono()}</b></div>
      <div class="jeu-live-game">${icon("i-target")}<div>${game ?
        `<b>${esc(game)}</b><span>${esc(nb(prio === "Haute" ? "Jeu au premier plan, en priorité « Haute »." : prio === "refusée" ?
          "Jeu au premier plan. Priorité inchangée : le jeu ou son anti-triche refuse." : "Jeu au premier plan."))}</span>` :
        `<b>En attente du jeu</b><span>${esc(nb("Lancez-le : RegTweaker le repère quand il passe au premier plan."))}</span>`}</div></div>
      <div class="jeu-stats">
        ${stat("Mémoire libérée", freed == null ? "—" : `${freed >= 0 ? "+" : "−"}${formatSize(Math.abs(freed))}`,
          `mémoire disponible : ${formatSize(before.avail)} avant, ${formatSize(after.avail)} après`)}
        ${stat("Processeur libéré", fmtPct(m.cpuFreed), "part utilisée par les applications fermées, mesurée sur une seconde")}
        ${stat("Applications fermées", String(s.closed.length), s.closed.length ? "rouvertes à la fin" : "aucune n'était ouverte")}
        ${stat("Relances refermées", String(live.guard != null ? live.guard : s.guard || 0), "applications d'arrière-plan revenues", "guard")}
      </div>
      <div class="jeu-now">En direct : mémoire disponible <b data-live="avail">${live.avail ? formatSize(live.avail) : "…"}</b>
        · processeur <b data-live="cpu">${live.cpu != null ? fmtPct(live.cpu) : "…"}</b>
        · <b data-live="processes">${live.processes || "…"}</b> processus</div>
      <div class="actions"><button class="btn primary big" data-action="partie-stop">${icon("i-undo")}Terminer et tout rétablir</button></div>
    </section>
    ${lines.length ? `<div class="group jeu-done">${lines.map(([k, v]) => `<div class="row"><div class="row-main"><div class="row-title">${esc(k)}</div><div class="row-desc">${esc(nb(v))}</div></div></div>`).join("")}</div>` : ""}`;
}

function jeuInterrupted() {
  const s = S.partie.session || { closed: [], paused: [] };
  const items = [];
  if (s.paused.length) items.push(`En pause : ${s.paused.join(", ")}`);
  if (s.power) items.push(`Mode d'alimentation : « ${s.power} »`);
  if (s.closed.length) items.push(`Fermées : ${s.closed.map((c) => c.name).join(", ")}`);
  return `<section class="jeu-live warn"><div class="jeu-live-head"><span class="jeu-dot"></span><span>Non terminée</span></div>
    <h2>La dernière partie n'a pas été terminée</h2>
    <p>${esc(nb("RegTweaker a été fermé, ou le PC s'est éteint, avant la fin. Voici ce qui reste à rétablir :"))}</p>
    <ul class="jeu-list">${items.map((i) => `<li>${esc(nb(i))}</li>`).join("") || "<li>Rien de plus que le journal.</li>"}</ul>
    <div class="actions"><button class="btn primary big" data-action="partie-stop">${icon("i-undo")}Tout rétablir</button></div></section>`;
}

function jeuLast(l) {
  const parts = [`${l.closed} application${plural(l.closed)} fermée${plural(l.closed)}`];
  if (l.reopened) parts.push(`${l.reopened} rouverte${plural(l.reopened)}`);
  if (l.memoryFreed != null) parts.push(`${l.memoryFreed >= 0 ? "+" : "−"}${formatSize(Math.abs(l.memoryFreed))} de mémoire disponible au départ`);
  if (l.guard) parts.push(`${l.guard} relance${plural(l.guard)} refermée${plural(l.guard)}`);
  const problems = l.problems && l.problems.length ? `<div class="row-desc error">${esc(nb(l.problems.join(" ; ")))}</div>` : "";
  return `<div class="result jeu-last">${icon(problems ? "i-warning" : "i-check")}<div><b>${esc(nb(`Dernière partie : ${l.durationText}${l.auto ? ", terminée avec le jeu" : ""}`))}</b>
    <div class="row-desc">${esc(nb(parts.join(" · ") + "."))} ${esc(nb(l.restored && l.restored.length ? `Rétabli : ${l.restored.join(", ")}.` : ""))}</div>${problems}</div></div>`;
}

/* bandeau sur les autres pages pendant une partie, ou quand une partie n'a pas été terminée */
function partieBanner() {
  const p = S.partie;
  if (!p || S.page === "jeu") return "";
  if (p.state === "active") {
    return `<div class="banner jeu">${icon("i-target")}<div class="text"><b>${esc(p.name)} en cours</b>
      <span>Depuis <span data-chrono>${chrono()}</span>. Les applications fermées seront rouvertes à la fin.</span></div>
      <div class="actions"><button class="btn small ghost" data-go="jeu">Voir</button><button class="btn small primary" data-action="partie-stop">Terminer</button></div></div>`;
  }
  if (p.state === "interrupted") {
    return `<div class="banner warn">${icon("i-warning")}<div class="text"><b>La dernière partie n'a pas été terminée</b>
      <span>${esc(nb("Des réglages de la priorité au jeu restent à rétablir."))}</span></div>
      <div class="actions"><button class="btn small primary" data-action="partie-stop">Tout rétablir</button></div></div>`;
  }
  return "";
}

/* accueil : la carte d'entrée, au-dessus des mesures */
function jeuCard() {
  const p = S.partie;
  if (!p) return "";
  let text, cta;
  if (p.state === "active") {
    text = `En cours depuis <span data-chrono>${chrono()}</span>.`;
    cta = "Voir la partie";
  } else if (p.state === "interrupted") {
    text = esc(nb("La dernière partie n'a pas été terminée : des réglages restent à rétablir."));
    cta = "Rétablir";
  } else {
    const plan = jeuPlan();
    text = !S.pScan ? "Relevé des applications ouvertes…" : esc(nb(plan.count ?
      `${plan.count} application${plural(plan.count)} ouverte${plural(plan.count)} à fermer avant de jouer (${formatSize(plan.memory)} en mémoire). Tout est rétabli à la fin.` :
      "Rien d'inutile n'est ouvert. Les pauses et réglages de la partie restent disponibles."));
    cta = "Préparer la partie";
  }
  return `<section class="jeu-card" data-state="${p.state}"><div class="jeu-card-icon">${icon("i-target")}</div>
    <div class="jeu-card-text"><b>${esc(p.name)}</b><span>${text}</span></div>
    <button class="btn primary" data-go="jeu">${cta}${icon("i-chevron")}</button></section>`;
}

async function partieStart() {
  const plan = jeuPlan();
  const opts = S.partie.options.filter((o) => S.pOpts[o.id] && !o.locked && ["updates", "search", "power", "priority"].includes(o.id));
  const body = `<p>${plan.count ? `RegTweaker va fermer : <b>${esc(plan.names.join(", "))}</b>.` : "Aucune application ne sera fermée."}</p>
    ${opts.length ? `<p>${esc(nb(opts.map((o) => o.name).join(" · ")))}</p>` : ""}
    <p class="modal-note">${esc(nb("Une fenêtre qui demande d'enregistrer un document reste ouverte. Tout est rétabli à la fin de la partie."))}</p>`;
  const choice = await modal({ icon: "i-target", title: "Démarrer la priorité au jeu ?", body,
    actions: [["cancel", "Annuler", "ghost"], ["ok", "Démarrer", "primary"]] });
  if (choice !== "ok") return;
  api().partie_start(partieChoices());
}

async function partieStop() {
  api().partie_stop();
}

function onPartieEvent(e) {
  if (e.kind === "partie_scan") {
    S.pScan = e;
    render();
  } else if (e.kind === "partie_live") {
    const gameChanged = !S.pLive || S.pLive.game !== e.game || S.pLive.gamePriority !== e.gamePriority;
    S.pLive = e;
    if (gameChanged && S.page === "jeu") return render();
    const set = (k, v) => document.querySelectorAll(`[data-live="${k}"]`).forEach((el) => (el.textContent = v));
    set("avail", formatSize(e.avail));
    set("cpu", fmtPct(e.cpu));
    set("processes", String(e.processes));
    set("guard", String(e.guard));
  } else if (e.kind === "partie_state") {
    const { kind, ...state } = e;
    S.partie = state;
    if (state.state !== "active") {
      S.pLive = null;
      if (state.state === "idle") api().partie_scan();
    }
    render();
  }
}

function onPartieResult(e) {
  if (e.action === "partie_start") {
    if (e.ok) {
      const n = e.session ? e.session.closed.length : 0;
      toast(`Priorité au jeu démarrée : ${n} application${plural(n)} fermée${plural(n)}.`);
    } else toast(e.error || "La priorité au jeu n'a pas pu démarrer.", "error");
  } else if (e.action === "partie_stop" && e.summary) {
    const s = e.summary;
    if (s.problems.length) toast(`Partie terminée après ${s.durationText} : ${s.problems.length} point${plural(s.problems.length)} à vérifier.`, "error");
    else toast(`Partie terminée après ${s.durationText} : tout est rétabli.`);
  }
}
