/* RegTweaker — logique de l'interface. Toutes les actions passent par window.pywebview.api (moteur Python). */
"use strict";

const $ = (s, root = document) => root.querySelector(s);
const api = () => window.pywebview.api;
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) =>
({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" } [c]));
const nb = (s) => String(s ?? "").replace(/ ([:;!?»])/g, " $1").replace(/« /g, "« ");
const plural = (n, s = "s") => (n > 1 ? s : "");
const regKey = (key) => esc(key).replace(/\\/g, "\\<wbr>"); // une clé se coupe après une barre, pas au milieu d'un mot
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
  pending: { explorer: [], session: [], reboot: [] },
  dismissed: "",
  backup: null,
  restorePoint: { enabled: true },
  startup: null,
  cleanupItems: [],
  cleanup: {},
  cleanSel: new Set(),
  cleanScanning: true,
  cleanResult: null,
  log: [],
  lastSeq: 0,
  actions: [], // historique gardé d'un lancement à l'autre
  openActions: new Set(),
  details: {}, // valeurs d'un réglage, lues quand on les demande
  repair: null,
  ignored: new Set(),
  otherUser: null,
  managed: false,
  news: false,
  previousWindows: false,
  profils: { pcs: [], envies: [] },
  pc: "",
  envies: new Set(),
  picked: null, // réglages proposés par le choix guidé
  pickedOff: new Set(),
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
  query: "",
  filter: "all",
  suivi: null,
  grown: false,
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
  S.log = st.log || [];
  S.lastSeq = S.log.reduce((m, e) => Math.max(m, e.seq || 0), 0);
  S.actions = st.historique || [];
  S.repair = st.repair;
  S.ignored = new Set(st.ignored || []);
  S.otherUser = st.otherUser;
  S.managed = st.managed;
  S.previousWindows = st.previousWindows;
  S.profils = st.profils;
  S.news = st.returning && st.seenVersion !== st.app.version;
  if (!st.returning) api().seen_version(); // première installation : rien de « nouveau » à annoncer
  S.cleanupItems = st.cleanupItems;
  S.cleanupItems.forEach((i) => i.default && !i.locked && S.cleanSel.add(i.id));
  S.app = st.app;
  S.windows = `${st.windows}, build ${st.build}`;
  S.suivi = st.suivi;
  document.title = `${st.app.name} ${st.app.version}`;
  $("#brandSub").textContent = `Version ${st.app.version}`;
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
  $("#page").addEventListener("pointerover", showLeaf);
  $("#page").addEventListener("focusin", showLeaf);
  $("#q").addEventListener("input", (ev) => search(ev.target.value));
  document.addEventListener("keydown", onShortcut);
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
      delete S.details[e.id];
      if (S.openDetails.has(e.id)) loadDetails(e.id);
      if (!e.error && !e.quiet && e.action) undoToast(S.byId[e.id].name, e.on, e.action);
      if (e.error) {
        S.errors[e.id] = e.error;
        if (!e.quiet) toast(`${S.byId[e.id].name} : ${e.error}`, "error");
      } else delete S.errors[e.id];
      render();
      break;
    case "pending":
      S.pending = { explorer: e.explorer, session: e.session, reboot: e.reboot };
      render();
      break;
    case "historique":
      S.actions = e.items;
      render();
      break;
    case "repair": {
      const { kind, ...repair } = e;
      S.repair = repair;
      refreshBilan();
      render();
      break;
    }
    case "theme":
      document.documentElement.dataset.theme = e.theme;
      break;
    case "backup":
      S.backup = e;
      render();
      break;
    case "suivi": {
      const { kind, ...suivi } = e;
      S.suivi = suivi;
      render();
      break;
    }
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
      S.log.push(e);
      if (S.log.length > 300) S.log.shift();
      if (S.page === "history") render();
      break;
    case "toast":
      toast(e.text, e.level);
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
  S.filter = "all";
  if (S.query) search("");
  const el = $("#page");
  el.style.animation = "none";
  el.offsetHeight; // relance l'animation d'apparition
  el.style.animation = "";
  $("#content").scrollTop = 0;
  if (page === "jeu" && S.partie && S.partie.state === "idle") api().partie_scan();
  render();
}

/* l'écran est réécrit à chaque événement : l'élément qui avait le focus le retrouve, la navigation au clavier continue */
function keepFocus(update) {
  const el = document.activeElement;
  const attr = el && el !== document.body && el.id !== "q" &&
    [...el.attributes].find((a) => a.name.startsWith("data-") && a.value);
  const twins = attr ? `[${attr.name}="${CSS.escape(attr.value)}"]` : null;
  const index = twins ? [...document.querySelectorAll(twins)].indexOf(el) : -1;
  update();
  if (index >= 0 && !el.isConnected) document.querySelectorAll(twins)[index]?.focus({ preventScroll: true });
}

function render() {
  keepFocus(draw);
}

function draw() {
  renderNav();
  if (S.query) {
    $("#page").innerHTML = pageSearch();
    return;
  }
  const cat = S.cats.find((c) => c.id === S.page);
  const body = cat ? pageCategory(cat) :
    S.page === "jeu" ? pageJeu() :
    S.page === "bilan" ? pageBilan() :
    S.page === "repair" ? pageRepair() :
    S.page === "choose" ? pageChoose() :
    S.page === "history" ? pageHistory() :
    S.page === "startup" ? pageStartup() :
    S.page === "cleanup" ? pageCleanup() :
    S.page === "backup" ? pageBackup() :
    S.page === "about" ? pageAbout() :
    pageHome();
  $("#page").innerHTML = banners() + body;
}

function renderNav() {
  const node = (id, name, count = "") => {
    const active = S.page === id && !S.query;
    return `<button class="nav-item${active ? " active" : ""}" data-page="${id}"${active ? ` aria-current="page"` : ""}>
      <span class="label">${esc(name)}</span>${count}</button>`;
  };
  const count = (c) => {
    if (!S.ready) return "";
    const list = S.tweaks.filter((t) => t.category === c.id);
    return `<small>${list.filter(isOn).length}/${list.length}</small>`;
  };
  const todo = repairList().length;
  const badge = todo ? `<small class="badge" title="${todo} à réparer">${todo}</small>` : "";
  $("#nav").innerHTML = `<div class="branch root">${node("home", "Accueil")}${node("bilan", "Bilan de performance")}${node("repair", "Réparer", badge)}</div>
    <div class="branch"><p class="nav-section">Réglages</p>${node("choose", "Choisir pour mon PC")}${S.cats.map((c) => node(c.id, c.name, count(c))).join("")}</div>
    <div class="branch"><p class="nav-section">Outils</p>${node("startup", "Applications au démarrage")}${node("cleanup", "Nettoyage")}
      ${node("history", "Historique")}${node("backup", "Sauvegarde")}${node("about", "À propos")}</div>`;
  renderLaunch();
}

/* ---------------------------------------------------------------- recherche */
const plain = (text) => String(text).normalize("NFD").replace(/[\u0300-\u036f]/g, "").toLowerCase().replace(/[’']/g, " ");

/* mots que l'on tape sans les trouver dans le nom du réglage */
const SYNONYMS = {
  start_ads: "pub publicite demarrer", bing_search: "web internet", recall: "ia capture instantane", click_to_do: "ia",
  notepad_ai: "copilot ia notepad", paint_ai: "copilot ia", classic_menu: "windows 10 clic droit", sticky_keys: "maj shift clavier",
  mouse_accel: "precision pointeur sensibilite visee fps", hags: "gpu latence dlss carte graphique", vbs_off: "vbs hvci noyau securite",
  game_dvr: "xbox game bar enregistrement capture dvr", power_throttling: "cpu bridage", timer_resolution: "timer minuterie",
  usb_suspend: "deconnexion peripherique", hibernate: "hiberfil disque espace", delivery_opt: "bande passante reseau partage",
  driver_updates: "pilote driver windows update", diagnostics: "telemetrie donnees", widgets: "meteo actualites",
  extensions: "exe txt", nic_power: "ethernet carte reseau", nic_saving: "eee green ethernet vert latence ping", edge_ads: "pub msn actualites coupons bing",
  typing_data: "clavier telemetrie encre stylet", online_speech: "micro dictee cortana", language_list: "pistage empreinte navigateur",
  recent_files: "historique explorateur demarrer recommande", dark_mode: "theme noir nuit", taskbar_left: "barre taches centre windows 10",
  search_icon: "loupe zone recherche", task_view: "bureaux virtuels", clock_seconds: "heure", compact_explorer: "densite espacement",
  numlock: "pave numerique clavier verrouillage", fast_startup: "demarrage rapide arret eteindre", active_hours: "windows update heures activite",
  xbox_button: "manette guide game bar", windowed_games: "fenetre sans bordure latence flip",
};

/* les autres pages, retrouvées par ce qu'on y fait */
const PLACES = [
  ["repair", "Réparer", "reparer mauvais reglages optimiseur tweak nuisible uac defender windows update bloque hpet services"],
  ["cleanup", "Nettoyage", "nettoyer espace disque temporaire corbeille shader dxcache cache nvidia amd pilote plantage"],
  ["startup", "Applications au démarrage", "demarrage lancement taches planifiees autostart"],
  ["history", "Historique", "annuler revenir arriere historique actions"],
  ["backup", "Sauvegarde", "sauvegarde export import restauration reg tout annuler"],
  ["choose", "Choisir pour mon PC", "profil portable jeu conseil aide debutant"],
  ["jeu", "Priorité au jeu", "fermer applications partie jouer fps"],
];

function search(text) {
  S.query = text.trim();
  if ($("#q").value !== text) $("#q").value = text;
  $("#content").scrollTop = 0;
  render();
}

function found() {
  const words = plain(S.query).split(/\s+/).filter(Boolean);
  return S.tweaks.filter((t) => {
    const values = t.names.join(" ");
    const text = plain(`${t.name} ${t.description} ${t.note} ${values} ${SYNONYMS[t.id] || ""}`);
    return words.every((w) => text.includes(w));
  });
}

/* points du bilan et pages dont le nom correspond */
function foundElsewhere() {
  const words = plain(S.query).split(/\s+/).filter(Boolean);
  const match = (text) => words.every((w) => plain(text).includes(w));
  return PLACES.filter(([, name, text]) => match(`${name} ${text}`)).map(([id, name]) => [id, name, "Page"])
    .concat((S.bilan || []).filter((b) => match(b.title)).map((b) => ["bilan", b.title, b.reading ? `Bilan : ${b.reading}` : "Bilan"]));
}

function pageSearch() {
  const list = found(), places = foundElsewhere();
  const n = list.length;
  const head = `<div class="page-head"><h1>${n ? `${n} réglage${plural(n)}` : places.length ? "Aucun réglage, mais…" : "Aucun résultat"}</h1>
    <p>${n ? "Trouvé" + plural(n) + " pour" : "Pour"} « ${esc(S.query)} ». <button class="linkish" data-action="search-clear">Effacer la recherche</button></p></div>`;
  const others = places.length ? `<h2 class="section-title">Ailleurs dans RegTweaker</h2><div class="group">${places.map(([id, name, where]) =>
    `<button class="row clickable" data-go="${id}"><div class="row-main"><div class="row-title">${esc(nb(name))}</div></div>
      <div class="row-side"><span class="size">${esc(nb(where))}</span>${icon("i-chevron", "go")}</div></button>`).join("")}</div>` : "";
  if (!n) return head + (others || `<p class="hint">Essayez un mot plus court : « pub », « souris », « veille », « IA ».</p>`);
  return head + S.cats.filter((c) => list.some((t) => t.category === c.id)).map((c) => `<h2 class="section-title">${esc(c.name)}</h2>
    <div class="group trunk">${list.filter((t) => t.category === c.id).map(rowTweak).join("")}</div>`).join("") + others;
}

function onShortcut(ev) {
  if (!$("#modal").classList.contains("hidden")) return;
  if ((ev.ctrlKey || ev.metaKey) && ["f", "k"].includes(ev.key.toLowerCase())) {
    ev.preventDefault();
    $("#q").focus();
    $("#q").select();
  } else if (ev.key === "Escape" && S.query) {
    search("");
    $("#q").focus();
  } else if ((ev.ctrlKey || ev.metaKey) && ev.key.toLowerCase() === "z" && ev.target.tagName !== "INPUT") {
    const last = S.actions.find((a) => !a.undone);
    if (last) askUndo(last);
  }
}

/* ---------------------------------------------------------------- réglages remis sans vous */
function driftBanner() {
  const list = ((S.suivi && S.suivi.drift) || []).map((id) => S.byId[id]).filter(Boolean);
  if (!S.ready || !list.length || S.page !== "home") return "";
  const n = list.length;
  const updated = S.suivi.windowsAvant && S.suivi.windowsAvant !== S.suivi.windowsMaintenant;
  const since = S.suivi.vuLe ? ` depuis le ${new Date(S.suivi.vuLe).toLocaleDateString("fr-FR", { day: "numeric", month: "long" })}` : "";
  const why = updated ? `Entre-temps, Windows est passé de la version ${S.suivi.windowsAvant} à la ${S.suivi.windowsMaintenant}.` :
    "Windows, un autre logiciel ou vous-même avez pu les changer.";
  const able = list.some((t) => !locked(t));
  return `<div class="banner warn">${icon("i-history")}<div class="text"><b>${n} réglage${plural(n)} ne ${n > 1 ? "sont" : "est"} plus en marche${since}</b>
      <span>${esc(nb(`${list.map((t) => t.name).join(", ")}. ${why}`))}</span></div>
    <div class="actions"><button class="btn small ghost" data-action="drift-forget">Laisser comme ça</button>
      <button class="btn small primary" data-action="drift-reapply" ${able ? "" : "disabled"}>Remettre en marche</button></div></div>`;
}

async function reapplyDrift() {
  const res = await api().reapply();
  if (!res.ok) toast(res.error, "error");
}

function banners() {
  let html = partieBanner() + driftBanner();
  if (!S.admin) {
    html +=
      `<div class="banner danger">${icon("i-lock")}<div class="text"><b>Mode limité</b><span>Sans droits administrateur, les réglages du système sont verrouillés.</span></div>
      <div class="actions"><button class="btn small primary" data-action="elevate">Relancer en administrateur</button></div></div>`;
  }
  if (S.otherUser) {
    html += `<div class="banner calm">${icon("i-info")}<div class="text"><b>Réglages appliqués à ${esc(S.otherUser)}</b>
      <span>${esc(nb("RegTweaker a été ouvert avec le mot de passe d'un autre compte. Il règle quand même la session ouverte à l'écran."))}</span></div></div>`;
  }
  return html + pendingBanner();
}

/* ce qui attend : l'Explorateur se relance sans rien fermer, c'est donc la première étape proposée */
const pendingKey = () => JSON.stringify(S.pending);

function pendingBanner() {
  const { explorer, session, reboot } = S.pending;
  if (S.dismissed === pendingKey() || !(explorer.length || session.length || reboot.length)) return "";
  const names = (list) => list.slice(0, 3).join(", ") + (list.length > 3 ? ` et ${list.length - 3} autre${plural(list.length - 3)}` : "");
  const later = `<button class="btn small ghost" data-action="dismiss">Plus tard</button>`;
  const show = (ic, title, text, action, label) => `<div class="banner warn">${icon(ic)}<div class="text"><b>${title}</b><span>${esc(nb(text))}</span></div>
      <div class="actions">${later}<button class="btn small primary" data-action="${action}">${label}</button></div></div>`;
  if (explorer.length) {
    const rest = reboot.length + session.length;
    return show("i-refresh", "Explorateur à relancer", `En attente : ${names(explorer)}. La barre des tâches disparaît quelques secondes, vos applications restent ouvertes.`
      + (rest ? ` ${rest} autre${plural(rest)} réglage${plural(rest)} attend${rest > 1 ? "ent" : ""} ${reboot.length ? "un redémarrage du PC" : "votre prochaine ouverture de session"}.` : ""),
      "explorer", "Relancer l'Explorateur");
  }
  return reboot.length ? show("i-restart", "Redémarrage nécessaire", `En attente : ${names(reboot)}.`
      + (session.length ? " Il suffira aussi pour les réglages qui attendent une reconnexion." : ""), "reboot", "Redémarrer") :
    show("i-logout", "Reconnexion nécessaire", `En attente : ${names(session)}.`, "logoff", "Se déconnecter");
}

/* ---------------------------------------------------------------- accueil */
const STATE_WORDS = { on: "en marche", off: "à l'arrêt", partial: "partiellement appliqué", denied: "lecture refusée", unknown: "lecture en cours" };

/* l'arbre : une branche par page de réglages, une feuille par réglage (l'interrupteur du logo quand il est en marche) */
function tree() {
  const grow = S.ready && !S.grown;
  if (S.ready) S.grown = true;
  let order = 0;
  const branches = S.cats.map((c) => {
    const list = S.tweaks.filter((t) => t.category === c.id);
    return `<div class="limb"><button class="limb-name" data-go="${c.id}"><b>${esc(c.name)}</b>
        <span>${S.ready ? `${list.filter(isOn).length} sur ${list.length}` : ""}</span></button>
      <div class="leaves">${list.map((t) => `<button class="leaf ${statusOf(t)}" style="--i:${order++}" data-leaf="${t.id}"
        aria-label="${esc(t.name)} : ${STATE_WORDS[statusOf(t)]}"></button>`).join("")}</div></div>`;
  }).join("");
  return `<section class="tree${grow ? " grow" : ""}" aria-label="Tous les réglages">${branches}
    <p class="tree-caption" id="leafText">${LEAF_HINT}</p></section>`;
}

const LEAF_HINT = `<span class="key on">En marche</span><span class="key off">À l'arrêt</span><span class="key partial">Partiel</span>
  <span class="key-hint">Survolez une feuille pour lire son nom, cliquez pour l'ouvrir.</span>`;

/* le nom du réglage survolé ou atteint au clavier s'écrit sous l'arbre */
function showLeaf(ev) {
  const box = $("#leafText");
  if (!box) return;
  const leaf = ev.target.closest("[data-leaf]");
  const t = leaf && S.byId[leaf.dataset.leaf];
  const text = t ? `<b>${esc(nb(t.name))}</b><span>${STATE_WORDS[statusOf(t)]}</span>` : LEAF_HINT;
  if (box.dataset.leaf !== (t ? t.id : "")) {
    box.dataset.leaf = t ? t.id : "";
    box.innerHTML = text;
  }
}

function openTweak(id, details = false) {
  const t = S.byId[id];
  if (t.advanced) S.openAdvanced.add(t.category);
  if (details) {
    S.openDetails.add(id);
    loadDetails(id);
  }
  go(t.category);
  const row = $(`#r-${id}`);
  if (!row) return;
  row.scrollIntoView({ block: "center" });
  row.classList.add("found");
  row.querySelector(".switch").focus({ preventScroll: true });
}

function pageHome() {
  const total = S.tweaks.length;
  const on = S.tweaks.filter(isOn).length;
  const todo = S.tweaks.filter((t) => t.recommended && !isOn(t) && !locked(t));
  let next = "";
  if (S.ready && todo.length) {
    next = `<section class="next"><div><h2>${todo.length} réglage${plural(todo.length)} recommandé${plural(todo.length)} à activer</h2>
        <p>${esc(nb("Moins de publicités et de sollicitations, une recherche plus rapide, des fichiers plus sûrs. Tout est sauvegardé : vous pouvez revenir en arrière à tout moment."))}</p></div>
      <div class="actions"><button class="btn primary" data-action="recommended">Activer les recommandations</button>
        <button class="btn ghost" data-go="choose">Choisir pour mon PC</button></div></section>`;
  } else if (S.ready) {
    next = `<section class="next done">${icon("i-check")}<p>${esc(nb(`Les ${S.tweaks.filter((t) => t.recommended).length} réglages recommandés sont en marche.`))}
      <button class="linkish" data-go="choose">Choisir la suite pour mon PC</button></p></section>`;
  }
  const startupOn = S.startup ? S.startup.filter((i) => i.enabled).length : 0;
  const cleanTotal = selectedCleanSize();
  const tools = [
    ["startup", "Applications au démarrage", S.startup ? `${startupOn} sur ${S.startup.length} se lance${startupOn > 1 ? "nt" : ""} avec Windows` : "Lecture…"],
    ["cleanup", "Nettoyage", S.cleanScanning && cleanTotal === null ? "Analyse…" : `${formatSize(cleanTotal || 0)} à libérer`],
    ["history", "Historique", lastActionText()],
    ["backup", "Sauvegarde", S.backup ? `${S.backup.captured} valeurs d'origine conservées` : "Préparation…"],
  ];
  return `<div class="page-head big"><h1>${S.ready ? `${on} réglage${plural(on)} en marche` : "Analyse du PC…"}</h1>
      <p>${S.ready ? `Sur les ${total} que RegTweaker propose pour ce PC. Chaque feuille est un réglage.` : "RegTweaker vérifie l'état de chaque réglage."}</p></div>
    ${newsCard()}${tree()}${next}${repairCard()}
    <div class="duo">${jeuCard()}${bilanCard()}</div>
    <h2 class="section-title">Outils</h2>
    <div class="group">${tools.map(([page, title, value]) => `<button class="row clickable" data-go="${page}"><div class="row-main">
      <div class="row-title">${title}</div></div><div class="row-side"><span class="size">${esc(nb(value))}</span>${icon("i-chevron", "go")}</div></button>`).join("")}</div>`;
}

function lastActionText() {
  const last = S.actions.find((a) => !a.undone);
  return last ? `${last.label.length > 38 ? last.label.slice(0, 36) + "…" : last.label}, ${dayName(last.date).toLowerCase()}` : "Aucune action";
}

/* une seule fois après une mise à jour */
function newsCard() {
  if (!S.news || !S.ready) return "";
  const points = [
    ["repair", "Réparer", "trouve les réglages gênants qu'un autre logiciel ou un tutoriel a pu laisser, et remet ceux de Windows."],
    ["history", "Historique", "annulez une action précise, même des semaines plus tard, sans toucher au reste."],
    ["choose", "Choisir pour mon PC", `deux questions, puis une liste à relire, avec ${S.tweaks.filter((t) => t.isNew).length} nouveaux réglages.`],
  ];
  const hibernate = S.statuses.hibernate === "partial" ? `<li><button class="linkish" data-go="performance" data-open="hibernate">Veille prolongée</button> : la version 4 laissait le fichier
      hiberfil.sys sur le disque. Remettez ce réglage en marche pour récupérer la place.</li>` : "";
  return `<section class="news"><div><h2>Nouveau dans RegTweaker ${esc(S.app.version.split(".")[0])}</h2><ul>${points.map(([page, name, text]) =>
    `<li><button class="linkish" data-go="${page}">${name}</button> : ${esc(nb(text))}</li>`).join("")}${hibernate}</ul></div>
    <button class="btn small secondary" data-action="news-close">Compris</button></section>`;
}

function repairCard() {
  const list = repairList();
  if (!S.ready || !list.length) return "";
  const n = list.length;
  return `<div class="banner warn after">${icon("i-wrench")}<div class="text"><b>${n} réglage${plural(n)} à réparer dans Windows</b>
      <span>${esc(nb(list.slice(0, 3).map((i) => i.title).join(", ") + (n > 3 ? "…" : ".")))}</span></div>
    <div class="actions"><button class="btn small primary" data-go="repair">Voir et réparer</button></div></div>`;
}

function bilanCard() {
  const warn = S.bilan ? S.bilan.filter((b) => b.state === "warn").length : null;
  return `<section class="card bilan-card"><h2>Bilan de performance</h2>
    <p>${warn === null ? "Mesure en cours…" : warn ? `${warn} point${plural(warn)} à améliorer sur ${S.bilan.length} mesurés.` :
      `Rien à corriger sur les ${S.bilan.length} points mesurés.`}</p>
    ${history(8) || (S.bilan ? `<p class="soon">À partir de votre prochain passage, l'évolution s'affichera ici.</p>` : "")}
    <button class="btn secondary" data-go="bilan">${warn ? "Voir et corriger" : "Voir le bilan"}</button></section>`;
}

/* une barre par relevé : le nombre de points à améliorer, passage après passage */
function history(max) {
  const list = ((S.suivi && S.suivi.bilans) || []).slice(-max);
  if (list.length < 2) return "";
  const top = Math.max(4, ...list.map((b) => b.warn));
  const day = (iso) => new Date(iso).toLocaleDateString("fr-FR", { day: "numeric", month: "short" });
  return `<figure class="bars"><div class="bars-row" role="img" aria-label="Points à améliorer : ${list.map((b) => `${day(b.date)}, ${b.warn}`).join(" ; ")}">
    ${list.map((b, i) => `<span class="bar-item${i === list.length - 1 ? " now" : ""}" title="${day(b.date)} : ${b.warn} à améliorer sur ${b.total}"><b>${b.warn}</b><i style="--h:${b.warn / top}"></i></span>`).join("")}</div>
    <figcaption>Points à améliorer, du ${day(list[0].date)} au ${day(list[list.length - 1].date)}</figcaption></figure>`;
}

/* ---------------------------------------------------------------- bilan de performance */
function pageBilan() {
  const head = `<div class="page-head"><h1>Bilan de performance</h1>
    <p>Ce qui freine réellement ce PC, mesuré à l'instant. Chaque correction est sauvegardée et annulable.</p></div>`;
  if (!S.bilan) return head + `<div class="group"><div class="empty"><span class="spin"></span>Mesure du PC…</div></div>`;
  const warn = S.bilan.filter((b) => b.state === "warn");
  const fixable = warn.filter((b) => b.fix && !(b.action && b.action.type === "tweak" && locked(S.byId[b.action.id] || {})));
  const ok = S.bilan.filter((b) => b.state === "ok").length;
  const info = S.bilan.length - ok - warn.length;
  const again = `<button class="btn secondary" data-action="bilan-refresh">Mesurer à nouveau</button>`;
  const where = warn.length > 1 ? "chaque ligne renvoie" : "la ligne renvoie";
  const text = !warn.length ? "Aucun point à corriger. Le bilan se met à jour après chaque changement." :
    !fixable.length ? `${warn.length > 1 ? "Ils se règlent" : "Il se règle"} hors de RegTweaker (Windows, BIOS ou matériel) : ${where} au guide qui explique comment.` :
    fixable.length === warn.length ? `${warn.length > 1 ? "Tous se corrigent" : "Il se corrige"} ici en un clic.` :
    `${fixable.length} se corrige${fixable.length > 1 ? "nt" : ""} ici en un clic ; les autres se règlent hors de RegTweaker (Windows, BIOS ou matériel) : chaque ligne renvoie au guide.`;
  const summary = `<section class="bilan-hero"><div class="bilan-text"><h2>${warn.length ? `${warn.length} point${plural(warn.length)} à améliorer` : "Rien ne freine ce PC"}</h2>
      <p>${esc(nb(text))}</p>${bilanChange()}
      <div class="actions">${fixable.length ? `<button class="btn primary" data-action="fix-all" ${S.admin ? "" : "disabled"}>Tout corriger</button>` : ""}${again}</div></div>
    <div class="bilan-side"><div class="strip">${strip()}<span>${ok} sur ${S.bilan.length} au bon réglage${info ? `, ${info} pour information` : ""}</span></div>${history(12)}</div></section>`;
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
    return `<h2 class="section-title">${esc(g.name)}${n ? `<span class="todo">${n} à corriger</span>` : ""}</h2>
      <div class="group">${g.items.map(row).join("")}</div>`;
  }).join("") + `<h2 class="section-title">Demander de l'aide</h2><div class="group"><div class="row"><div class="row-main">
      <div class="row-title">Rapport de ce PC</div>
      <div class="row-desc">Le bilan et les réglages en marche, en texte, à coller sur le Discord ou dans une demande d'assistance. Il ne contient ni nom d'utilisateur ni nom de PC.</div></div>
      <div class="row-side"><button class="btn small primary" data-action="report-copy">${icon("i-copy")}Copier</button>
      <button class="btn small ghost" data-action="report-save">Enregistrer (.txt)</button></div></div></div>
    <p class="hint">Le bilan reprend les vérifications des guides de helloptimizer.fr. Il ne fait que lire : rien ne
    change tant que vous ne cliquez pas sur une correction. Le test réseau échange 20 pings avec votre box, sans passer par Internet.</p>`;
}

/* ce qui a changé depuis le relevé précédent */
function bilanChange() {
  const c = S.suivi && S.suivi.comparaison;
  if (!c || !(c.corriges.length || c.nouveaux.length)) return "";
  const name = (id) => (S.bilan.find((b) => b.id === id) || {}).title || id;
  const when = new Date(c.depuis).toLocaleDateString("fr-FR", { day: "numeric", month: "long" });
  const lines = [];
  if (c.corriges.length) lines.push(`<li class="good">${icon("i-check")}${esc(nb(`Corrigé${plural(c.corriges.length)} : ${c.corriges.map(name).join(", ")}`))}</li>`);
  if (c.nouveaux.length) lines.push(`<li class="bad">${icon("i-warning")}${esc(nb(`Nouveau${plural(c.nouveaux.length, "x")} : ${c.nouveaux.map(name).join(", ")}`))}</li>`);
  return `<div class="change"><b>Depuis le relevé du ${when}</b><ul>${lines.join("")}</ul></div>`;
}

/* une case par point mesuré, dans l'ordre du relevé */
function strip() {
  return `<span class="bank big" aria-hidden="true">${S.bilan.map((b) => `<i class="${b.state === "ok" ? "on" : b.state}"></i>`).join("")}</span>`;
}

/* ---------------------------------------------------------------- catégories de réglages */
const FILTERS = [
  ["all", "Tous", () => true],
  ["on", "En marche", isOn],
  ["off", "À l'arrêt", (t) => !isOn(t)],
  ["rec", "Recommandés", (t) => t.recommended],
  ["new", "Nouveaux", (t) => t.isNew],
];

function pageCategory(cat) {
  const all = S.tweaks.filter((t) => t.category === cat.id);
  const test = FILTERS.find((f) => f[0] === S.filter)[2];
  const list = all.filter(test);
  const normal = list.filter((t) => !t.advanced);
  const advanced = list.filter((t) => t.advanced);
  const open = S.openAdvanced.has(cat.id) || S.filter !== "all";
  let html = `<div class="page-head"><h1>${esc(cat.name)}</h1><p>${esc(nb(cat.subtitle))}</p></div>
    <div class="filters" role="group" aria-label="Filtrer les réglages">${FILTERS.filter((f) => !["rec", "new"].includes(f[0]) || all.some(f[2])).map(([id, label, match]) =>
      `<button class="filter" data-filter="${id}" aria-pressed="${S.filter === id}">${esc(label)}<small>${S.ready ? all.filter(match).length : ""}</small></button>`).join("")}</div>`;
  html += normal.length ? `<div class="group trunk">${normal.map(rowTweak).join("")}</div>` :
    advanced.length ? "" : `<div class="empty">Aucun réglage dans ce cas sur cette page.</div>`;
  if (advanced.length) {
    html += `<button class="adv-toggle${open ? " open" : ""}" data-adv="${cat.id}" aria-expanded="${open}">${icon("i-chevron")}Réglages avancés
      <small>${advanced.length}, à réserver aux utilisateurs avertis</small></button>`;
    if (open) html += `<div class="group trunk">${advanced.map(rowTweak).join("")}</div>`;
  }
  return html + `<p class="hint">Chaque valeur est sauvegardée avant d'être modifiée. Désactiver un réglage rétablit la valeur d'origine.</p>`;
}

function rowTweak(t) {
  const st = statusOf(t);
  const on = st === "on";
  const busy = S.busy.has("t:" + t.id);
  const lock = locked(t);
  const open = S.openDetails.has(t.id);
  const meta = [`<span>${esc(t.restartLabel)}</span>`];
  if (st === "partial") meta.push(`<span class="partial">${icon("i-warning")}Partiellement appliqué</span>`);
  if (st === "denied") meta.push(`<span class="error">${icon("i-lock")}Lecture refusée</span>`);
  if (S.errors[t.id]) {
    meta.push(`<span class="error">${icon("i-warning")}${esc(S.errors[t.id])}</span>`);
    if (t.settings) meta.push(`<button class="linkish" data-uri="${esc(t.settings)}">Ouvrir Paramètres</button>`);
  }
  meta.push(`<button class="linkish" data-details="${t.id}" aria-expanded="${open}">${open ? "Masquer les détails" : "Détails"}</button>`);
  const details = open ? `<div class="details">${t.note ? `<p class="note">${esc(nb(t.note))}</p>` : ""}${detailsTable(S.details[t.id])}
      ${t.guide ? `<button class="linkish guide-link" data-uri="${esc(t.guide.url)}">${esc(nb(t.guide.title))}${icon("i-ext")}</button>` : ""}</div>` : "";
  const disabled = lock || !S.ready || st === "unknown";
  return `<div class="item ${st}" id="r-${t.id}"><div class="row"><div class="row-main">
      <div class="row-title">${esc(nb(t.name))}${t.recommended ? `<span class="pill">Recommandé</span>` : ""}${t.isNew ? `<span class="pill plain">Nouveau</span>` : ""}</div>
      <div class="row-desc">${esc(nb(t.description))}</div>
      <div class="row-meta">${meta.join("")}</div></div>
    <div class="row-side">${lock ? `<span class="lock" title="Droits administrateur requis">${icon("i-lock")}</span>` : ""}
      ${toggle(on, t.name, `data-tweak="${t.id}"`, { busy, disabled, title: lock ? "Droits administrateur requis" : on ? "Désactiver" : "Activer" })}</div></div>
    ${details}</div>`;
}

/* ce que la valeur est maintenant, ce que le réglage écrit, ce qu'elle était avant RegTweaker */
function detailsTable(rows) {
  if (!rows) return `<div class="empty"><span class="spin"></span>Lecture du registre…</div>`;
  const n = rows.length;
  return `<table><caption>${n > 1 ? `Les ${n} valeurs` : "La valeur"} du registre</caption>
    <thead><tr><th>Valeur</th><th>Maintenant</th><th>En marche</th><th>À l'origine</th></tr></thead><tbody>${rows.map((d) =>
      `<tr><td><code><b>${esc(d.name)}</b><br>${regKey(d.key)}</code></td><td><code>${esc(d.now)}</code></td><td><code>${esc(d.value)}</code></td><td><code>${esc(d.origin)}</code></td></tr>`).join("")}</tbody></table>`;
}

async function loadDetails(id) {
  S.details[id] = await api().details(id);
  render();
}

/* l'interrupteur du logo */
function toggle(on, name, data, { busy = false, disabled = false, title = "" } = {}) {
  return `<button class="switch${on ? " on" : ""}${busy ? " busy" : ""}" role="switch" aria-checked="${on}" aria-label="${esc(name)}"
    ${data} ${disabled ? "disabled" : ""} ${title ? `title="${esc(title)}"` : ""}><i></i></button>`;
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
    const lock = (item.admin && !S.admin) || item.locked;
    const who = [item.publisher, item.kind === "task" ? "tâche planifiée" : item.scope === "machine" ? "tous les utilisateurs" : ""].filter(Boolean).join(", ");
    const pill = item.missing ? `<span class="pill warn">Programme introuvable</span>` : item.locked ? `<span class="pill plain">Imposé par une stratégie</span>` : "";
    return `<div class="row"><div class="avatar" aria-hidden="true">${esc(item.display.trim().charAt(0).toUpperCase())}</div>
      <div class="row-main"><div class="row-title">${esc(item.display)}${pill}</div>
        <div class="row-desc" title="${esc(item.command)}">${esc(who ? who.charAt(0).toUpperCase() + who.slice(1) : "Éditeur inconnu")}</div></div>
      <div class="row-side">${lock ? `<span class="lock" title="Droits administrateur requis">${icon("i-lock")}</span>` : ""}
        ${toggle(item.enabled, item.display, `data-startup="${esc(item.id)}"`, { busy, disabled: lock })}</div></div>`;
  }).join("")}</div>`;
  html +=
    `<p class="hint">${esc(nb("C'est le même réglage que l'onglet Démarrage du Gestionnaire des tâches : les deux restent synchronisés. Les tâches planifiées, elles, n'y figurent pas ; celles de Windows ne sont jamais proposées. « Programme introuvable » : le logiciel a été supprimé, son lancement peut être coupé."))}</p>`;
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
  if (S.statuses.hibernate === "partial") html += `<div class="group flat"><div class="row"><div class="row-main"><div class="row-title">Fichier de veille prolongée</div>
      <div class="row-desc">${esc(nb("La veille prolongée est coupée, mais son fichier hiberfil.sys est resté sur le disque, souvent plusieurs Go. Remettez le réglage en marche : Windows le supprime."))}</div></div>
      <div class="row-side"><button class="btn small ghost" data-go="performance" data-open="hibernate">Voir le réglage</button></div></div></div>`;
  if (S.previousWindows) html += `<div class="group flat"><div class="row"><div class="row-main"><div class="row-title">Ancienne installation de Windows</div>
      <div class="row-desc">${esc(nb("Le dossier Windows.old est encore là, souvent plusieurs dizaines de Go. Il permet de revenir à la version précédente : supprimez-le depuis Windows quand tout va bien."))}</div></div>
      <div class="row-side"><button class="btn small ghost" data-uri="ms-settings:storagesense">Ouvrir le stockage</button></div></div></div>`;
  const total = selectedCleanSize();
  html +=
    `<div class="clean-bar"><div><b>${total == null ? "…" : formatSize(total)}</b> <span>à libérer</span></div>
    <div style="display:flex;gap:8px"><button class="btn ghost" data-action="rescan" ${S.cleanScanning ? "disabled" : ""}>Analyser à nouveau</button>
    <button class="btn primary" data-action="clean" ${!S.cleanSel.size || S.cleanScanning ? "disabled" : ""}>${icon("i-broom")}Nettoyer</button></div></div>`;
  html +=
    `<p class="hint">Les fichiers en cours d'utilisation et les fichiers temporaires de moins de 24 heures sont conservés.
      <button class="linkish" data-uri="https://helloptimizer.fr/articles-list/Cache">Quand vider les caches de shaders</button></p>`;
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
  html += `<h2 class="section-title">Sécurité</h2><div class="group"><div class="row"><div class="row-main">
      <div class="row-title">Point de restauration système</div>
      <div class="row-desc">Créé avant la première modification de chaque session. Windows en accepte un par 24 heures.</div></div>
    <div class="row-side">${toggle(S.restorePoint.enabled, "Point de restauration système", `data-action="rp"`, { disabled: !S.admin })}</div></div></div>`;
  if (b && b.legacy) {
    html += `<h2 class="section-title">Anciens réglages</h2><div class="banner warn">${icon("i-warning")}<div class="text">
      <b>${b.legacy} valeur${plural(b.legacy)} d'anciens réglages</b><span>Écrites par une version précédente de RegTweaker, ces valeurs ne correspondent plus à aucun réglage proposé.</span></div>
      <div class="actions"><button class="btn small primary" data-action="legacy">Les annuler</button></div></div>`;
  }
  const onCount = S.tweaks.filter(isOn).length;
  html += `<h2 class="section-title">Réinstallation ou autre PC</h2><div class="group"><div class="row"><div class="row-main">
      <div class="row-title">Mes réglages dans un fichier</div>
      <div class="row-desc">Exportez la liste des ${onCount} réglage${plural(onCount)} en marche. Après une réinstallation de Windows, ou sur un autre PC, importez le fichier pour tout remettre en une fois.</div></div>
    <div class="row-side"><button class="btn small secondary" data-action="sel-export" ${onCount ? "" : "disabled"}>${icon("i-download")}Exporter</button>
      <button class="btn small ghost" data-action="sel-import">${icon("i-upload")}Importer</button></div></div></div>`;
  html +=
    `<h2 class="section-title">Annuler</h2><div class="group"><div class="row"><div class="row-main">
      <div class="row-title">Annuler toutes les modifications</div>
      <div class="row-desc">${esc(nb("Rétablit toutes les valeurs d'origine, y compris les applications au démarrage. Les réparations restent : elles s'annulent une par une dans l'Historique."))}</div></div>
    <div class="row-side"><button class="btn danger" data-action="undo-all">${icon("i-undo")}Tout annuler</button></div></div></div>`;
  return html;
}

/* ---------------------------------------------------------------- historique : une ligne par action, annulable seule */
const KINDS = { reglage: "i-toggle", reparation: "i-wrench", demarrage: "i-rocket", alimentation: "i-gauge" };
const dayName = (iso) => {
  const date = new Date(iso), today = new Date();
  const days = Math.round((new Date(today.toDateString()) - new Date(date.toDateString())) / 864e5);
  return days === 0 ? "Aujourd'hui" : days === 1 ? "Hier" : date.toLocaleDateString("fr-FR", { weekday: "long", day: "numeric", month: "long",
    ...(date.getFullYear() === today.getFullYear() ? {} : { year: "numeric" }) }).replace(/^./, (c) => c.toUpperCase());
};

function rowAction(a) {
  const open = S.openActions.has(a.id);
  const state = a.kind !== "reglage" || a.on === null ? "" : a.on ? "Mis en marche" : "Arrêté";
  const time = new Date(a.date).toLocaleTimeString("fr-FR", { hour: "2-digit", minute: "2-digit" });
  const values = open ? `<div class="details"><table><thead><tr><th>Valeur</th><th>Avant</th><th>Après</th></tr></thead><tbody>${a.values.map((v) =>
    `<tr><td><code><b>${esc(v.name)}</b><br>${regKey(v.key)}</code></td><td><code>${esc(v.before)}</code></td><td><code>${esc(v.after)}</code></td></tr>`).join("")}</tbody></table></div>` : "";
  const meta = [`<span>${time}</span>`, state && `<span>${state}</span>`, a.undone && `<span>Annulé ${dayName(a.undone).toLowerCase()}</span>`,
    a.values.length && `<button class="linkish" data-action-open="${a.id}" aria-expanded="${open}">${open ? "Masquer les valeurs" : `${a.values.length} valeur${plural(a.values.length)}`}</button>`];
  return `<div class="item action${a.undone ? " undone" : ""}"><div class="row"><div class="action-mark">${icon(KINDS[a.kind] || "i-info")}</div><div class="row-main"><div class="row-title">${esc(nb(a.label))}</div>
      <div class="row-meta">${meta.filter(Boolean).join("")}</div></div>
    <div class="row-side">${a.undone ? "" : `<button class="btn small ghost" data-undo="${a.id}">${icon("i-undo")}Annuler</button>`}</div></div>${values}</div>`;
}

function pageHistory() {
  let html = `<div class="page-head"><h1>Historique</h1>
    <p>${esc(nb("Tout ce que RegTweaker a changé sur ce PC. Annulez une action sans toucher aux autres ; ce que vous avez modifié depuis n'est pas écrasé."))}</p></div>`;
  if (!S.actions.length) html += `<div class="group"><div class="empty">Aucune action pour le moment.</div></div>`;
  let day = "";
  for (const a of S.actions) {
    const name = dayName(a.date);
    if (name !== day) html += `${day ? "</div>" : ""}<h2 class="section-title">${esc(name)}</h2><div class="group">`;
    day = name;
    html += rowAction(a);
  }
  if (day) html += "</div>";
  const entries = S.log.slice().reverse().slice(0, 150);
  return html + `<div class="section-head"><h2 class="section-title">Journal de cette session</h2>
      <button class="btn ghost small" data-action="logs">${icon("i-folder")}Fichiers journaux</button></div>
    <div class="group history">${entries.length ? entries.map((e) =>
      `<div class="row"><time>${esc(e.time)}</time><span class="${esc(e.level)}">${esc(nb(e.text))}</span></div>`).join("") :
      `<div class="empty">Rien pour le moment.</div>`}</div>`;
}

/* juste après un réglage : l'annulation à portée de main */
function undoToast(name, on, action) {
  const el = toast(`${name} : ${on ? "en marche" : "à l'arrêt"}`, "ok", 6000);
  const button = document.createElement("button");
  button.textContent = "Annuler";
  button.onclick = () => {
    el.remove();
    api().undo_action(action);
  };
  el.append(button);
}

async function askUndo(a) {
  const choice = await modal({
    icon: "i-undo",
    title: "Annuler la dernière action ?",
    body: `<p><b>${esc(nb(a.label))}</b>, ${esc(dayName(a.date).toLowerCase())}.</p><p class="modal-note">Le reste de vos réglages ne change pas.</p>`,
    actions: [["cancel", "Garder", "ghost"], ["ok", "Annuler cette action", "primary"]]
  });
  if (choice === "ok") api().undo_action(a.id);
}

/* ---------------------------------------------------------------- réparer */
const repairList = () => ((S.repair && S.repair.items) || []).filter((i) => !S.ignored.has(i.id));
const WHEN = { explorer: "Après redémarrage de l'Explorateur", session: "Après reconnexion", reboot: "Après redémarrage" };

function rowRepair(i, ignored) {
  const open = S.openDetails.has("rep:" + i.id);
  const values = i.values.length ? `<button class="linkish" data-details="rep:${i.id}" aria-expanded="${open}">${open ? "Masquer les détails" : "Détails"}</button>` : "";
  const button = ignored ? `<button class="btn small ghost" data-repair-show="${i.id}">Signaler à nouveau</button>` :
    i.fixable ? `<button class="btn small primary" data-repair="${i.id}" ${S.admin ? "" : "disabled"}>Remettre par défaut</button>` :
    `<button class="btn small ghost" data-action="hosts">Ouvrir le fichier</button>`;
  return `<div class="item"><div class="row repair-row"><div class="bilan-mark">${icon(ignored ? "i-info" : i.level === "securite" ? "i-shield" : "i-warning")}</div>
      <div class="row-main"><div class="row-title">${esc(nb(i.title))}</div>
        <div class="repair-reading">${esc(nb(i.reading.charAt(0).toUpperCase() + i.reading.slice(1)))}</div>
        <div class="row-desc">${esc(nb(i.why))}${i.detail ? ` ${esc(nb(i.detail))}` : ""}</div>${i.caution ? `<div class="row-desc caution">${esc(nb(i.caution))}</div>` : ""}
        <div class="row-meta">${i.fixable ? `<span>${WHEN[i.restart] || "Effet immédiat"}</span>` : ""}${values}${ignored ? "" : `<button class="linkish" data-repair-hide="${i.id}">Ne plus signaler</button>`}</div></div>
      <div class="row-side">${button}</div></div>${open ? `<div class="details"><table><thead><tr><th>Valeur</th><th>Remise à</th></tr></thead><tbody>${i.values.map((v) =>
        `<tr><td><code><b>${esc(v.name)}</b><br>${regKey(v.key)}</code></td><td><code>${esc(v.value)}</code></td></tr>`).join("")}</tbody></table></div>` : ""}</div>`;
}

function pageRepair() {
  const head = `<div class="page-head"><h1>Réparer</h1>
    <p>${esc(nb("Les réglages qu'un ancien logiciel d'optimisation, un script ou un tutoriel a pu laisser, et qui gênent Windows aujourd'hui. RegTweaker remet la valeur de Windows, et l'action s'annule dans l'Historique."))}</p></div>`;
  if (!S.repair) return head + `<div class="group"><div class="empty"><span class="spin"></span>Vérification de Windows…</div></div>`;
  const list = repairList(), hidden = S.repair.items.filter((i) => S.ignored.has(i.id));
  const fixable = list.filter((i) => i.fixable && !i.caution);
  const n = list.length;
  const hero = `<section class="bilan-hero single"><div class="bilan-text"><h2>${n ? `${n} point${plural(n)} à réparer` : "Rien à réparer"}</h2>
      <p>${esc(nb(n ? (fixable.length === n ? (n === 1 ? "Lisez ce qu'il provoque, puis remettez la valeur de Windows." : "Lisez ce que chacun provoque, puis remettez-les un par un ou tous ensemble.") :
        n === 1 ? "Lisez d'abord la précaution indiquée." : "Lisez ce que chacun provoque. Ceux qui portent une précaution se remettent un par un.") :
        `${S.repair.checked} vérifications passées : aucun réglage gênant trouvé sur ce PC.`))}</p>
      <div class="actions">${fixable.length > 1 ? `<button class="btn primary" data-action="repair-all" ${S.admin ? "" : "disabled"}>Tout remettre par défaut</button>` : ""}
        <button class="btn secondary" data-action="repair-scan">Vérifier à nouveau</button></div></div></section>`;
  const managed = S.managed ? `<div class="banner warn">${icon("i-lock")}<div class="text"><b>Ce PC est géré par une organisation</b>
      <span>${esc(nb("Votre entreprise ou votre école a pu choisir ces réglages. Demandez à son service informatique avant d'en changer un."))}</span></div></div>` : "";
  const unread = S.repair.unread.length ? `<p class="hint">${esc(nb(`Non vérifié : ${S.repair.unread.join(" ; ")}.`))}</p>` : "";
  const limited = S.admin ? "" : `<p class="hint">Les options de démarrage de Windows ne se lisent qu'avec les droits administrateur.</p>`;
  return head + managed + hero + S.repair.levels.map((l) => {
    const items = list.filter((i) => i.level === l.id);
    return items.length ? `<h2 class="section-title">${esc(l.name)}</h2><div class="group">${items.map((i) => rowRepair(i, false)).join("")}</div>` : "";
  }).join("") + (hidden.length ? `<h2 class="section-title">Laissés comme ça</h2><div class="group">${hidden.map((i) => rowRepair(i, true)).join("")}</div>` : "") + unread + limited +
    `<p class="hint">${esc(nb("Ce n'est pas un nettoyeur de registre : rien n'est supprimé au hasard, seules des valeurs connues pour poser problème sont vérifiées, une par une."))}</p>`;
}

async function repairAll() {
  const list = repairList().filter((i) => i.fixable && !i.caution);
  const reboot = list.filter((i) => i.restart === "reboot").length;
  const choice = await modal({
    icon: "i-wrench",
    title: `Remettre ${list.length} réglages de Windows ?`,
    body: `<ul>${list.map((i) => `<li>${esc(nb(i.title))}</li>`).join("")}</ul><p class="modal-note">${esc(nb(`Les valeurs actuelles sont notées dans l'Historique.${reboot ? " Un redémarrage sera nécessaire." : ""}`))}</p>`,
    actions: [["cancel", "Annuler", "ghost"], ["ok", "Remettre par défaut", "primary"]]
  });
  if (choice === "ok") api().repair(list.map((i) => i.id));
}

/* ---------------------------------------------------------------- choisir pour mon PC */
async function refreshChoice() {
  S.picked = S.pc ? await api().profile(S.pc, [...S.envies]) : null;
  render();
}

function pageChoose() {
  const head = `<div class="page-head"><h1>Choisir pour mon PC</h1>
    <p>${esc(nb("Dites à quoi sert ce PC : RegTweaker propose une liste, vous gardez ce que vous voulez. Rien ne change avant le bouton du bas."))}</p></div>`;
  const pcs = `<h2 class="section-title first">Ce PC, c'est surtout…</h2><div class="pcs" role="radiogroup" aria-label="Type de PC">${S.profils.pcs.map((p) =>
    `<button class="pc" role="radio" aria-checked="${S.pc === p.id}" data-pc="${p.id}">${icon(p.icon)}<b>${esc(p.name)}</b><span>${esc(nb(p.text))}</span></button>`).join("")}</div>`;
  const envies = `<h2 class="section-title">Et vous aimeriez aussi…</h2><div class="group">${S.profils.envies.map((e) => {
    const on = S.envies.has(e.id);
    return `<button class="row clickable" role="checkbox" aria-checked="${on}" data-envie="${e.id}"><span class="check${on ? " on" : ""}">${icon("i-check")}</span>
      <span class="row-main row-title">${esc(nb(e.name))}</span></button>`;
  }).join("")}</div>`;
  if (!S.picked) return head + pcs + envies + `<p class="hint">Choisissez un type de PC pour voir la liste.</p>`;
  const all = S.picked.map((id) => S.byId[id]).filter(Boolean);
  const todo = all.filter((t) => !isOn(t) && !locked(t));
  const kept = todo.filter((t) => !S.pickedOff.has(t.id));
  const done = all.filter(isOn).length;
  const lists = S.cats.filter((c) => todo.some((t) => t.category === c.id)).map((c) => `<h3 class="choice-cat">${esc(c.name)}</h3>
    <div class="group">${todo.filter((t) => t.category === c.id).map((t) => {
      const on = !S.pickedOff.has(t.id);
      return `<button class="row clickable choice" role="checkbox" aria-checked="${on}" data-pick="${t.id}"><span class="check${on ? " on" : ""}">${icon("i-check")}</span>
        <span class="row-main"><span class="row-title">${esc(nb(t.name))}</span><span class="row-desc">${esc(nb(t.description))}</span></span></button>`;
    }).join("")}</div>`).join("");
  const n = kept.length;
  return head + pcs + envies + `<h2 class="section-title">${todo.length ? `${todo.length} réglage${plural(todo.length)} proposé${plural(todo.length)}` : "Tout est déjà en marche"}</h2>
    ${done ? `<p class="choice-done">${done} autre${plural(done)} de cette liste ${done > 1 ? "sont" : "est"} déjà en marche.</p>` : ""}${lists}
    ${todo.length ? `<div class="clean-bar"><div><b>${n}</b> <span>réglage${plural(n)} à activer, tous annulables</span></div>
      <button class="btn primary" data-action="choose-apply" ${n ? "" : "disabled"}>Activer ${n > 1 ? `ces ${n} réglages` : "ce réglage"}</button></div>` : ""}`;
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
  return `<div class="page-head"><h1>À propos de RegTweaker</h1>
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
    <h2 class="section-title">Soutenir</h2>
    <section class="support-card"><div class="support-mark">${icon("i-heart")}</div>
      <div class="support-text"><h2>RegTweaker est gratuit et le restera</h2>
        <p>${esc(nb("Pas de publicité, pas de version payante, aucune donnée collectée. RegTweaker est développé par une seule personne, comme les guides de helloptimizer.fr. S'il vous a fait gagner du temps, un don, même petit, aide à continuer."))}</p>
        <div class="actions"><button class="btn primary" data-action="support">${icon("i-heart")}Faire un don</button>
          <span class="support-ways">PayPal, carte bancaire ou soutien mensuel, sur helloptimizer.fr</span></div></div>
    </section>
    <h2 class="section-title">Liens</h2>
    <div class="group">${links.map(([title, desc, url]) => `<button class="row clickable" data-uri="${esc(url)}">
      <div class="row-main"><div class="row-title">${esc(title)}</div><div class="row-desc">${esc(nb(desc))}</div></div>
      <div class="row-side">${icon("i-ext", "go")}</div></button>`).join("")}</div>`;
}

/* ================================================================ actions */
function onPageClick(ev) {
  const el = ev.target.closest(
    "[data-tweak],[data-startup],[data-clean],[data-go],[data-details],[data-adv],[data-action],[data-fix],[data-uri]," +
    "[data-overlay],[data-overlay-help],[data-papp],[data-pother],[data-popt],[data-leaf],[data-filter],[data-undo],[data-action-open]," +
    "[data-repair],[data-repair-hide],[data-repair-show],[data-pc],[data-envie],[data-pick]");
  if (!el || el.disabled) return;
  const d = el.dataset;
  if (d.undo) {
    el.disabled = true;
    return api().undo_action(Number(d.undo));
  }
  if (d.actionOpen) {
    const id = Number(d.actionOpen);
    S.openActions.has(id) ? S.openActions.delete(id) : S.openActions.add(id);
    return render();
  }
  if (d.repair) return api().repair([d.repair]);
  if (d.repairHide || d.repairShow) return ignoreRepair(d.repairHide || d.repairShow, !!d.repairHide);
  if (d.pc) {
    S.pc = d.pc;
    S.pickedOff.clear();
    return refreshChoice();
  }
  if (d.envie) {
    S.envies.has(d.envie) ? S.envies.delete(d.envie) : S.envies.add(d.envie);
    return S.pc ? refreshChoice() : render();
  }
  if (d.pick) {
    S.pickedOff.has(d.pick) ? S.pickedOff.delete(d.pick) : S.pickedOff.add(d.pick);
    return render();
  }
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
  if (el.dataset.leaf) return openTweak(el.dataset.leaf);
  if (el.dataset.filter) {
    S.filter = el.dataset.filter;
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
  if (el.dataset.open && S.byId[el.dataset.open]) return openTweak(el.dataset.open, true);
  if (el.dataset.go) return go(el.dataset.go);
  if (el.dataset.details) {
    const id = el.dataset.details;
    if (S.openDetails.has(id)) S.openDetails.delete(id);
    else {
      S.openDetails.add(id);
      if (S.byId[id]) loadDetails(id);
    }
    return render();
  }
  if (el.dataset.adv) {
    const id = el.dataset.adv;
    S.openAdvanced.has(id) ? S.openAdvanced.delete(id) : S.openAdvanced.add(id);
    return render();
  }
  const actions = {
    recommended: applyRecommended,
    "search-clear": () => search(""),
    "drift-reapply": reapplyDrift,
    "drift-forget": () => api().forget_drift(),
    elevate,
    reboot: askReboot,
    logoff: askLogoff,
    dismiss: () => { S.dismissed = pendingKey();
      render(); },
    explorer: askExplorer,
    hosts: () => api().open_hosts(),
    "repair-all": repairAll,
    "repair-scan": () => { S.repair = null;
      render();
      api().scan_repair(); },
    "choose-apply": () => api().apply_profile(S.picked.filter((id) => !S.pickedOff.has(id))),
    "news-close": () => { S.news = false;
      render();
      api().seen_version(); },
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

async function ignoreRepair(id, ignored) {
  S.ignored = new Set(await api().ignore_repair(id, ignored));
  refreshBilan();
  render();
}

async function askExplorer() {
  const choice = await modal({
    icon: "i-refresh",
    title: "Relancer l'Explorateur ?",
    body: `<p>${esc(nb("Le bureau et la barre des tâches disparaissent quelques secondes. Vos applications et vos documents restent ouverts ; les fenêtres de dossiers se ferment."))}</p>`,
    actions: [["cancel", "Plus tard", "ghost"], ["ok", "Relancer", "primary"]]
  });
  if (choice === "ok") api().restart_explorer();
}

async function applyRecommended() {
  const todo = recommendedTodo();
  if (!todo.length) return;
  const choice = await modal({
    icon: "i-spark",
    title: `Activer ${todo.length} réglage${plural(todo.length)} ?`,
    body: `${recommendedList()}<p class="modal-note">Les valeurs d'origine sont sauvegardées, et chaque réglage s'annule seul dans l'Historique.</p>`,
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
    color: "var(--apricot)",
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
    color: "var(--apricot)",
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
  const notes = [];
  if (ids.includes("recycle_bin")) notes.push("Les fichiers de la corbeille seront supprimés définitivement.");
  if (ids.includes("shader_cache")) notes.push("Fermez vos jeux : leurs caches de shaders seront recréés, et leurs premiers lancements peuvent saccader.");
  if (ids.includes("crash_dumps")) notes.push("Les fichiers de plantage ne pourront plus servir à chercher la cause d'un écran bleu.");
  if (notes.length) {
    const choice = await modal({
      icon: "i-warning",
      color: "var(--apricot)",
      title: "Nettoyer ces fichiers ?",
      body: notes.map((n) => `<p>${esc(nb(n))}</p>`).join(""),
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
  const noteLine = notes.length ? `<p class="modal-note">Laissés de côté : ${esc(notes.join(", "))}.</p>` : "";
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
      `${e.failed} réglage${plural(e.failed)} n'${e.failed > 1 ? "ont" : "a"} pas pu être activé${plural(e.failed)} : voir Historique.`,
      "error");
  } else if (e.action === "import") {
    if (e.ok) toast(`${e.ok} réglage${plural(e.ok)} importé${plural(e.ok)} et activé${plural(e.ok)}.`);
    if (e.failed) toast(
      `${e.failed} réglage${plural(e.failed)} n'${e.failed > 1 ? "ont" : "a"} pas pu être activé${plural(e.failed)} : voir Historique.`,
      "error");
  } else if (e.action === "profile") {
    if (e.ok) toast(`${e.ok} réglage${plural(e.ok)} activé${plural(e.ok)}. Chacun s'annule dans l'Historique.`);
    if (e.failed) toast(`${e.failed} réglage${plural(e.failed)} : échec, voir Historique.`, "error");
  } else if (e.action === "repair") {
    if (e.ok) toast(`${e.ok} réglage${plural(e.ok)} de Windows rétabli${plural(e.ok)}.`);
    if (e.failed) toast(`${e.failed} point${plural(e.failed)} : Windows a refusé, voir Historique.`, "error");
  } else if (e.action === "explorer") {
    e.ok ? toast("Explorateur relancé.") : toast("L'Explorateur n'a pas pu être relancé : reconnectez-vous ou redémarrez le PC.", "error");
  } else if (e.action === "reapply") {
    if (e.ok) toast(`${e.ok} réglage${plural(e.ok)} remis en marche.`);
    if (e.failed) toast(`${e.failed} réglage${plural(e.failed)} : échec, voir Historique.`, "error");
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
    const before = document.activeElement;
    $("#modalIcon").innerHTML = icon(ic);
    $("#modalIcon").style.setProperty("--c", color || "var(--violet-text)");
    $("#modalTitle").textContent = nb(title);
    $("#modalBody").innerHTML = body;
    $("#modalActions").innerHTML = actions.map(([id, label, kind]) =>
      `<button class="btn ${kind}" data-id="${id}">${esc(label)}</button>`).join("");
    wrap.classList.remove("hidden");
    const close = (id) => {
      wrap.classList.add("hidden");
      document.removeEventListener("keydown", onKey);
      if (before && before.isConnected) before.focus({ preventScroll: true });
      resolve(id);
    };
    const onKey = (ev) => {
      if (ev.key === "Escape") return close("cancel");
      if (ev.key !== "Tab") return;
      const items = [...wrap.querySelectorAll("button, input")];
      const next = items.indexOf(document.activeElement) + (ev.shiftKey ? -1 : 1);
      ev.preventDefault();
      items.at(next % items.length).focus();
    };
    document.addEventListener("keydown", onKey);
    $("#modalActions").querySelectorAll("button").forEach((b) => (b.onclick = () => close(b.dataset.id)));
    wrap.onclick = (ev) => { if (ev.target === wrap) close("cancel"); };
    $("#modalActions button:last-child").focus();
  });
}

function toast(text, kind = "ok", delay = kind === "error" ? 6500 : 4000) {
  const el = document.createElement("div");
  el.className = "toast";
  el.style.setProperty("--c", kind === "error" ? "var(--red)" : kind === "info" ? "var(--violet-text)" : "var(--green)");
  el.innerHTML = `${icon(kind === "error" ? "i-warning" : "i-check")}<div>${esc(nb(text))}</div>`;
  $("#toasts").appendChild(el);
  setTimeout(() => { el.classList.add("out");
    setTimeout(() => el.remove(), 320); }, delay);
  return el;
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
  if (sub) sub.textContent = `En cours, ${chrono()}`;
}

/* le bouton du menu : toujours à part, en couleur pleine, avec son état */
function renderLaunch() {
  const b = $("#jeuLaunch");
  if (!b || !S.partie) return;
  const st = S.partie.state;
  b.dataset.state = st;
  b.classList.toggle("current", S.page === "jeu");
  b.querySelector("b").textContent = S.partie.name;
  $("#jeuLaunchSub").textContent = st === "active" ? `En cours, ${chrono()}` : st === "interrupted" ?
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
  const head = `<div class="page-head"><h1>${esc(p.name)}</h1>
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
      ${toggle(on, o.name, `data-popt="${o.id}"`, { disabled: o.locked, title: o.locked ? "Droits administrateur requis" : on ? "Désactiver" : "Activer" })}</div></div></div>`;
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
    lists += `<h2 class="section-title">${esc(g.name)}</h2><p class="jeu-group-text">${esc(nb(g.text))}</p>
      <div class="group">${open.map((a) => {
        const r = running.get(a.id);
        return jeuRow("papp", a.id, a.name, "", r.memory, S.pApps.has(a.id), r.protected,
          r.protected ? `<span class="pill">Conservé : le jeu en dépend</span>` : "");
      }).join("")}</div>`;
  }
  if (scan.others.length) {
    const g = S.partie.groups.find((x) => x.id === "autres");
    lists += `<h2 class="section-title">${esc(g.name)}</h2><p class="jeu-group-text">${esc(nb(g.text))}</p>
      <div class="group">${scan.others.map((o) => jeuRow("pother", o.name, o.title || o.name, o.title ? o.name : "", o.memory,
        S.pOthers.has(o.name), false)).join("")}</div>`;
  }
  if (!lists) lists = `<div class="group"><div class="empty">${icon("i-check")}Aucune application de la liste n'est ouverte.</div></div>`;
  const known = elsewhere.length ? `<p class="hint">${esc(nb(`Également prises en charge quand elles sont ouvertes : ${elsewhere.join(", ")}.`))}</p>` : "";
  const options = `<h2 class="section-title">Pendant la partie</h2><div class="group">${S.partie.options.map(jeuOption).join("")}</div>`;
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
        ; processeur <b data-live="cpu">${live.cpu != null ? fmtPct(live.cpu) : "…"}</b>
        ; <b data-live="processes">${live.processes || "…"}</b> processus</div>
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
    <div class="row-desc">${esc(nb(parts.join(", ") + "."))} ${esc(nb(l.restored && l.restored.length ? `Rétabli : ${l.restored.join(", ")}.` : ""))}</div>${problems}</div></div>`;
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

/* accueil : l'entrée de la priorité au jeu, avec le chiffre qui décide */
function jeuCard() {
  const p = S.partie;
  if (!p) return "";
  const plan = p.state === "idle" ? jeuPlan() : null;
  let figure = "", text, cta;
  if (p.state === "active") {
    figure = `<span data-chrono>${chrono()}</span>`;
    text = "La partie est en cours. Les applications fermées seront rouvertes à la fin.";
    cta = "Voir la partie";
  } else if (p.state === "interrupted") {
    text = "La dernière partie n'a pas été terminée : des réglages restent à rétablir.";
    cta = "Rétablir";
  } else {
    cta = "Préparer la partie";
    if (plan.count) figure = formatSize(plan.memory);
    text = !S.pScan ? "Relevé des applications ouvertes…" : plan.count ?
      `de mémoire utilisée par ${plan.count > 1 ? `${plan.count} applications` : "une application"} à fermer avant de jouer. Tout est rétabli à la fin.` :
      "Rien d'inutile n'est ouvert. Les pauses et réglages de la partie restent disponibles.";
  }
  return `<section class="jeu-card" data-state="${p.state}"><h2>${esc(p.name)}</h2>
    ${figure ? `<div class="jeu-card-figure">${figure}</div>` : ""}<p>${esc(nb(text))}</p>
    <button class="btn" data-go="jeu">${cta}</button></section>`;
}

async function partieStart() {
  const plan = jeuPlan();
  const opts = S.partie.options.filter((o) => S.pOpts[o.id] && !o.locked && ["updates", "search", "power", "priority"].includes(o.id));
  const body = `<p>${plan.count ? `RegTweaker va fermer : <b>${esc(plan.names.join(", "))}</b>.` : "Aucune application ne sera fermée."}</p>
    ${opts.length ? `<p>Pendant la partie :</p><ul>${opts.map((o) => `<li>${esc(nb(o.name))}</li>`).join("")}</ul>` : ""}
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
