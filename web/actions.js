"use strict";
async function navigate(page, pid = state.pid, tab = state.tab) {
  const turn = ++revision;
  clearTimeout(jobTimer);
  const ws = await api("workspace");
  if (turn !== revision) return;
  if (ws.user.role === "ops") {
    const ops = await api("ops");
    if (turn !== revision) return;
    Object.assign(state, {
      ws,
      page: "ops",
      file: null,
      pid: null,
      answer: null,
    });
    opsView(ops);
    return;
  }
  if (ws.user.role === "patient" && page === "patients") page = "file";
  if (page === "ops") page = "home";
  if (!ws.patients.some((p) => p.id === pid)) pid = ws.patients[0]?.id;
  const f = pid ? await api("patients/" + pid) : null;
  if (turn !== revision) return;
  if (state.pid !== pid || state.ws?.user.id !== ws.user.id)
    state.answer = null;
  const vault =
    page === "file" && tab === "documents"
      ? await getVault(ws.user.id, pid)
      : null;
  if (turn !== revision) return;
  Object.assign(state, {
    ws,
    page,
    pid,
    tab,
    file: f,
    vault,
    moreHistory: f?.history.length === 20,
  });
  if (page === "home") homeView();
  if (page === "patients") patientsView();
  if (page === "agenda") agendaView();
  if (page === "file") fileView();
  if (
    page === "file" &&
    tab === "images" &&
    f.images.some((i) => i.status === "queued")
  ) {
    jobTimer = setTimeout(
      () => run(() => navigate("file", pid, "images")),
      850,
    );
  }
}
function modal(title, content) {
  if (dialog.open) dialog.close();
  dialogBody.innerHTML = `<div class="cardhead"><h2>${safe(title)}</h2><button class="quiet" aria-label="Fermer" data-action="close">✕</button></div>${content}<p id="dialog-error" class="error" role="alert"></p>`;
  dialog.showModal();
}
async function run(fn, button) {
  if (button?.disabled) return;
  if (button) button.disabled = true;
  try {
    await fn();
  } catch (e) {
    if (e.status === 401) {
      if (dialog.open) dialog.close();
      ++revision;
      state.ws = null;
      state.answer = null;
      state.vault = null;
      loginView();
    }
    if (dialog.open)
      document.querySelector("#dialog-error").textContent = e.message;
    else inform(e.message || "Impossible de joindre le serveur local.");
  } finally {
    if (button) button.disabled = false;
  }
}
function localTime() {
  const d = new Date();
  return new Date(d.getTime() - d.getTimezoneOffset() * 60000)
    .toISOString()
    .slice(0, 16);
}
function newVisit() {
  const opts = state.ws.patients
    .map(
      (p) =>
        `<option value="${safe(p.id)}" ${p.id === state.pid ? "selected" : ""}>${safe(p.name)}</option>`,
    )
    .join("");
  modal(
    "Nouvelle consultation",
    `<form id="new-visit"><label class="field">Patient<select name="patient">${opts}</select></label><label class="field">Motif<input name="title" required minlength="2" maxlength="120" placeholder="Consultation de suivi"></label><label class="field">Date et heure<input name="scheduled" type="datetime-local" value="${localTime()}" required></label><button class="button">Créer la consultation</button></form>`,
  );
}
async function visitDetails(id) {
  const v = state.ws.agenda.find((x) => x.id === id);
  if (!v) return;
  if (v.status === "validated") {
    const entry = await api("consultations/" + id);
    modal(
      "Consultation validée",
      "<p><strong>" +
        safe(entry.name) +
        "</strong> · " +
        dt(entry.scheduled) +
        '</p><h3 class="gap">' +
        safe(entry.title) +
        '</h3><p class="answer gap">' +
        safe(entry.note || "Aucun compte rendu saisi.") +
        "</p>",
    );
    return;
  }
  const edit = doctor()
    ? `<form id="validate" data-id="${safe(id)}" data-patient="${safe(v.patient)}" data-version="${v.version}"><label class="field">Compte rendu<textarea maxlength="4000" name="note" placeholder="Observations de la consultation"></textarea></label><button class="button">Valider la consultation</button></form>`
    : "";
  modal(
    "Consultation ouverte",
    `<p><strong>${safe(v.name)}</strong> · ${dt(v.scheduled)}</p><p class="gap">${safe(v.title)}</p>${edit}`,
  );
}
function samplePixels() {
  const pixels = [];
  for (let y = 0; y < 32; y++)
    for (let x = 0; x < 32; x++) {
      const d = Math.hypot(x - 15.5, y - 15.5);
      pixels.push(d < 6 ? 180 : d < 11 ? 100 : d < 14 ? 48 : 12);
    }
  return pixels;
}
async function enqueueImage(pixels) {
  await api("patients/" + state.pid + "/images", { pixels });
  inform("Image ajoutée à la file de traitement.");
  await navigate("file", state.pid, "images");
}
async function readImage(file) {
  if (!file) return;
  if (
    !["image/png", "image/jpeg"].includes(file.type) ||
    file.size > 4 * 1024 * 1024
  )
    throw new Error("Choisissez un PNG ou JPEG de moins de 4 Mo.");
  const image = await createImageBitmap(file);
  const canvas = document.createElement("canvas");
  canvas.width = 32;
  canvas.height = 32;
  const ctx = canvas.getContext("2d");
  ctx.drawImage(image, 0, 0, 32, 32);
  image.close();
  const rgba = ctx.getImageData(0, 0, 32, 32).data,
    pixels = [];
  for (let i = 0; i < rgba.length; i += 4)
    pixels.push(
      Math.round(0.299 * rgba[i] + 0.587 * rgba[i + 1] + 0.114 * rgba[i + 2]),
    );
  await enqueueImage(pixels);
}
const actions = {
  login: async () => {
    await api("session", {
      identity:
        document.querySelector("#login-person")?.value || state.identity,
    });
    await navigate("home", null, "history");
  },
  logout: async () => {
    await api("logout", {});
    clearTimeout(toastTimer);
    document.querySelector("#toast").textContent = "";
    ++revision;
    clearTimeout(jobTimer);
    Object.assign(state, {
      ws: null,
      pid: null,
      file: null,
      answer: null,
      vault: null,
      filter: "all",
    });
    loginView();
  },
  morehistory: async () => {
    const guard = revision,
      rows = await api(
        "patients/" +
          state.pid +
          "/history?after=" +
          encodeURIComponent(state.file.history.at(-1).consult),
      );
    if (guard !== revision) return;
    state.file.history.push(...rows);
    state.moreHistory = rows.length === 20;
    fileView();
  },
  close: () => dialog.close(),
  newvisit: newVisit,
  agenda: () => navigate("agenda"),
  patients: () => navigate("patients"),
  readings: () => navigate("file", state.pid, "measures"),
  refresh: () => navigate(state.page),
  sampleimage: () => enqueueImage(samplePixels()),
  chooseimage: () => document.querySelector("#imagefile").click(),
  measure: () =>
    modal(
      "Simuler un relevé du capteur",
      `<form id="measure"><label class="field">Grandeur<select name="kind"><option value="pulse">Fréquence cardiaque (bpm)</option><option value="glucose">Glycémie (g/L)</option></select></label><label class="field">Valeur<input type="number" name="value" step="any" value="73" required></label><button class="button">Transmettre le relevé</button></form>`,
    ),
};
document.addEventListener("click", (event) => {
  const b = event.target.closest("button");
  if (!b) return;
  const d = b.dataset;
  if (d.role) {
    state.identity = d.role;
    loginView();
    return;
  }
  if (d.page) run(() => navigate(d.page));
  else if (d.tab) run(() => navigate("file", state.pid, d.tab));
  else if (d.patient) run(() => navigate("file", d.patient, "history"));
  else if (d.filter) {
    state.filter = d.filter;
    agendaView();
  } else if (d.visit) run(() => visitDetails(d.visit), b);
  else if (d.channel)
    run(async () => {
      await api("ops/channel", { online: d.channel === "on" });
      await navigate("ops");
    }, b);
  else if (d.action && actions[d.action]) run(actions[d.action], b);
});
document.addEventListener("input", (event) => {
  if (event.target.id === "search") {
    const q = event.target.value.toLocaleLowerCase("fr");
    document.querySelector("#patient-list").innerHTML =
      state.ws.patients
        .filter((p) => p.name.toLocaleLowerCase("fr").includes(q))
        .map(patientRow)
        .join("") || empty("Aucun dossier correspondant.");
  }
});
document.addEventListener("change", (event) => {
  if (event.target.id === "imagefile")
    run(() => readImage(event.target.files[0]));
  if (event.target.name === "kind" && event.target.form?.id === "measure")
    event.target.form.elements.value.value =
      event.target.value === "glucose" ? "1.02" : "73";
});
document.addEventListener("submit", (event) => {
  const form = event.target;
  event.preventDefault();
  const data = Object.fromEntries(new FormData(form));
  run(async () => {
    if (form.id === "new-visit") {
      await api("patients/" + data.patient + "/visits", {
        title: data.title,
        scheduled: new Date(data.scheduled).toISOString(),
      });
      dialog.close();
      await navigate("file", data.patient, "history");
      inform("Consultation créée.");
    } else if (form.id === "validate") {
      const pid = form.dataset.patient;
      await api("consultations/" + form.dataset.id + "/validate", {
        version: Number(form.dataset.version),
        note: data.note,
      });
      dialog.close();
      await navigate("file", pid, "history");
      inform("Consultation validée. Mise à jour de l’historique en cours.");
      const seen = revision;
      setTimeout(() => {
        if (revision === seen && !dialog.open)
          run(() => navigate("file", pid, "history"));
      }, 900);
    } else if (form.id === "measure") {
      await api("patients/" + state.pid + "/simulate", {
        kind: data.kind,
        value: Number(data.value),
      });
      dialog.close();
      await navigate("file", state.pid, "measures");
      inform("Relevé transmis.");
    } else if (form.id === "document") {
      await sendDocument(data.text);
      await navigate("file", state.pid, "documents");
      inform("Document partagé.");
    } else if (form.id === "ask") {
      const seen = revision;
      const answer = await api("patients/" + state.pid + "/assistant", {
        question: data.question,
      });
      if (seen !== revision) return;
      state.answer = answer;
      fileView();
      document.querySelector("[name=question]").value = data.question;
    }
  }, event.submitter);
});
run(async () => {
  try {
    await navigate("home");
  } catch (e) {
    if (e.status !== 401) throw e;
    loginView();
  }
});
