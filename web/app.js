"use strict";
const root = document.querySelector("#app");
const dialog = document.querySelector("#dialog");
const dialogBody = document.querySelector("#dialog-content");
const state = {
  ws: null,
  file: null,
  pid: null,
  page: "home",
  tab: "history",
  filter: "all",
  identity: "dr-lina",
  answer: null,
};
let revision = 0,
  toastTimer,
  jobTimer;
const people = [
  ["dr-lina", "Praticien", "Dr Lina Mansour", "LM"],
  ["p01", "Patient", "Nour Ben Salem", "NB"],
  ["ops", "Exploitation", "Événements et supervision", "EX"],
];
const symbols = {
  home: "M3 11L12 3L21 11M5 10V21H10V15H14V21H19V10",
  person: "M16 8A4 4 0 1 1 8 8A4 4 0 1 1 16 8M4 21Q4 14 12 14Q20 14 20 21",
  calendar: "M4 5H20V21H4ZM4 10H20M8 3V7M16 3V7",
  heart: "M2 12H6L9 5L13 19L16 12H22",
  check: "M4 12L9 17L20 6",
  exit: "M10 4H4V20H10M10 12H22M18 8L22 12L18 16",
  files: "M3 6H10L12 8H21V20H3Z",
  settings: "M3 7H21M3 17H21M8 4V10M16 14V20",
};
const icon = (name) =>
  `<canvas class="icon" width="38" height="38" data-icon="${name}" aria-hidden="true"></canvas>`;
const brand = (dark = false) =>
  `<div class="brand ${dark ? "brand-dark" : ""}"><i class="brandmark" aria-hidden="true"></i>SmartHealth</div>`;
const safe = (v) =>
  String(v ?? "").replace(
    /[&<>"']/g,
    (s) =>
      ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[
        s
      ],
  );
const initials = (name) =>
  (name || "")
    .split(" ")
    .filter((x) => x !== "Dr")
    .map((x) => x[0])
    .slice(0, 2)
    .join("");
const avatar = (name, idx = 0) =>
  `<span class="avatar av${idx % 4}">${safe(initials(name))}</span>`;
const day = (s, long = false) =>
  new Date(s).toLocaleDateString(
    "fr-FR",
    long
      ? { weekday: "long", day: "numeric", month: "long" }
      : { day: "numeric", month: "short" },
  );
const clock = (s) =>
  new Date(s).toLocaleTimeString("fr-FR", {
    hour: "2-digit",
    minute: "2-digit",
  });
const dt = (s) => day(s) + " · " + clock(s);
const fmt = (v) =>
  Number(v).toLocaleString("fr-FR", { maximumFractionDigits: 2 });
const doctor = () => state.ws?.user.role === "doctor";
const activeList = () =>
  state.ws.agenda
    .filter((x) => x.status === "open")
    .sort((a, b) => a.scheduled.localeCompare(b.scheduled));
const badge = (s) =>
  `<span class="pill ${s === "open" ? "open" : ""}">${s === "open" ? "À valider" : "Validée"}</span>`;
const empty = (t) => `<p class="empty">${safe(t)}</p>`;
function inform(message) {
  clearTimeout(toastTimer);
  const el = document.querySelector("#toast");
  el.textContent = message;
  toastTimer = setTimeout(() => (el.textContent = ""), 4200);
}
async function api(path, body) {
  const res = await fetch("/api/" + path, {
    method: body === undefined ? "GET" : "POST",
    headers: body === undefined ? {} : { "Content-Type": "application/json" },
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  const data = await res.json();
  if (!res.ok) {
    const e = new Error(data.error || "Requête impossible.");
    e.status = res.status;
    throw e;
  }
  return data;
}
function paint() {
  document.querySelectorAll("[data-icon]").forEach((el) => {
    const ctx = el.getContext("2d");
    ctx.setTransform(38 / 24, 0, 0, 38 / 24, 0, 0);
    ctx.clearRect(0, 0, 24, 24);
    ctx.lineWidth = 1.65;
    ctx.lineJoin = "round";
    ctx.lineCap = "round";
    ctx.strokeStyle = getComputedStyle(el).color;
    ctx.stroke(new Path2D(symbols[el.dataset.icon]));
  });
  document.querySelectorAll("canvas[data-chart]").forEach((el) => {
    const samples = (state.file?.measures || [])
      .filter((x) => x.kind === el.dataset.chart)
      .slice(0, 12)
      .reverse();
    const w = Math.max(200, el.clientWidth),
      h = 110,
      dpr = window.devicePixelRatio || 1;
    el.width = w * dpr;
    el.height = h * dpr;
    const c = el.getContext("2d");
    c.scale(dpr, dpr);
    const points = samples.map((s) => s.value);
    c.strokeStyle = "#bfd3c3";
    c.lineWidth = 1;
    for (let i = 0; i < 3; i++) {
      c.beginPath();
      c.moveTo(0, 12 + i * 40);
      c.lineTo(w, 12 + i * 40);
      c.stroke();
    }
    if (!points.length) return;
    const min = Math.min(...points),
      span = Math.max(
        Math.max(...points) - min,
        el.dataset.chart === "glucose" ? 0.1 : 4,
      );
    const coords = points.map((p, i) => [
      5 + (i * (w - 10)) / Math.max(1, points.length - 1),
      85 - ((p - min) * 65) / span,
    ]);
    c.beginPath();
    coords.forEach(([x, y], i) => (i ? c.lineTo(x, y) : c.moveTo(x, y)));
    c.strokeStyle = "#27785d";
    c.lineWidth = 2.5;
    c.lineJoin = "round";
    c.stroke();
    const [x, y] = coords.at(-1);
    c.beginPath();
    c.arc(x, y, 4, 0, 7);
    c.fillStyle = "#27785d";
    c.fill();
  });
  const wave = document.querySelector(".wave");
  if (wave) {
    const c = wave.getContext("2d");
    c.strokeStyle = "#a8dba9";
    c.lineWidth = 2.5;
    c.lineJoin = "round";
    const p = new Path2D(
      "M0 64H70Q85 64 93 57Q100 50 110 64H148L159 78L173 22L185 94L196 61H240Q254 46 267 59L278 64H350L364 76L379 25L390 86L400 63H520",
    );
    c.stroke(p);
  }
}
window.addEventListener("resize", paint);
function loginView() {
  const selected = people.find((x) => x[0] === state.identity) || people[0];
  const identities =
    selected[0] === "dr-lina"
      ? [
          ["dr-lina", "Dr Lina Mansour"],
          ["dr-idris", "Dr Idris Amri"],
        ]
      : selected[0] === "p01"
        ? [
            ["p01", "Nour Ben Salem"],
            ["p02", "Adam Trabelsi"],
            ["p03", "Inès Haddad"],
            ["p04", "Sami Gharbi"],
          ]
        : [];
  const chooser = identities.length
    ? '<label class="field">Identité de démonstration<select id="login-person">' +
      identities
        .map(([id, name]) => '<option value="' + id + '">' + name + "</option>")
        .join("") +
      "</select></label>"
    : "";
  root.innerHTML = `<main class="login"><aside class="login-story">${brand()}<section><p class="kicker">Télémédecine connectée</p><h2>Valider une consultation, même sans SMS.</h2><p>Simulez une panne dans le profil Exploitation. Passez au profil Praticien pour valider une consultation, puis retrouvez-la dans l’historique du patient.</p></section><canvas class="wave" width="520" height="110" aria-hidden="true"></canvas></aside><section class="login-main"><p class="kicker">SmartHealth · Démonstration locale</p><h1>Ouvrir une session</h1><p class="muted">Choisissez un profil pour explorer les dossiers fictifs.</p><div class="roles">${people.map((p, i) => `<button class="role ${selected[0] === p[0] ? "sel" : ""}" data-role="${p[0]}" aria-pressed="${selected[0] === p[0]}"><span class="avatar av${i}">${p[3]}</span><span><strong>${p[1]}</strong><small>${p[2]}</small></span><span class="check" aria-hidden="true">${selected[0] === p[0] ? "✓" : ""}</span></button>`).join("")}</div>${chooser}<button class="button" data-action="login">Accéder à mon espace →</button></section></main>`;
  paint();
}
const pageNames = {
  home: "Vue d’ensemble",
  patients: "Dossiers patients",
  agenda: "Consultations",
  file: "Dossier patient",
  ops: "Exploitation",
};
const navButton = (key, name, ico) =>
  `<button class="nav ${state.page === key || (key === "patients" && state.page === "file") ? "active" : ""}" data-page="${key}">${icon(ico)}${name}</button>`;
function frame(body) {
  const u = state.ws.user,
    isOps = u.role === "ops",
    roleName = isOps ? "Exploitation" : doctor() ? "Praticien" : "Patient";
  const nav = isOps
    ? navButton("ops", "Supervision", "settings")
    : navButton("home", "Vue d’ensemble", "home") +
      navButton(
        "patients",
        doctor() ? "Dossiers patients" : "Mon dossier",
        "files",
      ) +
      navButton("agenda", "Consultations", "calendar");
  root.innerHTML = `<div class="shell"><aside class="rail">${brand()}<nav class="navs" aria-label="Navigation">${nav}</nav><button class="profile" data-action="logout" title="Changer de profil">${avatar(u.name, 1)}<span>${safe(u.name)}<small>Changer de profil</small></span>${icon("exit")}</button></aside><section class="workspace"><header class="bar"><span>Espace ${roleName.toLowerCase()} <span class="trail"> / <b>${pageNames[state.page]}</b></span></span><span><i class="dot"></i>Session locale</span></header><main>${body}</main></section></div>`;
  paint();
}
const title = (k, h, sub = "", action = "") =>
  `<div class="titlebar"><div><p class="kicker">${safe(k)}</p><h1>${safe(h)}</h1>${sub ? `<p class="sub">${safe(sub)}</p>` : ""}</div>${action}</div>`;
const button = (text, act, cls = "button") =>
  `<button class="${cls}" data-action="${act}">${safe(text)}</button>`;
const cardHead = (name, action = "") =>
  `<div class="cardhead"><h2>${safe(name)}</h2>${action}</div>`;
const stat = (ico, value, label) =>
  `<div class="stat"><span class="iconbox">${icon(ico)}</span><div><span class="val">${safe(value)}</span><small>${safe(label)}</small></div></div>`;
function visitRow(v, i) {
  return `<button class="item" data-visit="${safe(v.id)}">${avatar(v.name, i)}<span><strong>${safe(v.name)}</strong><small>${safe(v.title)} · ${dt(v.scheduled)}</small></span><span class="end">${badge(v.status)}</span><span class="arrow" aria-hidden="true">›</span></button>`;
}
function trend(kind = "pulse") {
  const m = (state.file?.measures || []).filter((x) => x.kind === kind),
    last = m[0],
    label = kind === "pulse" ? "Fréquence cardiaque" : "Glycémie";
  if (!last) return empty("Aucun relevé pour ce capteur.");
  return `<div class="meta"><strong>${label}</strong><span>${dt(last.measured)}</span></div><div class="figval">${fmt(last.value)} <small>${kind === "pulse" ? "bpm" : "g/L"}</small></div><canvas class="chart" data-chart="${kind}" aria-label="${safe(label)} : ${m
    .slice(0, 12)
    .reverse()
    .map((v) => fmt(v.value))
    .join(
      ", ",
    )}" role="img"></canvas><div class="meta"><span>${dt(m[Math.min(11, m.length - 1)].measured)}</span><span>Dernier relevé</span></div>`;
}
function homeView() {
  const u = state.ws.user,
    agenda = state.ws.agenda,
    open = activeList(),
    p = state.file?.patient;
  const dayText = day(new Date(), true);
  frame(
    title(
      dayText,
      doctor()
        ? "Bonjour, Dr " + u.name.split(" ").at(-1) + "."
        : "Bonjour, " + u.name.split(" ")[0] + ".",
      doctor()
        ? "Votre activité de suivi et les dossiers de vos patients."
        : "Vos rendez-vous, vos mesures et votre historique.",
      doctor() ? button("＋  Consultation", "newvisit") : "",
    ) +
      `<div class="stats">${stat("person", state.ws.patients.length, doctor() ? "Dossiers suivis" : "Dossier personnel")}${stat("calendar", open.length, "Consultations ouvertes")}${stat("check", agenda.length - open.length, "Consultations validées")}</div><div class="cols"><div><article class="card">${cardHead("Consultations ouvertes", button("Tout voir →", "agenda", "link"))}${open.slice(0, 5).map(visitRow).join("") || empty("Aucune consultation ouverte.")}</article><article class="card">${cardHead("Dossiers patients", button("Parcourir →", "patients", "link"))}${state.ws.patients.map(patientRow).join("")}</article></div><div>${p ? `<article class="card feature"><p class="kicker">Télémesures</p>${cardHead(p.name)}${trend()}<div class="actions">${button("Ouvrir les relevés →", "readings", "link")}</div></article>` : ""}</div></div>`,
  );
}
function patientRow(p, i) {
  return `<button class="item" data-patient="${safe(p.id)}">${avatar(p.name, i)}<span><strong>${safe(p.name)}</strong><small>Dossier ${safe(p.id.toUpperCase())}</small></span><span class="end arrow">›</span></button>`;
}
function patientsView() {
  frame(
    title("Dossiers", "Dossiers patients") +
      `<article class="card"><label class="field">Rechercher un patient<input id="search" type="search" placeholder="Nom du patient"></label><div id="patient-list">${state.ws.patients.map(patientRow).join("")}</div></article>`,
  );
}
function agendaView() {
  const filtered = state.ws.agenda.filter(
    (v) => state.filter === "all" || v.status === state.filter,
  );
  frame(
    title(
      "Suivi clinique",
      "Consultations",
      "",
      doctor() ? button("＋  Consultation", "newvisit") : "",
    ) +
      `<div class="tabs">${[
        ["all", "Toutes"],
        ["open", "À valider"],
        ["validated", "Validées"],
      ]
        .map(
          ([k, l]) =>
            `<button data-filter="${k}" class="${state.filter === k ? "active" : ""}">${l}</button>`,
        )
        .join(
          "",
        )}</div><article class="card">${filtered.map(visitRow).join("") || empty("Aucune consultation dans cette vue.")}</article>`,
  );
}
function sources() {
  const a = state.answer;
  if (!a) return "";
  return `<div class="gap"><p class="kicker">${safe(a.mode)}</p><p class="answer">${safe(a.answer)}</p><h3 class="gap">Sources du dossier et du corpus</h3>${a.sources.map((s) => `<details class="source"><summary>[${safe(s.id)}] ${safe(s.title)}</summary><p>${safe(s.text)}</p></details>`).join("") || empty("Aucune source correspondante.")}</div>`;
}
function fileContent() {
  const f = state.file,
    role = doctor();
  if (state.tab === "documents") return vaultView();
  if (state.tab === "history") {
    const open = activeList().filter((x) => x.patient === state.pid);
    return `<div class="cols"><div><article class="card">${cardHead("Consultations ouvertes")}${open.map(visitRow).join("") || empty("Aucune consultation ouverte.")}</article><article class="card">${cardHead("Historique validé", button("Actualiser", "refresh", "link"))}${f.history.map((h) => `<details class="source"><summary>${safe(h.title)} · ${day(h.scheduled)}</summary><p>${safe(h.practitioner)} · ${safe(h.note || "Aucun compte rendu saisi.")}</p></details>`).join("") || empty("L’historique est vide.")}${state.moreHistory ? button("Charger la suite", "morehistory", "link") : ""}</article></div><article class="card feature">${cardHead("Suivi à distance")}<p>${safe(f.patient.brief)}</p><p class="footnote">${f.notifications.length ? "Dernière notification locale : " + dt(f.notifications[0].created) : "Aucune notification locale reçue."}</p></article></div>`;
  }
  if (state.tab === "measures") {
    return `<div class="cols"><div><article class="card feature">${cardHead("Fréquence cardiaque")}${trend("pulse")}</article><article class="card">${cardHead("Glycémie")}${trend("glucose")}</article></div><article class="card">${cardHead("Relevés récents", role ? button("＋ Relevé", "measure", "link") : "")}<div class="tablewrap"><table><thead><tr><th>Mesure</th><th>Valeur</th><th>Heure</th></tr></thead><tbody>${f.measures
      .slice(0, 14)
      .map(
        (m) =>
          `<tr><td>${m.kind === "pulse" ? "Pouls" : "Glycémie"}</td><td>${fmt(m.value)} ${m.kind === "pulse" ? "bpm" : "g/L"}</td><td>${dt(m.measured)}</td></tr>`,
      )
      .join("")}</tbody></table></div></article></div>`;
  }
  if (state.tab === "assistant") {
    return `<article class="card">${cardHead("Assistant du dossier")}<form id="ask"><label class="field">Question sur le dossier<textarea name="question" maxlength="400" required>Résumer les dernières mesures et la consultation du patient.</textarea></label><button class="button">Préparer la synthèse</button></form><p class="footnote">Lecture des extraits autorisés via MCP. La synthèse reste soumise à la relecture du praticien.</p>${sources()}</article>`;
  }
  return `<article class="card">${cardHead("Analyse d’image")}${role ? `<p>Le travailleur local calcule les dimensions et les niveaux de gris d’une miniature de 32 × 32 pixels.</p><div class="actions">${button("Analyser l’image fictive", "sampleimage")}${button("Choisir une image…", "chooseimage", "ghost")}<input type="file" id="imagefile" accept="image/png,image/jpeg" hidden></div>` : ""}<div class="gap">${
    f.images
      .map((job) => {
        const r = job.result ? JSON.parse(job.result) : null;
        return `<div class="source"><strong>${r ? "Analyse terminée" : "Analyse en attente"} · ${dt(job.created)}</strong><p>${r ? `${r.width} × ${r.height} px · Gris moyen ${fmt(r.mean)} · Plage ${r.min}–${r.max}` : "En file de traitement."}</p></div>`;
      })
      .join("") || empty("Aucune analyse pour ce dossier.")
  }</div></article>`;
}
function fileView() {
  const f = state.file;
  if (!f) return;
  const tabs = [
    ["history", "Historique"],
    ["measures", "Télémesures"],
    ...(doctor() ? [["assistant", "Assistant"]] : []),
    ["images", "Imagerie"],
    ["documents", "Documents"],
  ];
  frame(
    title(
      "Dossier " + f.patient.id.toUpperCase(),
      f.patient.name,
      "Né(e) le " +
        new Date(f.patient.birth + "T12:00").toLocaleDateString("fr-FR"),
      doctor() ? button("＋  Consultation", "newvisit") : "",
    ) +
      `<div class="tabs">${tabs.map(([k, l]) => `<button data-tab="${k}" class="${state.tab === k ? "active" : ""}">${l}</button>`).join("")}</div>${fileContent()}`,
  );
}
function opsView(data) {
  const pending = data.deliveries
    .filter((x) => x.status !== "done")
    .reduce((a, b) => a + b.n, 0);
  frame(
    title(
      "Supervision",
      "Exploitation locale",
      "",
      button("Actualiser", "refresh", "ghost"),
    ) +
      `<div class="stats">${stat("check", data.events, "Validations publiées ou en attente")}${stat("calendar", pending, "Livraisons en attente ou en échec")}${stat("heart", fmt(data.latency) + " ms", "Latence HTTP p95 · 200 requêtes")}</div><div class="cols"><article class="card">${cardHead("Traces HTTP")}<div class="tablewrap"><table><thead><tr><th>Opération</th><th>Code</th><th>Durée</th></tr></thead><tbody>${data.traces.map((t) => `<tr title="${safe(t.trace)}"><td>${safe(t.route)}</td><td>${t.status}</td><td>${fmt(t.ms)} ms</td></tr>`).join("")}</tbody></table></div></article><div><article class="card feature">${cardHead("Canal SMS simulé")}<p>État actuel · <strong>${data.online ? "Disponible" : "En panne"}</strong></p><div class="actions"><button class="button" data-channel="${data.online ? "off" : "on"}">${data.online ? "Simuler une panne" : "Rétablir et relancer"}</button></div></article><article class="card">${cardHead("Abonnés au bus")}${data.deliveries.map((d) => `<p>${d.subscriber === "sms" ? "Notification" : "Historique"} · ${{ waiting: "En attente", failed: "En échec", done: "Livrée" }[d.status]} · ${d.n}</p>`).join("") || empty("Aucun événement à livrer.")}</article><article class="card">${cardHead("Journal d’audit")}${data.audits
        .slice(0, 5)
        .map((a) => `<p>${safe(a.action)} · ${safe(a.outcome)}</p>`)
        .join("")}</article></div></div>`,
  );
}
