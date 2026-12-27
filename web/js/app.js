/* Pile Design Suite v3.0 - frontend logic
   Calls the FastAPI bridge (/api/index) which drives the UNCHANGED v2.7 engine.
   Golden sample = verified Excel methodology case:
   O600 x 8.0 m, shaft UCS 1500 kPa, toe UCS 1590 kPa -> Qu 3606.4 kN, FoS 2.004. */
"use strict";

const KN_PER_TON = 9.80665;
const API_BASE = new URLSearchParams(location.search).get("api") || "";

const $ = (id) => document.getElementById(id);
const num = (id) => {
  const v = parseFloat($(id).value);
  return isFinite(v) ? v : 0;
};
const txt = (id) => $(id).value.trim();

/* ---------------------------------------------------------------- state ---- */
let layers = [];
let lastResult = null;
let lastStudy = null;
let lastReport = null;

const TYPE_EN = { sand: "Sand", clay: "Clay", rock: "Rock" };
/* The Streamlit app stores the soil type in Arabic; project JSON files keep
   those values so files stay interchangeable between both frontends. */
const TYPE_TO_FILE = { sand: "رمل", clay: "طين", rock: "صخر" };
const TYPE_FROM_FILE = { "رمل": "sand", "طين": "clay", "صخر": "rock",
                         sand: "sand", clay: "clay", rock: "rock" };
const METHOD_TO_FILE = { min_all: "Comparative - minimum of all (Excel)", adhesion: "Simple Adhesion (α)",
                         williams: "Williams & Pells", rosenberg: "Rosenberg & Journeaux" };
const METHOD_FROM_FILE = { "Comparative - minimum of all (Excel)": "min_all", "Simple Adhesion (α)": "adhesion",
                           "Williams & Pells": "williams", "Rosenberg & Journeaux": "rosenberg" };

/* -------------------------------------------------------------- helpers ---- */
function fmtForce(kn, decimals = 1) {
  const mode = $("set-force-unit").value;
  if (mode === "kN") return fmt(kn, decimals) + " kN";
  if (mode === "both") return fmt(kn / KN_PER_TON, decimals) + " t (" + fmt(kn, 0) + " kN)";
  return fmt(kn / KN_PER_TON, decimals) + " t";
}
function fmt(v, d = 1) {
  return v.toLocaleString("en-US", { minimumFractionDigits: d, maximumFractionDigits: d });
}
function badge(pass) {
  return `<span class="${pass ? "pass" : "fail"}">${pass ? "PASS" : "FAIL"}</span>`;
}

/* -------------------------------------------------------- layers table ---- */
function blankLayer(type = "clay") {
  const base = { name: "Layer", type, top: 0, bottom: 5, gamma: 18, strength: 60,
                 coef: 0.65, es: 18000, alpha_rock: null, rqd: null,
                 compressible: false, beta_dnd: null,
                 k_py: null, eps50: null, J: null, clay_model: "auto" };
  if (type === "sand") Object.assign(base, { gamma: 17, strength: 30, coef: 50, es: 15000 });
  if (type === "rock") Object.assign(base, { gamma: 24, strength: 5, coef: 30, es: 200000, alpha_rock: 0.4, rqd: 0.9 });
  return base;
}

function renderLayers() {
  const body = $("layers-body");
  body.innerHTML = "";
  layers.forEach((lyr, i) => {
    const tr = document.createElement("tr");
    const numCell = (key, step) =>
      `<input type="number" step="${step}" value="${lyr[key] ?? ""}" data-i="${i}" data-k="${key}">`;
    tr.innerHTML = `
      <td class="name-cell"><input type="text" value="${lyr.name}" data-i="${i}" data-k="name"></td>
      <td><select data-i="${i}" data-k="type">
        ${Object.keys(TYPE_EN).map(t => `<option value="${t}" ${t === lyr.type ? "selected" : ""}>${TYPE_EN[t]}</option>`).join("")}
      </select></td>
      <td>${numCell("top", "0.1")}</td><td>${numCell("bottom", "0.1")}</td>
      <td>${numCell("gamma", "0.5")}</td><td>${numCell("strength", "0.1")}</td>
      <td>${numCell("coef", "0.05")}</td><td>${numCell("es", "1000")}</td>
      <td>${numCell("alpha_rock", "0.05")}</td><td>${numCell("rqd", "0.05")}</td>
      <td><input type="checkbox" data-i="${i}" data-k="compressible" title="Compressible layer for the downdrag (Fellenius) check" ${lyr.compressible ? "checked" : ""}></td>
      <td><button class="del" type="button" data-del="${i}" title="Remove layer">×</button></td>`;
    body.appendChild(tr);
  });
  body.querySelectorAll("input, select").forEach(el => {
    el.addEventListener("change", () => {
      const i = +el.dataset.i, k = el.dataset.k;
      if (el.type === "checkbox") { layers[i][k] = el.checked; scheduleStudyRefresh(); return; }
      let v = el.value;
      if (k !== "name") v = v === "" ? null : parseFloat(v);
      layers[i][k] = k === "name" ? el.value : v;
      if (k === "type") { renderLayers(); }
    });
  });
  body.querySelectorAll(".del").forEach(el => {
    el.addEventListener("click", () => { layers.splice(+el.dataset.del, 1); renderLayers(); scheduleStudyRefresh(); });
  });
  renderPyOverrides();
}

/* --------------------------------------- p-y overrides + method UI (T3) ---- */
function updatePyUI() {
  const fd = $("set-lateral-method").value !== "reese_matlock";
  $("py-advanced").hidden = !fd;
  $("py-overrides-card").hidden = !fd;
}

function renderPyOverrides() {
  const body = $("py-overrides-body");
  if (!body) return;
  body.innerHTML = "";
  layers.forEach((lyr, i) => {
    const isSand = lyr.type === "sand", isClay = lyr.type === "clay";
    const numPy = (key, step) =>
      `<input type="number" step="${step}" value="${lyr[key] ?? ""}" data-i="${i}" data-k="${key}" placeholder="auto">`;
    const dim = `<span class="dim">—</span>`;
    const tr_html = `<td class="name-cell">${lyr.name} <small>(${TYPE_EN[lyr.type]})</small></td>` +
      `<td>${isSand ? numPy("k_py", "0.5") : dim}</td>` +
      `<td>${isClay ? numPy("eps50", "0.001") : dim}</td>` +
      `<td>${isClay ? numPy("J", "0.05") : dim}</td>` +
      `<td>${isClay ? `<select data-i="${i}" data-k="clay_model">
          ${["auto", "matlock", "welch_reese"].map(m =>
            `<option value="${m}" ${(lyr.clay_model || "auto") === m ? "selected" : ""}>${m === "auto" ? "auto (c_u rule)" : m === "matlock" ? "Matlock (1/3)" : "Welch & Reese (1/4)"}</option>`).join("")}
        </select>` : dim}</td>`;
    const tr = document.createElement("tr");
    tr.innerHTML = tr_html;
    body.appendChild(tr);
  });
  body.querySelectorAll("input, select").forEach(el => {
    el.addEventListener("change", () => {
      const i = +el.dataset.i, k = el.dataset.k;
      let v = el.value;
      if (k === "clay_model") { layers[i][k] = v; return; }
      v = v === "" ? null : parseFloat(v);
      layers[i][k] = v;
    });
  });
}

/* ------------------------------------------------------------- payload ---- */
function collectPayload() {
  return {
    project: { name: txt("proj-name"), job_number: txt("proj-job") },
    geometry: { dia: num("geo-dia"), length: num("geo-length"), cut_off: num("geo-cutoff"),
                ground: num("geo-ground"), gwt: num("geo-gwt"), cover: num("geo-cover"),
                exposed_length_m: num("geo-exposed"), scour_depth_m: num("geo-scour") },
    loads: { vertical: num("load-vertical"), tension: num("load-tension"), horizontal: num("load-horizontal") },
    reinf: { bar_dia: num("reinf-bar-dia"), num_bars: num("reinf-num"),
             stirrup_dia: num("reinf-stirrup-dia"), stirrup_sp: num("reinf-stirrup-sp"),
             fyv: $("reinf-fyv").value ? parseFloat($("reinf-fyv").value) : null },
    settings: { fcu: num("conc-fcu"), fy: num("conc-fy"), fos_geotech: num("set-fos"),
                nh: num("set-nh"), rho_min: num("set-rho"), socket_mode: $("set-socket").checked,
                gulf_lateral: $("set-gulf").checked,
                head_type: $("set-head").value,
                uplift_upgrades: $("set-uplift").checked,
                gamma_concrete: num("set-gamma-c"),
                xi_sand: num("set-xi-sand"),
                xi_clay: num("set-xi-clay"),
                tau_cone: num("set-tau-cone"),
                slenderness_check: $("set-slender").checked,
                downdrag_check: $("set-downdrag").checked,
                downdrag_beta_method: $("set-downdrag-beta").checked,
                d_agg_mm: num("set-d-agg"),
                crack_limit_mm: num("set-crack-limit"),
                quc_unit: $("set-quc-unit").value, quc_toe: num("set-quc-toe"),
                rock_method: $("set-rock-method").value,
                lateral_method: $("set-lateral-method").value,
                py_cyclic: $("set-py-cyclic").checked },
    layers: layers.map(l => ({ ...l })),
  };
}

function applyPayload(p) {
  $("proj-name").value = p.project?.name ?? "";
  $("proj-job").value = p.project?.job_number ?? "";
  const g = p.geometry || {};
  $("geo-dia").value = g.dia ?? 600; $("geo-length").value = g.length ?? 8;
  $("geo-exposed").value = g.exposed_length_m ?? 0; $("geo-scour").value = g.scour_depth_m ?? 0;
  $("geo-cutoff").value = g.cut_off ?? 0; $("geo-ground").value = g.ground ?? 0;
  $("geo-gwt").value = g.gwt ?? -1.9; $("geo-cover").value = g.cover ?? 75;
  const ld = p.loads || {};
  $("load-vertical").value = ld.vertical ?? 0; $("load-tension").value = ld.tension ?? 0;
  $("load-horizontal").value = ld.horizontal ?? 0;
  const r = p.reinf || {};
  $("reinf-bar-dia").value = r.bar_dia ?? 16; $("reinf-num").value = r.num_bars ?? 10;
  $("reinf-stirrup-dia").value = r.stirrup_dia ?? 8; $("reinf-stirrup-sp").value = r.stirrup_sp ?? 150;
  $("reinf-fyv").value = r.fyv ?? "";
  const s = p.settings || {};
  $("set-fos").value = s.fos_geotech ?? 2.5; $("set-nh").value = s.nh ?? 5;
  $("set-rho").value = s.rho_min ?? 0.4; $("set-socket").checked = !!s.socket_mode;
  $("set-gulf").checked = !!s.gulf_lateral;
  $("set-head").value = s.head_type ?? "fixed";
  $("set-uplift").checked = !!s.uplift_upgrades;
  $("set-gamma-c").value = s.gamma_concrete ?? 24;
  $("set-xi-sand").value = s.xi_sand ?? 0.75;
  $("set-xi-clay").value = s.xi_clay ?? 1.0;
  $("set-tau-cone").value = s.tau_cone ?? 0;
  $("set-slender").checked = s.slenderness_check ?? false;
  $("set-downdrag").checked = s.downdrag_check ?? false;
  $("set-downdrag-beta").checked = s.downdrag_beta_method ?? false;
  $("set-d-agg").value = s.d_agg_mm ?? 20;
  $("set-crack-limit").value = String(s.crack_limit_mm ?? 0.30);
  $("set-quc-unit").value = s.quc_unit ?? "MPa"; $("set-quc-toe").value = s.quc_toe ?? 0;
  $("set-rock-method").value = s.rock_method ?? "min_all";
  $("set-lateral-method").value = s.lateral_method ?? "reese_matlock";
  $("set-py-cyclic").checked = !!s.py_cyclic;
  layers = (p.layers || []).map(l => ({ ...l }));
  renderLayers();
  updatePyUI();
}

/* ------------------------------------------------- sample / import / export ---- */
const SAMPLE = {
  project: { name: "Excel Reference - Pile 600x8m", job_number: "J-2026-001" },
  geometry: { dia: 600, length: 8.0, cut_off: 0, ground: 0, gwt: -1.9, cover: 75,
              exposed_length_m: 0, scour_depth_m: 0 },
  loads: { vertical: 1800, tension: 294, horizontal: 0 },
  reinf: { bar_dia: 16, num_bars: 10, stirrup_dia: 8, stirrup_sp: 150, fyv: null },
  settings: { fcu: 40, fy: 460, fos_geotech: 2.5, nh: 5, rho_min: 0.4, socket_mode: true, gulf_lateral: false,
              head_type: "fixed",
              uplift_upgrades: false, gamma_concrete: 24, xi_sand: 0.75, xi_clay: 1.0, tau_cone: 0,
              slenderness_check: false,
              downdrag_check: false, downdrag_beta_method: false,
              d_agg_mm: 20,
              crack_limit_mm: 0.30,
              quc_unit: "MPa", quc_toe: 1.59, rock_method: "min_all" },
  layers: [
    { name: "Sandy Fill", type: "sand", top: 0, bottom: 2, gamma: 17, strength: 28, coef: 50, es: 15000, alpha_rock: null, rqd: null, compressible: false, beta_dnd: null, k_py: null, eps50: null, J: null, clay_model: "auto" },
    { name: "Firm Clay", type: "clay", top: 2, bottom: 5.2, gamma: 18, strength: 60, coef: 0.65, es: 18000, alpha_rock: null, rqd: null, compressible: false, beta_dnd: null, k_py: null, eps50: null, J: null, clay_model: "auto" },
    { name: "Weak Rock (Socket)", type: "rock", top: 5.2, bottom: 12, gamma: 24, strength: 1.5, coef: 30, es: 200000, alpha_rock: 0.4, rqd: 0.9, compressible: false, beta_dnd: null, k_py: null, eps50: null, J: null, clay_model: "auto" },
  ],
};

function exportProject() {
  const p = collectPayload();
  const doc = {
    project: { name: p.project.name, job_no: p.project.job_number, owner: "", consultant: "", contractor: "" },
    geometry: { dia: p.geometry.dia, length: p.geometry.length, cut_off: p.geometry.cut_off,
                ground_lvl: p.geometry.ground, gwt: p.geometry.gwt,
                exposed_length_m: p.geometry.exposed_length_m, scour_depth_m: p.geometry.scour_depth_m },
    loads: { p_vertical: p.loads.vertical, p_tension: p.loads.tension, p_horizontal: p.loads.horizontal,
             allowable_deflection: 25, fcu: p.settings.fcu, fy: p.settings.fy },
    reinf: { bar_dia: p.reinf.bar_dia, bar_num: p.reinf.num_bars,
             stirrup_dia: p.reinf.stirrup_dia, stirrup_sp: p.reinf.stirrup_sp,
             fyv: p.reinf.fyv ?? null },
    settings: { socket_mode: p.settings.socket_mode, fos_geotech: p.settings.fos_geotech,
                gulf_lateral: p.settings.gulf_lateral, head_type: p.settings.head_type,
                uplift_upgrades: p.settings.uplift_upgrades, gamma_concrete: p.settings.gamma_concrete,
                xi_sand: p.settings.xi_sand, xi_clay: p.settings.xi_clay, tau_cone: p.settings.tau_cone,
                slenderness_check: p.settings.slenderness_check,
                downdrag_check: p.settings.downdrag_check, downdrag_beta_method: p.settings.downdrag_beta_method,
                d_agg_mm: p.settings.d_agg_mm ?? 20,
                crack_limit_mm: p.settings.crack_limit_mm,
                nh: p.settings.nh, rho_min: p.settings.rho_min, quc_unit: p.settings.quc_unit,
                rock_method_ui: METHOD_TO_FILE[p.settings.rock_method] || "Comparative - minimum of all (Excel)",
                lateral_method: p.settings.lateral_method, py_cyclic: !!p.settings.py_cyclic,
                quc_toe: p.settings.quc_toe, force_unit: "طن (t)" },
    layers: p.layers.map(l => ({ Name: l.name, Type: TYPE_TO_FILE[l.type] || "رمل",
      "Top Depth": l.top, "Bottom Depth": l.bottom, Gamma: l.gamma,
      "Phi/Cu/quc": l.strength, "Nq/Alpha/Nc": l.coef, Es: l.es,
      alpha_rock: l.alpha_rock, RQD: l.rqd,
      compressible: !!l.compressible, beta_dnd: l.beta_dnd ?? null,
      k_py: l.k_py ?? null, eps50: l.eps50 ?? null, J: l.J ?? null,
      clay_model: l.clay_model || "auto" })),
  };
  const blob = new Blob([JSON.stringify(doc, null, 2)], { type: "application/json" });
  const a = document.createElement("a");
  a.href = URL.createObjectURL(blob);
  a.download = (p.project.name || "pile-project").replace(/[^\w\-]+/g, "_") + ".json";
  a.click();
  URL.revokeObjectURL(a.href);
}

function importProject(file) {
  const reader = new FileReader();
  reader.onload = () => {
    try {
      const d = JSON.parse(reader.result);
      applyPayload({
        project: { name: d.project?.name, job_number: d.project?.job_no },
        geometry: { dia: d.geometry?.dia, length: d.geometry?.length, cut_off: d.geometry?.cut_off,
                    ground: d.geometry?.ground_lvl, gwt: d.geometry?.gwt, cover: 75,
                    exposed_length_m: d.geometry?.exposed_length_m, scour_depth_m: d.geometry?.scour_depth_m },
        loads: { vertical: d.loads?.p_vertical, tension: d.loads?.p_tension, horizontal: d.loads?.p_horizontal },
        reinf: { bar_dia: d.reinf?.bar_dia, num_bars: d.reinf?.bar_num,
                 stirrup_dia: d.reinf?.stirrup_dia, stirrup_sp: d.reinf?.stirrup_sp,
                 fyv: d.reinf?.fyv ?? null },
        settings: { fcu: d.loads?.fcu, fy: d.loads?.fy, fos_geotech: d.settings?.fos_geotech,
                    nh: d.settings?.nh, rho_min: d.settings?.rho_min, socket_mode: d.settings?.socket_mode,
                    gulf_lateral: d.settings?.gulf_lateral, head_type: d.settings?.head_type,
                    uplift_upgrades: d.settings?.uplift_upgrades, gamma_concrete: d.settings?.gamma_concrete,
                    xi_sand: d.settings?.xi_sand, xi_clay: d.settings?.xi_clay, tau_cone: d.settings?.tau_cone,
                    slenderness_check: d.settings?.slenderness_check,
                    downdrag_check: d.settings?.downdrag_check,
                    downdrag_beta_method: d.settings?.downdrag_beta_method,
                    d_agg_mm: d.settings?.d_agg_mm ?? 20,
                    crack_limit_mm: d.settings?.crack_limit_mm,
                    quc_unit: d.settings?.quc_unit, quc_toe: d.settings?.quc_toe,
                    rock_method: METHOD_FROM_FILE[d.settings?.rock_method_ui] || "min_all" },
        layers: (d.layers || []).map(l => ({ name: l.Name, type: TYPE_FROM_FILE[l.Type] || "sand",
          top: l["Top Depth"], bottom: l["Bottom Depth"], gamma: l.Gamma,
          strength: l["Phi/Cu/quc"], coef: l["Nq/Alpha/Nc"], es: l.Es,
          alpha_rock: l.alpha_rock ?? null, rqd: l.RQD ?? null,
          compressible: !!l.compressible, beta_dnd: l.beta_dnd ?? null,
          k_py: l.k_py ?? null, eps50: l.eps50 ?? null, J: l.J ?? null,
          clay_model: l.clay_model || "auto" })),
      });
      setStatusNote("Project imported: " + (d.project?.name || file.name));
    } catch (err) {
      alert("Invalid project file: " + err.message);
    }
  };
  reader.readAsText(file);
}

/* ------------------------------------------------------------------ API ---- */
async function callApi(action, extra) {
  const body = { action, payload: collectPayload(), ...(extra || {}) };
  const res = await fetch(API_BASE + "/api/index", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
  const data = await res.json();
  if (!res.ok || data.ok === false) {
    const msgs = data.validation?.errors || [data.error || "Request failed"];
    throw new Error(msgs.join(" • "));
  }
  return data;
}

async function runCalculate() {
  const btn = $("btn-calculate");
  btn.disabled = true; btn.innerHTML = `<span class="spin"></span> Calculating…`;
  try {
    const data = await callApi("calculate");
    lastResult = data;
    renderResults(data);
  } catch (err) { showError(err.message); }
  btn.disabled = false; btn.textContent = "Calculate";
}

async function runStudy(silent) {
  const btn = $("btn-study");
  if (!silent) { btn.disabled = true; btn.innerHTML = `<span class="spin"></span> Scanning lengths…`; }
  try {
    const data = await callApi("length_study");
    lastStudy = data;
    if (!lastResult) $("results-area").hidden = false, $("placeholder").hidden = true;
    renderStudy(data);
  } catch (err) { showError(err.message); }
  if (!silent) { btn.disabled = false; btn.textContent = "Length study"; }
}

/* v3.2.1: the length study (and any visible study table) used to stay stale
   when the user edited an input afterwards (e.g. the required FoS). Now any
   input change re-runs the study automatically (debounced) while its panel
   is visible, so "required ≥ x" always matches the settings on screen. */
let studyTimer = null;
function scheduleStudyRefresh() {
  const body = $("study-body");
  if (!lastStudy || !body || body.hidden) return;
  clearTimeout(studyTimer);
  studyTimer = setTimeout(() => runStudy(true), 800);
}
document.addEventListener("input", e => {
  if (e.target instanceof Element && e.target.matches("input, select")) scheduleStudyRefresh();
});
document.addEventListener("change", e => {
  if (e.target instanceof Element && e.target.matches("input, select")) scheduleStudyRefresh();
});

function showError(msg) {
  $("placeholder").hidden = true;
  const area = $("results-area");
  area.hidden = false;
  let box = area.querySelector(".error-box");
  if (!box) { box = document.createElement("div"); box.className = "error-box"; area.prepend(box); }
  box.textContent = "⚠ " + msg;
}

/* ---------------------------------------------------------- rendering ---- */
function renderResults(d) {
  $("placeholder").hidden = true;
  document.querySelectorAll(".error-box").forEach(e => e.remove());
  $("results-area").hidden = false;
  const g = d.geotech, st = d.structural;

  // banner
  const pass = g.FoS_pass;
  $("status-banner").className = "banner " + (pass ? "pass" : "fail");
  $("status-banner").innerHTML = pass
    ? `✓ DESIGN PASSES — FoS ${g.FoS.toFixed(3)} ≥ required ${g.FoS_required.toFixed(2)}
       <span class="sub">Allowable working load ${fmtForce(g.Qall, 1)} vs applied ${fmtForce(num("load-vertical"), 1)}</span>`
    : `✗ DESIGN FAILS — FoS ${g.FoS.toFixed(3)} < required ${g.FoS_required.toFixed(2)}
       <span class="sub">Increase length or diameter, or justify a lower FoS (BS 8004: 2.0 acceptable with load tests)</span>`;

  // KPIs
  const fosKpi = $("kpi-fos");
  fosKpi.textContent = g.FoS.toFixed(3);
  fosKpi.parentElement.className = "kpi " + (pass ? "good" : "bad");
  $("kpi-fos-sub").textContent = `required ≥ ${g.FoS_required.toFixed(2)} · ${pass ? "Safe" : "Unsafe"}`;
  $("kpi-qall").textContent = fmtForce(g.Qall, 1);
  $("kpi-qu").textContent = fmtForce(g.Qu, 1);
  $("kpi-qu-sub").textContent = `Qs ${fmtForce(g.Qs, 1)} + Qb ${fmtForce(g.Qb, 1)}`;
  $("kpi-settle").textContent = g.settlement_mm.toFixed(1) + " mm";
  const tfo = $("kpi-tfos");
  tfo.textContent = g.FoS_tension.toFixed(2);
  tfo.parentElement.className = "kpi " + (g.FoS_tension >= g.required_tension_fos ? "good" : "bad");
  $("kpi-tfos-sub").textContent = `required ≥ ${g.required_tension_fos.toFixed(2)}`;
  $("kpi-qallt").textContent = fmtForce(g.Qall_tens, 1);

  // segments table
  const tbody = $("segments-body");
  tbody.innerHTML = "";
  g.segments.forEach(seg => {
    tbody.insertAdjacentHTML("beforeend", `
      <tr><td>${seg["Layer"]}</td><td>${seg["Type"]}</td>
      <td class="num">${seg["L (m)"]}</td><td class="num">${seg["Area (m²)"]}</td>
      <td>${seg["Formula"]}</td><td class="num">${fmt(seg["Qs (kN)"], 1)}</td></tr>`);
  });
  tbody.insertAdjacentHTML("beforeend", `
    <tr><td colspan="5"><b>Ultimate Qu = Qs + Qb</b></td><td class="num"><b>${fmt(g.Qu, 1)}</b></td></tr>`);
  $("toe-note").textContent = g.toe_note;

  renderStructural(d);
  drawCharts(d);
  drawProfile();
  drawSection();
}

function renderStructural(d) {
  const s = d.structural, g = d.geotech;
  const lat = d.lateral || {};
  const latMethod = (lat.method && lat.method !== "unavailable") ? lat.method : null;
  let latRow;
  if (latMethod && lat.Mu_max_kNm !== undefined) {
    latRow = [`Max moment (lateral, nonlinear p–y)`,
              `M_u = ${fmt(lat.Mu_max_kNm, 1)} kN·m (ULS pass) · M_service = ${fmt(lat.M_service_kNm, 1)} kN·m (SLS pass, crack check)`, null];
  } else if (latMethod) {
    latRow = [`Max moment (lateral, ${latMethod})`, `Mmax = ${fmt(s.Mmax_knm, 1)} kN·m`, null];
  } else {
    latRow = ["Max moment (lateral, Reese–Matlock)", `Mmax = ${fmt(s.Mmax_knm, 1)} kN·m`, null];
  }
  const rows = [
    ["Concrete working stress", `${s.working_stress_mpa.toFixed(2)} MPa / allowable ${s.allowable_stress_mpa.toFixed(2)} MPa`, s.concrete_stress_ok],
    ["Axial capacity N (BS 8110 Eq 38: 0.4fcu·Ac,net + 0.8fy·As)", `N_ult = ${fmt(s.N_ult_kn, 0)} kN · N_safe = ${fmt(s.N_safe_kn, 0)} kN (FoS 1.5)`, null],
    ["Utilization vs safe axial capacity", `${fmt(100 * (s.utilization_vs_safe ?? 0), 0)} % of N_safe`, (s.utilization_vs_safe ?? 2) <= 1],
    ["Min reinforcement ratio (baseline 0.4% + calculated)", `ρ provided ${s.rho_prov_pct.toFixed(2)} % · required ${s.rho_req_pct.toFixed(2)} %`, s.rho_ok],
    ["Uplift steel As_req (FoS 2.0, 0.85fy)", `${fmt(s.as_uplift_req_mm2, 0)} mm² required · provided ${fmt(s.Asc_mm2, 0)} mm²`, s.uplift_ok],
    ["Stirrups", `spacing ${s.stirrup.spacing_mm} mm · limit ${s.stirrup.limit_mm} mm`, s.stirrup.ok],
    latRow,
    ["Working load vs allowable (geotech)", `${fmtForce(g.Qall === 0 ? 0 : num("load-vertical"), 1)} applied vs ${fmtForce(g.Qall, 1)} allowable`, g.FoS_pass],
  ];
  $("structural-table").innerHTML = `<table class="data-table"><tbody>` + rows.map(r =>
    `<tr><td style="width:44%">${r[0]}</td><td>${r[1]}</td><td style="width:12%">${r[2] === null ? "—" : badge(r[2])}</td></tr>`
  ).join("") + `</tbody></table>`;
}

/* ------------------------------------------------------------- charts ---- */
const PLOT_FONT = { family: "Inter, sans-serif", size: 11.5, color: "#475569" };
const PLOT_LAYOUT = {
  paper_bgcolor: "#ffffff", plot_bgcolor: "#ffffff",
  font: PLOT_FONT, margin: { l: 56, r: 24, t: 30, b: 42 },
  xaxis: { gridcolor: "#eef2f8", zerolinecolor: "#eef2f8" },
  yaxis: { gridcolor: "#eef2f8", zerolinecolor: "#eef2f8" },
};

function renderStudy(d) {
  $("btn-study-toggle").hidden = false;
  $("study-body").hidden = false;
  $("btn-study-toggle").textContent = "Hide ▴";
  $("study-chart").hidden = false;
  $("study-note").hidden = false;
  $("study-note").textContent = d.note;
  const rows = d.rows;
  const tbl = `<table class="data-table"><thead><tr>
      <th>Length (m)</th><th>Socket (m)</th><th>Qs</th><th>Qb</th><th>Qu</th>
      <th>FoS</th><th>Status (req ≥ ${d.required_fos.toFixed(2)})</th><th>Tension FoS</th></tr></thead><tbody>` +
    rows.map(r => `<tr class="${r.is_current ? "current-row" : ""}">
      <td class="num">${r.length_m.toFixed(2)}${r.is_current ? " ← current" : ""}</td>
      <td class="num">${r.socket_m === null ? "—" : r.socket_m.toFixed(2)}</td>
      <td class="num">${fmtForce(r.Qs, 0)}</td><td class="num">${fmtForce(r.Qb, 0)}</td>
      <td class="num">${fmtForce(r.Qu, 0)}</td><td class="num">${r.FoS.toFixed(3)}</td>
      <td>${badge(r.status === "PASS")}</td><td class="num">${r.FoS_tension.toFixed(2)}</td></tr>`).join("") +
    `</tbody></table>`;
  $("study-table").innerHTML = tbl;

  if (!window.Plotly) return;
  const xs = rows.map(r => r.length_m);
  const traces = [
    { x: xs, y: rows.map(r => r.FoS), mode: "lines+markers", name: "FoS vs length",
      line: { color: "#2563eb", width: 2.5 }, marker: { size: 7 } },
    { x: [d.scan_range.from, d.scan_range.to], y: [d.required_fos, d.required_fos],
      mode: "lines", name: `required ≥ ${d.required_fos.toFixed(2)}`,
      line: { color: "#dc2626", width: 2, dash: "dash" } },
  ];
  if (d.min_length_m) {
    traces.push({ x: [d.min_length_m, d.min_length_m], y: [0, Math.max(...rows.map(r => r.FoS)) * 1.12],
      mode: "lines", name: `min length ≈ ${d.min_length_m.toFixed(2)} m`,
      line: { color: "#16a34a", width: 2, dash: "dot" } });
  }
  Plotly.react("study-chart", traces, { ...PLOT_LAYOUT,
    xaxis: { ...PLOT_LAYOUT.xaxis, title: { text: "Pile length (m)" } },
    yaxis: { ...PLOT_LAYOUT.yaxis, title: { text: "Factor of Safety" } },
    legend: { orientation: "h", y: -0.28 } }, { responsive: true });
}

function drawCharts(d) {
  const g = d.geotech, st = d.structural;
  if (!window.Plotly) return;

  // Qu contribution
  Plotly.react("contrib-chart", [
    { x: ["Qs (skin friction)", "Qb (end bearing)"], y: [g.Qs, g.Qb], type: "bar",
      marker: { color: ["#4f8cff", "#22c1a4"] }, text: [fmtForce(g.Qs, 0), fmtForce(g.Qb, 0)],
      textposition: "outside", hoverinfo: "y" },
  ], { ...PLOT_LAYOUT, height: 300,
      yaxis: { ...PLOT_LAYOUT.yaxis, title: { text: "Capacity (kN)" },
               range: [0, Math.max(g.Qs, g.Qb) * 1.18] },
      xaxis: { ...PLOT_LAYOUT.xaxis }, bargap: 0.45 }, { responsive: true });

  // N-M interaction
  const nm = st.nm_diagram;
  const Pv = num("load-vertical");
  const MmaxEnv = Math.max(...nm.M, st.Mmax_knm, 10);
  const traces = [
    { x: nm.M, y: nm.N, mode: "lines", name: "Capacity envelope",
      line: { color: "#dc2626", width: 2, dash: "dash" }, fill: "tozeroy",
      fillcolor: "rgba(220,38,38,.05)" },
    // v3.2.4: Eq 38 column-capacity cap (minimum eccentricity limit) so the
    // envelope top can't be read as usable beyond the axial check.
    { x: [0, MmaxEnv], y: [st.N_ult_kn, st.N_ult_kn], mode: "lines",
      name: "Eq 38 axial cap", line: { color: "#64748b", width: 1.5, dash: "dot" } },
    { x: [st.Mmax_knm], y: [Pv], mode: "markers", name: "Service point (P)",
      marker: { size: 12, color: "#2563eb" } },
    { x: [st.Mmax_knm], y: [st.nm_check?.N_comp_kn ?? 1.5 * Pv], mode: "markers",
      name: "ULS point (M_u, 1.5P)",
      marker: { size: 12, color: "#7c3aed", symbol: "diamond" } },
  ];
  if (st.nm_check?.tension_applicable) {
    traces.push({ x: [st.nm_check.Mu_tens_knm], y: [st.nm_check.N_tens_kn], mode: "markers",
      name: "ULS tension point (-1.5T)",
      marker: { size: 12, color: "#f59e0b", symbol: "triangle-up" } });
  }
  Plotly.react("nm-chart", traces, { ...PLOT_LAYOUT, height: 320,
      xaxis: { ...PLOT_LAYOUT.xaxis, title: { text: "Moment M (kN·m)" } },
      yaxis: { ...PLOT_LAYOUT.yaxis, title: { text: "Axial load N (kN)" } },
      legend: { orientation: "h", y: -0.25 } }, { responsive: true });

  // lateral method status (badge + warnings) — T3
  renderLateralStatus(d.lateral || {});

  // lateral curves: legacy M/V chart for linear modes, 4-curve block for p–y
  const lat = d.lateral || {};
  const pyMode = !!(lat.method && lat.method.startsWith("Nonlinear"));
  $("moment-chart").hidden = pyMode;
  $("py-charts").hidden = !pyMode;
  if (pyMode && (lat.curve_sls?.length || lat.curve_uls?.length)) {
    drawPyCharts(lat);
    buildPyTable(lat);
  } else if (!pyMode && lat.curve?.length) {
    const z = lat.curve.map(c => c[0]);
    Plotly.react("moment-chart", [
      { x: lat.curve.map(c => c[1]), y: z, mode: "lines", name: "M_u envelope (kN·m)",
        line: { color: "#dc2626", width: 2.5 } },
      { x: lat.curve.map(c => c[3]), y: z, mode: "lines", name: "Shear (kN)", yaxis: "y2",
        line: { color: "#2563eb", width: 2, dash: "dot" } },
    ], { ...PLOT_LAYOUT, height: 340,
        xaxis: { ...PLOT_LAYOUT.xaxis, title: { text: "Value" } },
        yaxis: { ...PLOT_LAYOUT.yaxis, title: { text: "Depth (m)", autorange: "reversed" } },
        yaxis2: { overlaying: "y", side: "right", showgrid: false, title: { text: "Shear (kN)" } },
        legend: { orientation: "h", y: -0.25 } }, { responsive: true });
    // v3.2.2: numeric table restored under the chart (same values as the report §4.2)
    $("moment-table").innerHTML = `<table class="data-table"><thead><tr>
        <th>Depth x (m)</th><th>M (kN·m)</th><th>Deflection y (mm)</th><th>Shear V (kN)</th></tr></thead><tbody>` +
      lat.curve.map(c => `<tr><td class="num">${c[0].toFixed(2)}</td><td class="num">${c[1].toFixed(1)}</td>
        <td class="num">${c[2].toFixed(2)}</td><td class="num">${c[3].toFixed(1)}</td></tr>`).join("") +
      `</tbody></table>`;
  }
}

/* ------------------------------------------------- lateral T3 renderers ---- */
function renderLateralStatus(lat) {
  const el = $("lateral-status");
  const titleEl = $("lateral-title");
  if (!lat.method || lat.method === "unavailable") {
    titleEl.textContent = "Lateral Response";
    el.innerHTML = lat.error ? `<div class="banner fail">⚠ Lateral analysis unavailable: ${lat.error}</div>` : "";
    return;
  }
  const pyMode = lat.method.startsWith("Nonlinear");
  titleEl.textContent = pyMode ? "Lateral Response (Nonlinear p–y)" : `Lateral Response (${lat.method})`;
  if (lat.converged_sls === undefined) {          // legacy linear mode
    el.innerHTML = `<div class="banner pass">✓ ${lat.method}
      <span class="sub">linear superposition ULS${lat.H_design_kN != null ? ` · H_design = ${fmt(lat.H_design_kN, 1)} kN` : ""}</span></div>`;
  } else {
    const ok = !!lat.converged_sls && !!lat.converged_uls;
    const bits = [];
    if (lat.H_design_kN != null) bits.push(`H_design = ${fmt(lat.H_design_kN, 1)} kN` +
      (lat.H_uls_kN != null ? ` → H_uls = ${fmt(lat.H_uls_kN, 1)} kN` : ""));
    if (lat.y0_mm != null) bits.push(`y₀ = ${fmt(lat.y0_mm, 2)} mm`);
    if (lat.Mu_max_kNm != null) bits.push(`M_u = ${fmt(lat.Mu_max_kNm, 1)} kN·m`);
    if (lat.Vu_max_kN != null) bits.push(`V_u = ${fmt(lat.Vu_max_kN, 1)} kN`);
    el.innerHTML =
      `<div class="banner ${ok ? "pass" : "fail"}">${ok ? "✓ CONVERGED" : "⚠ NOT CONVERGED — results indicative only"} · ${lat.method}
        <span class="sub">SLS pass: ${lat.iterations_sls} it (|Δy|/y ≤ ${Number(lat.max_rel_sls ?? 0).toExponential(1)}) ·
        ULS pass: ${lat.iterations_uls} it${bits.length ? " · " + bits.join(" · ") : ""}</span></div>` +
      (lat.converged_clean === false
        ? `<div class="banner fail">⚠ Uplift clean ULS pass did NOT converge — tension moment unreliable</div>` : "") +
      (lat.rock_warning ? `<div class="banner warnpy">⚠ ${lat.rock_warning}</div>` : "") +
      pyAutoTable(lat.layers_py);
  }
}

function pyAutoTable(infoLayers) {
  if (!infoLayers || !infoLayers.length) return "";
  const rows = infoLayers.map(l => {
    if (l.k_py_knm3 !== undefined)
      return `<tr><td>${l.name} (${l.top}–${l.bottom} m)</td><td>API sand</td>
        <td class="num">${(l.k_py_knm3 / 1000).toFixed(1)}${l.k_py_source === "layer" ? " (override)" : ` (API table, φ′=${l.phi}°)`}</td>
        <td>—</td><td>—</td><td>—</td><td>—</td></tr>`;
    if (l.model !== undefined)
      return `<tr><td>${l.name} (${l.top}–${l.bottom} m)</td><td>${l.model === "matlock" ? "Matlock (1/3)" : "Welch & Reese (1/4)"}</td>
        <td>—</td><td class="num">${l.eps50}</td><td class="num">${l.J}</td>
        <td class="num">${(l.y50_m * 1000).toFixed(1)} mm</td><td>—</td></tr>`;
    return `<tr><td>${l.name} (${l.top}–${l.bottom} m)</td><td>Rock — linear Vesic spring</td>
      <td>—</td><td>—</td><td>—</td><td>—</td><td class="num">${fmt(l.k1_rock_knm2, 0)} kN/m²</td></tr>`;
  }).join("");
  return `<details class="guide"><summary>ⓘ Auto-derived p–y parameters per layer (blank = auto)</summary>
    <div class="guide-body"><table class="data-table"><thead><tr>
    <th>Layer</th><th>Model</th><th>k<sub>py</sub> (MN/m³)</th><th>ε<sub>50</sub></th><th>J</th><th>y<sub>50</sub></th><th>k<sub>1</sub> rock</th>
    </tr></thead><tbody>${rows}</tbody></table></div></details>`;
}

function drawPyCharts(lat) {
  const host = $("py-charts");
  host.innerHTML = `<div id="py-c-y"></div><div id="py-c-m"></div><div id="py-c-v"></div><div id="py-c-p"></div>`;
  if (!window.Plotly) return;
  const sls = lat.curve_sls, uls = lat.curve_uls;
  const zy = { ...PLOT_LAYOUT.yaxis, title: { text: "Depth (m)", autorange: "reversed" } };
  const mk = (id, title, unit, idx) => Plotly.react(id, [
    { x: sls.map(c => c[idx]), y: sls.map(c => c[0]), mode: "lines", name: "SLS",
      line: { color: "#2563eb", width: 2.2 } },
    { x: uls.map(c => c[idx]), y: uls.map(c => c[0]), mode: "lines", name: "ULS (×1.5)",
      line: { color: "#dc2626", width: 2.2, dash: "dash" } },
  ], { ...PLOT_LAYOUT, height: 300, title: { text: `${title} (${unit})`, font: { size: 13 } },
      xaxis: { ...PLOT_LAYOUT.xaxis, title: { text: unit } }, yaxis: zy,
      legend: { orientation: "h", y: -0.22 } }, { responsive: true });
  mk("py-c-y", "Deflection y(z)", "mm", 1);
  mk("py-c-m", "Bending moment M(z)", "kN·m", 2);
  mk("py-c-v", "Shear V(z)", "kN", 3);
  mk("py-c-p", "Soil reaction p(z)", "kN/m", 4);
}

function buildPyTable(lat) {
  const th = `<th>Depth (m)</th><th>y SLS (mm)</th><th>M SLS (kN·m)</th><th>V SLS (kN)</th><th>p SLS (kN/m)</th>
              <th>y ULS (mm)</th><th>M ULS (kN·m)</th><th>V ULS (kN)</th><th>p ULS (kN/m)</th>`;
  const rows = lat.curve_sls.map((c, i) => {
    const u = lat.curve_uls[i] || [null, null, null, null, null];
    return `<tr><td class="num">${c[0].toFixed(2)}</td>
      <td class="num">${c[1].toFixed(2)}</td><td class="num">${c[2].toFixed(1)}</td>
      <td class="num">${c[3].toFixed(1)}</td><td class="num">${c[4].toFixed(1)}</td>
      <td class="num">${u[1] === null ? "—" : u[1].toFixed(2)}</td>
      <td class="num">${u[2] === null ? "—" : u[2].toFixed(1)}</td>
      <td class="num">${u[3] === null ? "—" : u[3].toFixed(1)}</td>
      <td class="num">${u[4] === null ? "—" : u[4].toFixed(1)}</td></tr>`;
  }).join("");
  $("moment-table").innerHTML = `<table class="data-table"><thead><tr>${th}</tr></thead><tbody>${rows}</tbody></table>`;
}

/* --------------------------------------------------------------- SVGs ---- */
const FILL = { sand: "#f7ecd4", clay: "#ecd9c1", rock: "#d8dbe6" };

function drawProfile() {
  const dia = num("geo-dia"), L = num("geo-length"), cut = num("geo-cutoff"),
        ground = num("geo-ground"), gwt = num("geo-gwt");
  const pileTop = cut - ground;          // elevation (negative = below surface)
  const toe = pileTop - L;
  const maxDepth = Math.max(...layers.map(l => l.bottom), -toe) ;
  const topElev = Math.min(0, pileTop);
  const span = maxDepth - topElev;
  const W = 400, ppm = Math.max(14, Math.min(26, 560 / span));
  const H = span * ppm + 46;
  const colX = 92, colW = 170, py = (elev) => 30 + (topElev - elev) * ppm;
  const pileW = Math.min(46, 26 + dia / 40);
  const pcx = colX + colW / 2;

  let svg = `<svg viewBox="0 0 ${W} ${H}" width="${W}" height="${H}" xmlns="http://www.w3.org/2000/svg">`;
  layers.forEach(l => {
    const y1 = py(-l.top), y2 = py(-l.bottom);
    svg += `<rect x="${colX}" y="${y1}" width="${colW}" height="${y2 - y1}" fill="${FILL[l.type] || "#eee"}" stroke="#c9d2e3"/>`;
    svg += `<text x="${colX + 6}" y="${Math.min(y2 - 4, y1 + 13)}" font-size="10.5" fill="#475569">${l.name}</text>`;
  });
  // depth ticks
  const step = maxDepth > 30 ? 5 : maxDepth > 14 ? 2 : 1;
  for (let dpt = 0; dpt <= maxDepth; dpt += step) {
    const y = py(-dpt);
    svg += `<line x1="${colX + colW}" y1="${y}" x2="${colX + colW + 6}" y2="${y}" stroke="#94a3b8"/>`;
    svg += `<text x="${colX + colW + 9}" y="${y + 3.5}" font-size="10" fill="#64748b">${dpt} m</text>`;
  }
  // pile shaft (from cut-off elevation down to toe)
  const rockTop = layers.find(l => l.type === "rock");
  const shaftY1 = py(pileTop), shaftY2 = py(toe);
  svg += `<rect x="${pcx - pileW / 2}" y="${shaftY1}" width="${pileW}" height="${shaftY2 - shaftY1}" fill="#64748b" stroke="#334155"/>`;
  if (rockTop) {
    const sockY1 = Math.max(shaftY1, py(-Math.max(rockTop.top, -pileTop)));
    svg += `<rect x="${pcx - pileW / 2}" y="${sockY1}" width="${pileW}" height="${shaftY2 - sockY1}" fill="#334155" opacity="0.85"/>`;
    svg += `<text x="${pcx + pileW / 2 + 6}" y="${(sockY1 + shaftY2) / 2}" font-size="10" fill="#334155">socket</text>`;
  }
  // ground line + cut-off + GWT
  svg += `<line x1="20" y1="${py(0)}" x2="${colX + colW}" y2="${py(0)}" stroke="#334155" stroke-width="1.6"/>`;
  svg += `<text x="20" y="${py(0) - 4}" font-size="10" fill="#334155">GL</text>`;
  if (pileTop < -0.001) {
    svg += `<line x1="${pcx - pileW / 2 - 8}" y1="${shaftY1}" x2="${pcx + pileW / 2 + 8}" y2="${shaftY1}" stroke="#dc2626" stroke-width="1.6"/>`;
    svg += `<text x="${pcx + pileW / 2 + 10}" y="${shaftY1 + 3}" font-size="10" fill="#dc2626">cut-off</text>`;
  }
  const gwtDepth = -(gwt - ground);
  if (gwtDepth > 0 && gwtDepth < maxDepth) {
    const y = py(-gwtDepth);
    svg += `<line x1="${colX}" y1="${y}" x2="${colX + colW}" y2="${y}" stroke="#2563eb" stroke-dasharray="5 3"/>`;
    svg += `<text x="${colX + colW / 2 - 30}" y="${y - 4}" font-size="10" fill="#2563eb">GWT</text>`;
  }
  svg += `<text x="${pcx}" y="${shaftY2 + 14}" font-size="10.5" fill="#334155" text-anchor="middle">Ø${dia} × ${L.toFixed(1)} m</text>`;
  $("svg-profile").innerHTML = svg + "</svg>";
}

function drawSection() {
  const dia = num("geo-dia"), cover = num("geo-cover"), nB = num("reinf-num"),
        barD = num("reinf-bar-dia"), stirD = num("reinf-stirrup-dia");
  const S = 320, cx = S / 2, cy = S / 2, pxPerMm = 220 / dia;
  const rStir = (dia / 2 - cover - stirD / 2) * pxPerMm;
  const rBar = (dia / 2 - cover - stirD - barD / 2 - 4) * pxPerMm;
  let svg = `<svg viewBox="0 0 ${S} ${S}" width="${S}" height="${S}" xmlns="http://www.w3.org/2000/svg">`;
  svg += `<circle cx="${cx}" cy="${cy}" r="${110}" fill="#f1f5f9" stroke="#334155" stroke-width="2"/>`;
  svg += `<circle cx="${cx}" cy="${cy}" r="${(dia / 2 - cover) * pxPerMm}" fill="none" stroke="#cbd5e1" stroke-dasharray="4 3"/>`;
  svg += `<circle cx="${cx}" cy="${cy}" r="${rStir}" fill="none" stroke="#b45309" stroke-width="2"/>`;
  for (let i = 0; i < nB; i++) {
    const a = (2 * Math.PI * i) / nB - Math.PI / 2;
    const bx = cx + rBar * Math.cos(a), by = cy + rBar * Math.sin(a);
    svg += `<circle cx="${bx}" cy="${by}" r="${(barD / 2) * pxPerMm}" fill="#2563eb" stroke="#1d4ed8"/>`;
  }
  svg += `<text x="${cx}" y="${cy - 8}" font-size="13" font-weight="700" fill="#334155" text-anchor="middle">Ø${dia} mm</text>`;
  svg += `<text x="${cx}" y="${cy + 10}" font-size="11" fill="#475569" text-anchor="middle">${nB} × Ø${barD} mm</text>`;
  svg += `<text x="${cx}" y="${cy + 26}" font-size="10.5" fill="#64748b" text-anchor="middle">Ø${stirD} @ ${num("reinf-stirrup-sp")} mm · cover ${cover} mm</text>`;
  $("svg-section").innerHTML = svg + "</svg>";
}

/* --------------------------------------------------------------- report ---- */
function reportBlock(b) {
  switch (b.t) {
    case "p": return `<p class="rp-p">${b.html}</p>`;
    case "eq": return `<div class="rp-eq">${b.html}</div>`;
    case "note": return `<div class="rp-note">${b.html}</div>`;
    case "verdict": return `<div class="rp-verdict ${b.pass ? "pass" : "fail"}">${b.pass ? "✓" : "✗"} ${b.text}</div>`;
    case "table": return `<div class="table-scroll"><table class="rp-table"><thead><tr>${b.head.map(h => `<th>${h}</th>`).join("")}</tr></thead><tbody>${b.rows.map(r => `<tr>${r.map(c => `<td>${c}</td>`).join("")}</tr>`).join("")}</tbody></table></div>`;
    default: return "";
  }
}

/* v3.2: capture the on-screen figures (pile profile/section SVGs + Plotly
   moment, capacity and interaction charts) as embedded images so the printed
   report carries the drawings. */
async function captureFigures() {
  const figs = [];
  [["svg-profile", "Longitudinal profile — soil strata, pile, rock socket and water table"],
   ["svg-section", "Pile cross-section — reinforcement cage, cover and links"],
  ].forEach(([id, cap]) => {
    const host = document.getElementById(id);
    const svg = host && host.querySelector("svg");
    if (svg) figs.push({ cap, svg: svg.outerHTML });
  });
  for (const [id, cap] of (lastResult?.lateral?.method || "").startsWith("Nonlinear")
    ? [["py-c-m", "Moment vs depth — nonlinear p–y (SLS solid / ULS dashed)"],
       ["py-c-p", "Soil reaction p(z) — nonlinear p–y (SLS solid / ULS dashed)"],
       ["py-c-y", "Deflection vs depth — nonlinear p–y (SLS solid / ULS dashed)"]]
    : [["contrib-chart", "Ultimate capacity breakdown — shaft friction Qs vs end bearing Qb"],
       ["moment-chart", "Bending moment and shear distribution vs depth (Reese–Matlock)"],
       ["nm-chart", "Axial load – moment (N–M) interaction envelope with the design point"]]) {
    const gd = document.getElementById(id);
    if (gd && gd.data && gd.data.length) {
      try {
        const url = await Plotly.toImage(gd, { format: "png", width: 760, height: 420, scale: 2 });
        figs.push({ cap, png: url });
      } catch (e) { /* chart not rendered — skip */ }
    }
  }
  return figs;
}

function renderReport(d, figs) {
  const r = d.report;
  const res = d.results;
  let html = `
    <div class="rp-cover">
      <div class="rp-cover-title">BORED PILE DESIGN</div>
      <div class="rp-cover-sub">Detailed Calculation Report</div>
      <table class="rp-meta"><tbody>
        <tr><td>Project</td><td>${r.project}</td><td>Report date</td><td>${r.date}</td></tr>
        <tr><td>Job No.</td><td>${r.job}</td><td>Prepared by</td><td>Eng. Wael Radwan</td></tr>
        <tr><td>Headline result</td><td colspan="3">Q<sub>u</sub> = <b>${fmt(res.Qu, 1)} kN</b> · FoS = <b>${res.FoS.toFixed(3)}</b>
            (required ≥ ${res.FoS_required.toFixed(2)}) · settlement ${res.settlement_mm.toFixed(1)} mm ·
            overall verdict: <b class="${res.overall_pass ? "rp-green" : "rp-red"}">${res.overall_pass ? "ADEQUATE" : "NOT ADEQUATE"}</b></td></tr>
        <tr><td>Reference codes</td><td colspan="3">BS 8004:1986 · BS 8110-1:1997 · Tomlinson (1987) · Vesic (1977) ·
            Rosenberg &amp; Journeaux (1976) · Williams &amp; Pells (1980) · IBC 2009</td></tr>
      </tbody></table>
    </div>`;
  // v3.2: insert the drawings section before the closing notes, renumber
  const secs = r.sections.map(s => ({ ...s }));
  if (figs && figs.length) {
    const ni = secs.findIndex(s => s.title.startsWith("Notes"));
    secs.splice(ni === -1 ? secs.length : ni, 0, { fig: true, title: "Design Drawings & Diagrams" });
  }
  secs.forEach((s, i) => { s.num = i + 1; });
  const figHtml = (figs || []).map(f => f.svg
    ? `<div class="rp-fig">${f.svg}</div><div class="rp-figcap">${f.cap}</div>`
    : `<div class="rp-fig"><img src="${f.png}" alt=""></div><div class="rp-figcap">${f.cap}</div>`).join("");
  html += secs.map(s => s.fig
    ? `<section class="rp-sec"><h2>${s.num}. ${s.title}</h2>${figHtml}</section>`
    : `<section class="rp-sec"><h2>${s.num}. ${s.title}</h2>${s.blocks.map(reportBlock).join("")}</section>`
  ).join("");
  $("report-sheet").innerHTML = html;
  $("report-overlay").hidden = false;
  document.body.style.overflow = "hidden";
}

async function runReport() {
  const btn = $("btn-report");
  btn.disabled = true; btn.innerHTML = `<span class="spin"></span> Building report…`;
  try {
    if (!lastResult) await runCalculate();   // figures + screen numbers must exist first
    const data = await callApi("report", { study: lastStudy });
    lastReport = data;
    const figs = await captureFigures();
    renderReport(data, figs);
  } catch (err) { showError(err.message); }
  btn.disabled = false; btn.textContent = "Full Report";
}

function closeReport() {
  $("report-overlay").hidden = true;
  document.body.style.overflow = "";
}

function toggleStudy() {
  const body = $("study-body");
  body.hidden = !body.hidden;
  $("btn-study-toggle").textContent = body.hidden ? "Show ▾" : "Hide ▴";
}

function setStatusNote(msg) {
  $("placeholder").hidden = true;
  const area = $("results-area");
  if (area.hidden) { area.hidden = false; }
  let box = document.querySelector(".error-box");
  if (!box) { box = document.createElement("div"); box.className = "error-box"; area.prepend(box); box.style.background = "var(--green-soft)"; box.style.color = "var(--green)"; box.style.borderColor = "#bfe6cc"; }
  box.textContent = "✓ " + msg;
}

/* ---------------------------------------------------------------- init ---- */
$("btn-add-layer").addEventListener("click", () => { layers.push(blankLayer()); renderLayers(); });
$("set-lateral-method").addEventListener("change", updatePyUI);
$("btn-sample").addEventListener("click", () => applyPayload(SAMPLE));
$("btn-export").addEventListener("click", exportProject);
$("btn-import").addEventListener("click", () => $("file-import").click());
$("file-import").addEventListener("change", (e) => { if (e.target.files[0]) importProject(e.target.files[0]); });
$("btn-calculate").addEventListener("click", runCalculate);
$("btn-study").addEventListener("click", runStudy);
$("btn-study-toggle").addEventListener("click", toggleStudy);
$("btn-report").addEventListener("click", runReport);
$("btn-report-close").addEventListener("click", closeReport);
$("btn-report-print").addEventListener("click", () => window.print());

applyPayload(SAMPLE);
