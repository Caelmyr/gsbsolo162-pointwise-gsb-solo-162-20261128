"use strict";

const element = id => document.getElementById(id);
const state = { workspaces: [], captures: [], survey: null, current: null, spots: [], tools: {}, points: [], pixel: null, results: [], active: null, tab: "measure", batch: null, dyeLedger: null, dyePlan: null };
const dyeState = { focused: null };
const labels = {
  minimum_cover:"Required coverage", min_coverage:"Required scale support",
  minimum_support:"Required image support", blue_trace_threshold:"Blue trace-cue threshold",
  half_width_mm:"Sample half-width (mm)", spacing_mm:"Station spacing (mm)",
  min_change:"Minimum crossing contrast", shift_x:"Horizontal shift (px)", shift_y:"Vertical shift (px)",
  second_shift_x:"Second photo horizontal shift (px)", second_shift_y:"Second photo vertical shift (px)",
  edge_minimum:"Minimum original dark step", minimum_edge_columns:"Minimum original edge columns",
  liquid_maximum:"Liquid shade limit", glass_maximum:"Dark glass limit", minimum_wall_rows:"Minimum wall rows",
  minimum_wall_width:"Minimum wall width", clear_minimum:"Clear glass threshold", shadow_maximum:"Inclusion shade limit",
  gap_ceiling:"Dark gap light threshold",
  cell_px:"Section cell size (px)", rim_px:"Optical border width (px)", minimum_light:"Minimum original light",
  descriptor:"Image cue", radius:"Sampling radius (px)", gain_limit:"Maximum channel gain",
  max_conflict:"Maximum luminance difference", delta_light:"Luminance change limit",
  footprint_px:"Search footprint (px)", minimum_pixels:"Minimum pixels", reference_area_mm2:"Known area (mm²)",
  magenta_floor:"Copper tone colour cue", cyan_floor:"Cyan contrast", threshold_margin:"Cue ambiguity",
  minimum_clearance_mm:"Minimum image margin (mm)", maximum_blue_trace_cue:"Maximum blue trace cue",
};
const palettes = {
  relief:"linear-gradient(90deg,#1a2632,#315856,#769071,#d2bd83,#fcf0ca)",
  icefire:"linear-gradient(90deg,#0a2953,#61b4de,#f5f6f1,#bb3a45,#5b0a21)",
  gray:"linear-gradient(90deg,#161719,#f8f8f8)",
  moss:"linear-gradient(90deg,#0a181a,#167053,#abc069,#f9efa7)",
};
const tabs = ["measure", "dye", "results", "exchange"];

const fetchJSON = async (url, opts = {}) => {
  const response = await fetch(url, opts);
  const data = await response.json();
  if (!response.ok) throw new Error(data.error || "The request did not complete.");
  return data;
};
const json = (body, method = "POST") => ({ method, headers: {"Content-Type":"application/json"}, body: JSON.stringify(body) });
const capURL = (id, suffix) => "/api/captures/" + id + "/" + suffix;
const resURL = (id, suffix = "") => "/api/results/" + id + (suffix ? "/" + suffix : "");
const surveyURL = (suffix = "") => "/api/workspaces/" + state.survey.id + (suffix ? "/" + suffix : "");
const operation = () => element("operation").value;
const op = () => state.tools[operation()];
const make = (tag, text, className) => {
  const node = document.createElement(tag);
  if (text !== undefined) node.textContent = text;
  if (className) node.className = className;
  return node;
};
const itemLabel = (key) => labels[key] || key.replaceAll("_", " ");
const valueLabel = value => value === null || value === undefined ? "—" : typeof value === "boolean" ? (value ? "Yes" : "No") : typeof value === "object" ? JSON.stringify(value) : String(value);
const err = error => notice(error.message, true);

function notice(value, error = false) {
  element("notice").textContent = value;
  element("notice").classList.toggle("error", error);
}
function longDate(value) {
  const date = new Date(value);
  return Number.isNaN(date.valueOf()) ? String(value) : date.toLocaleString([], {hour12:false});
}
function option(value, title) {
  const item = make("option", title);
  item.value = value;
  return item;
}
function settings(values) {
  return new URLSearchParams(values).toString();
}
function setTools(tools) {
  state.tools = tools;
  const groups = new Map();
  const options = [];
  for (const [id, tool] of Object.entries(tools)) {
    if (!groups.has(tool.group)) {
      const group = make("optgroup");
      group.label = tool.group;
      groups.set(tool.group, group);
      options.push(group);
    }
    groups.get(tool.group).append(option(id, tool.title));
  }
  const selector = element("operation");
  selector.replaceChildren(...options);
  if (tools["meniscus-ledger"]) selector.value = "meniscus-ledger";
}
async function listSurveys() {
  const data = await fetchJSON("/api/workspaces");
  state.workspaces = data.workspaces;
  const picker = element("survey-select");
  picker.replaceChildren(option("", "Choose a survey"), ...data.workspaces.map(item => option(item.id, item.title)));
  if (state.survey) picker.value = state.survey.id;
}
async function loadSurvey(id, selected) {
  const data = await fetchJSON("/api/workspaces/" + id);
  state.survey = data.workspace;
  state.captures = data.captures;
  state.current = null;
  state.active = null;
  state.spots = [];
  element("survey-select").value = id;
  element("survey-title").textContent = data.workspace.title;
  element("survey-location").textContent = data.workspace.location || "Local survey";
  element("upload-capture").disabled = false;
  element("saved-detail").hidden = true;
  resetMarks();
  paintCaptures();
  if (state.captures.length) {
    await selectCapture(state.captures.find(item => item.id === selected) || state.captures[0]);
  } else {
    element("figure").hidden = true;
    element("empty-view").hidden = false;
    element("capture-name").textContent = "Inspection scan viewer";
    element("capture-info").textContent = "Upload the first inspection scan image for this survey.";
    updateFields();
  }
  await listFindings();
  remember();
  if (!element("dye-panel").hidden) {
    dyePaintImage();
    dyeSyncSelectors().catch(err);
  }
}
function remember() {
  if (state.survey) localStorage.setItem("capillarybench-last", JSON.stringify({survey:state.survey.id,capture:state.current?.id}));
}
function paintCaptures() {
  const current = state.current?.id;
  const list = state.captures.map(item => {
    const button = make("button", undefined, "capture-button");
    button.type = "button";
    button.setAttribute("aria-pressed", String(item.id === current));
    const preview = make("img");
    preview.alt = "";
    preview.loading = "lazy";
    preview.src = capURL(item.id, "view.png") + "?view=original";
    const desc = make("span");
    const name = make("strong", item.measurement.name);
    const timestamp = make("small", item.measurement.captured_at.substring(11,16) + " UTC · " + item.width + "×" + item.height);
    desc.append(name, timestamp);
    button.append(preview, desc);
    button.addEventListener("click", () => selectCapture(item).catch(err));
    return button;
  });
  element("capture-list").replaceChildren(...list);
}
async function selectCapture(item) {
  state.current = item;
  resetMarks();
  paintCaptures();
  element("capture-name").textContent = item.measurement.name;
  const stock = item.measurement.specimen_kind === "unrecorded" ? "" : " · " + item.measurement.specimen_kind;
  const light = item.measurement.light_mode === "unrecorded" ? "" : " · " + item.measurement.light_mode + stock;
  element("capture-info").textContent = longDate(item.measurement.captured_at) + light + " · " + item.measurement.mm_per_pixel + " mm/px · " + Math.round(item.valid_fraction * 100) + "% valid" + (item.measurement.synthetic ? " · Synthetic exercise" : "");

  element("empty-view").hidden = true;
  element("figure").hidden = false;
  updateFields();
  showTab("measure");
  await Promise.all([paintView(), listSpots()]);
  remember();
}
async function paintView() {
  const item = state.current;
  if (!item) return;
  const view = element("view-style").value;
  const palette = element("palette").value;
  const response = await fetch(capURL(item.id,"view.png") + "?" + settings({view,palette}));
  if (!response.ok) throw new Error("The selected frame could not be displayed.");
  const blob = await response.blob();
  if (state.current?.id !== item.id || view !== element("view-style").value || palette !== element("palette").value) return;
  const image = element("capture-image");
  const fresh = URL.createObjectURL(blob);
  if (image.dataset.blob) URL.revokeObjectURL(image.dataset.blob);
  image.dataset.blob = fresh;
  image.src = fresh;
  const lower = response.headers.get("X-Display-Lower"), upper = response.headers.get("X-Display-Upper");
  element("scale-left").textContent = lower === null ? (view === "support" ? "Detector support" : "Original image") : lower + " luminance";
  element("scale-right").textContent = upper === null ? "" : upper;
  element("gradient").hidden = lower === null;
  element("gradient").style.background = palettes[palette];
  drawOverlay();
}
function resetMarks() {
  state.points = [];
  state.pixel = null;
  element("clear-marks").disabled = true;
  element("save-spot").disabled = true;
  element("point-reading").textContent = "";
  element("marks-status").textContent = "";
  drawOverlay();
}
function drawOverlay() {
  const canvas = element("overlay");
  const active = state.current;
  if (!active) return;
  canvas.width = active.width;
  canvas.height = active.height;
  const context = canvas.getContext("2d");
  context.clearRect(0, 0, canvas.width, canvas.height);
  if (!state.points.length) return;
  const coords = state.points;
  context.strokeStyle = "#ecf4c2";
  context.fillStyle = "#e9d48d55";
  context.lineWidth = Math.max(1, canvas.width / 450);
  context.beginPath();
  context.moveTo(coords[0][0], coords[0][1]);
  for (const [x,y] of coords.slice(1)) context.lineTo(x,y);
  if (op()?.drawing === "polygon" && coords.length >= 3) {
    context.closePath();
    context.fill();
  }
  context.stroke();
  for (const [x,y] of coords) {
    context.fillStyle = "#faeec7";
    context.beginPath();
    context.arc(x,y,Math.max(2,canvas.width / 200),0,2*Math.PI);
    context.fill();
  }
}
function pointer(event) {
  const bounds = element("overlay").getBoundingClientRect();
  const item = state.current;
  if (!item || !bounds.width || !bounds.height) return null;
  const x = Math.max(0, Math.min(item.width - 1, Math.floor((event.clientX - bounds.left) * item.width / bounds.width)));
  const y = Math.max(0, Math.min(item.height - 1, Math.floor((event.clientY - bounds.top) * item.height / bounds.height)));
  return [x,y];
}
async function pick(event) {
  const item = state.current;
  const mark = pointer(event);
  if (!mark || !item) return;
  state.pixel = mark;
  if (op().drawing !== "none") {
    if ((op().drawing === "pair" && state.points.length === 2) || op().drawing === "point") state.points = [];
    if (state.points.length < 24) state.points.push(mark);
    element("clear-marks").disabled = !state.points.length;
    element("marks-status").textContent = state.points.length + (state.points.length === 1 ? " mark" : " marks");
    drawOverlay();
  }
  const observed = await fetchJSON(capURL(item.id,"read") + "?" + settings({x:mark[0],y:mark[1]}));
  if (state.current?.id !== item.id || state.pixel !== mark) return;
  element("point-reading").textContent = "Pixel " + mark.join(", ") + " · " + (observed.centre_rgb === null ? "Unmeasured" : "RGB " + observed.centre_rgb.join(" / "));
  element("save-spot").disabled = !observed.valid;
}
async function listSpots() {
  const item = state.current;
  if (!item) {
    element("spots").replaceChildren();
    return;
  }
  const data = await fetchJSON(capURL(item.id,"spots"));
  if (state.current?.id !== item.id) return;
  state.spots = data.spots;
  const sheet = element("spot-contact");
  sheet.hidden = !state.spots.length;
  sheet.href = capURL(item.id,"spot-sheet.png");
  element("spots").replaceChildren(...data.spots.map(spot => {
    const marker = make("div", spot.title, "spot-item");
    marker.append(make("small", spot.x + ", " + spot.y + " · " + "RGB " + valueLabel(spot.observed.median_rgb)));
    return marker;
  }));
}
function configureField(key, initial) {
  const label = make("label", itemLabel(key), "field");
  const options = {descriptor:["blue_trace","copper_tone","shade"], model:["translation","rigid","affine"], palette:Object.keys(palettes)};
  const entry = options[key] ? make("select") : make("input");
  if (options[key]) entry.append(...options[key].map(value => option(value,value)));
  if (typeof initial === "number") {
    entry.type = "number";
    entry.step = "any";
  }
  entry.value = initial;
  entry.dataset.parameter = key;
  label.append(entry);
  return label;
}
function updateFields() {
  const tool = op();
  if (!tool) return;
  const instructions = {
    polygon:"Click three or more vertices to draw a measurement area. No marks selects the full frame.",
    line:"Click along the trace to add vertices. No marks uses the suggested line.",
    pair:"Click the two required locations on the image.",
    point:"Choose the measured source pixel.",
    none:"Click a pixel for a RGB reading.",
  };
  element("drawing-instructions").textContent = instructions[tool.drawing];
  element("parameter-fields").replaceChildren(...Object.entries(tool.defaults).map(([field, value]) => configureField(field,value)));
  element("advanced").value = "";
  updateSavedOriginalField();
  const examples = {
    overlap: {tiles:[{x:0,y:0},{x:25,y:3}]},
    classify:{training:[{land:"blue_trace",points:[[36,58],[52,58],[52,74],[36,74]]},
                        {land:"copper_tone",points:[[253,58],[272,58],[272,74],[253,74]]}]},
    scale:{references:[{points:[[30,278],[62,278]],length_mm:.64}]},
    "meniscus-ledger":{points:[[43,79],[426,79],[426,152],[43,152]]},
    "liquid-column":{points:[[68,79],[68,155]]},
    "meniscus-repeat":{points:[[51,99],[89,99],[89,115],[51,115]]},
    "wall-ledger":{points:[[45,137],[414,137],[414,230],[45,230]]},
  };
  element("advanced").placeholder = JSON.stringify(examples[operation()] || {});
  configureControlPatches(state.current?.measurement.synthetic && examples[operation()]);
  const others = state.captures.filter(item => item.id !== state.current?.id);
  const extra = element("other-captures");
  if (tool.maximum === 2) {
    const choice = make("select");
    choice.id = "secondary";
    choice.append(option("","Choose a capture"), ...others.map(x => option(x.id,x.measurement.name)));
    const label = make("label","Second capture");
    label.append(choice);
    extra.replaceChildren(label);
  } else if (tool.maximum > 2) {
    const listing = make("div", undefined, "check-list");
    for (const item of others) {
      const label = make("label", item.measurement.name, "check");
      const check = make("input");
      check.value = item.id;
      check.type = "checkbox";
      check.className = "timed-choice";
      label.prepend(check);
      listing.append(label);
    }
    extra.replaceChildren(make("p","Additional captures"), listing);
  } else {
    extra.replaceChildren();
  }
  element("preview").disabled = !state.current;
  element("save").disabled = !state.current;
  element("analysis-result").hidden = true;
}
function configureControlPatches(example) {
  const container = element("control-patches");
  container.replaceChildren();
  container.hidden = !example;
  if (!example) return;
  const demo = make("button", "Load exercise positions");
  demo.type = "button";
  demo.addEventListener("click", () => {
    element("advanced").value = JSON.stringify(example,null,2);
    element("clear-marks").click();
    notice("Exercise positions loaded.");
  });
  container.append(demo);
}

const savedInput = {
  "meniscus-repeat": {source:"meniscus-ledger", parameter:"meniscus_finding", label:"Saved meniscus",
    readout:guide => "original meniscus " + guide.anchor_xy.join(", ")},
  "wall-repeat": {source:"wall-ledger", parameter:"wall_finding", label:"Saved wall profile",
    readout:guide => "original wall row " + guide.anchor_row},
};

function updateSavedOriginalField() {
  const config = savedInput[operation()];
  const field = element("saved-original-field");
  field.hidden = !config;
  if (!config) return;
  element("saved-original-label").textContent = config.label;
  const select = element("saved-original");
  const previous = select.value;
  const available = state.results.filter(item => item.operation === config.source && item.report.guidance);
  select.replaceChildren(option("", "Use the current outline"), ...available.map(item =>
    option(item.id, item.report.captures[0].name + " · " + config.readout(item.report.guidance))
  ));
  if (available.some(item => item.id === previous)) select.value = previous;
}

function useSavedOriginal(params) {
  const config = savedInput[operation()];
  const id = element("saved-original").value;
  if (!config || !id) return;
  const item = state.results.find(result => result.id === id && result.operation === config.source);
  const source = state.captures.find(capture => capture.id === item?.captures[0]);
  const guide = item?.report.guidance;
  const current = state.current;
  if (!source || !guide || guide.grid[0] !== current.height || guide.grid[1] !== current.width
      || Math.abs(source.measurement.mm_per_pixel/current.measurement.mm_per_pixel-1) > .005
      || source.measurement.orientation !== current.measurement.orientation) {
    throw new Error("Choose a repeat on the same detector grid, pixel spacing and orientation.");
  }
  params[config.parameter] = guide;
}

function inputForMeasurement(save) {
  const selected = state.current;
  const tool = op();
  if (!selected) throw new Error("Choose a capture first.");
  const captures = [selected.id];
  if (tool.maximum === 2 && element("secondary")?.value) captures.push(element("secondary").value);
  if (tool.maximum > 2) captures.push(...Array.from(document.querySelectorAll(".timed-choice:checked")).map(item => item.value));
  if (captures.length < tool.minimum) throw new Error("Select at least " + tool.minimum + " captures.");
  const params = {};
  for (const input of document.querySelectorAll("[data-parameter]")) {
    if (!input.value) continue;
    params[input.dataset.parameter] = input.type === "number" ? Number(input.value) : input.value;
  }
  const custom = element("advanced").value.trim();
  if (custom || ["overlap","classify","scale"].includes(operation())) {
    const advanced = JSON.parse(custom || element("advanced").placeholder);
    if (!advanced || typeof advanced !== "object" || Array.isArray(advanced)) throw new Error("Advanced parameters must be a JSON object.");
    Object.assign(params, advanced);
  }
  if (state.points.length) {
    if (tool.drawing === "pair" && state.points.length !== 2) throw new Error("Mark two locations on the image.");
    if (tool.drawing === "line" && state.points.length < 2) throw new Error("Mark at least two profile points.");
    if (tool.drawing === "polygon" && state.points.length < 3) throw new Error("Mark at least three polygon vertices.");
    if (tool.drawing === "pair") params.markers = state.points;
    else if (tool.drawing === "point") [params.x,params.y] = state.points[0];
    else if (tool.drawing !== "none") params.points = state.points;
  }
  if (savedInput[operation()]) useSavedOriginal(params);
  return { operation:operation(), captures, params, save };
}
function metrics(target, statistics) {
  const stats = make("div",undefined,"metrics");
  for (const [name,value] of Object.entries(statistics || {})) {
    const metric = make("div", undefined, "metric");
    metric.append(make("strong",valueLabel(value)), make("small",itemLabel(name)));
    stats.append(metric);
  }
  target.replaceChildren(stats);
}
function profileChart(item) {
  const values =  item.blue_trace_cue || item.reference_blue_trace_cue || item.luminance;
  if (!Array.isArray(values)) return null;
  const finite = values.filter(x => x !== null);
  if (!finite.length) return null;
  const canvas = make("canvas",undefined,"profile-chart");
  canvas.width = 360;
  canvas.height = 120;
  const draw = canvas.getContext("2d");
  const min = Math.min(...finite), max = Math.max(...finite);
  draw.strokeStyle = "#a9e5ae";
  draw.lineWidth = 1.7;
  draw.beginPath();
  let pen = false;
  for (const [index,value] of values.entries()) {
    if (value === null) {pen = false; continue;}
    const x = 8 + index / Math.max(1, values.length - 1) * 344;
    const y = 109 - (value - min) / Math.max(0.01,max - min) * 98;
    if (!pen) draw.moveTo(x,y);
    else draw.lineTo(x,y);
    pen = true;
  }
  draw.stroke();
  return canvas;
}
function reportData(target, report) {
  const result = [];
  if (report.legend) result.push(make("p",report.legend));
  if (report.decision?.reason) result.push(make("p",report.decision.reason));
  if (report.profile) {
    const profile = profileChart(report.profile);
    if (profile) result.push(profile);
  }
  for (const [key, rows] of Object.entries(report)) {
    if (key === "captures" || !Array.isArray(rows) || !rows.length || Array.isArray(rows[0]) || typeof rows[0] !== "object") continue;
    const detail = make("details",undefined,"data-block");
    const summary = make("summary",itemLabel(key) + " · " + rows.length);
    const content = make("div",undefined,"table-scroll");
    const table = make("table");
    const header = make("tr");
    const cols = Object.keys(rows[0]);
    header.append(...cols.map(name => make("th",itemLabel(name))));
    table.append(header);
    for (const row of rows.slice(0, 120)) {
      const tr = make("tr");
      tr.append(...cols.map(name => make("td",valueLabel(row[name]))));
      table.append(tr);
    }
    content.append(table);
    detail.append(summary,content);
    result.push(detail);
  }
  target.replaceChildren(...result);
}
async function measure(save) {
  const body = inputForMeasurement(save);
  notice(save ? "Saving finding…" : "Measuring…");
  element("save").disabled = element("preview").disabled = true;
  try {
    const response = await fetchJSON(surveyURL("measure"), json(body));
    const report = response.report;
    element("analysis-result").hidden = false;
    element("analysis-title").textContent = report.title;
    metrics(element("analysis-stats"), report.statistics);
    reportData(element("analysis-details"), report);
    notice(save ? "Finding saved." : "Measurement complete.");
    if (save) {
      await listFindings();
      await showFinding(response.id);
      showTab("results");
    }
  } finally {
    element("save").disabled = element("preview").disabled = !state.current;
  }
}
function showTab(key) {
  state.tab = key;
  for (const tab of tabs) {
    element(tab + "-panel").hidden = tab !== key;
    if (tab === key) element(tab + "-tab").setAttribute("aria-current", "page");
    else element(tab + "-tab").removeAttribute("aria-current");
  }
  if (key === "dye") {
    dyePaintImage();
    dyeSyncSelectors().catch(err);
  }
}
async function listFindings() {
  if (!state.survey) return;
  const data = await fetchJSON(surveyURL("results"));
  state.results = data.results;
  element("result-count").textContent = data.results.length || "";
  paintFindings();
  updateSavedOriginalField();
}
function paintFindings() {
  const choices = state.results.map(item => {
    const button = make("button",item.title + (item.review ? " · " + item.review.status : ""));
    button.setAttribute("aria-pressed", String(item.id === state.active?.id));
    button.addEventListener("click", () => showFinding(item.id).catch(err));
    return button;
  });
  element("saved-list").replaceChildren(...choices.length ? choices : [make("p","No findings have been saved.")]);
  element("exchange-items").replaceChildren(...state.results.map(item => {
    const label = make("label",item.title,"check");
    const checkbox = make("input");
    checkbox.type = "checkbox";
    checkbox.value = item.id;
    label.prepend(checkbox);
    return label;
  }));
}
async function showFinding(id) {
  const [data, layers] = await Promise.all([fetchJSON(resURL(id)),fetchJSON(resURL(id,"layers"))]);
  state.active = data;
  element("saved-detail").hidden = false;
  element("saved-title").textContent = data.report.title;
  element("saved-info").textContent = longDate(data.created_at) + " · " + data.report.unit + " · " + data.report.captures.map(cap => cap.name).join(", ");
  element("result-layer").replaceChildren(option("none","Measurements only"), ...layers.layers.map(layer => option(layer,itemLabel(layer))));
  if (layers.layers.includes(data.report.default_layer)) element("result-layer").value = data.report.default_layer;
  element("table-choice").replaceChildren(...data.tables.map(table => option(table,itemLabel(table))));
  element("eligible").textContent = data.review.eligibility.reason;
  element("verify-result").disabled = !data.review.eligibility.eligible;
  element("status-history").replaceChildren(...data.review.history.map(row => make("p",row.status + " · " + row.reviewer + " · " + longDate(row.recorded_at) + (row.note ? " · " + row.note : ""))));
  metrics(element("saved-stats"), data.report.statistics);
  reportData(element("saved-data"), data.report);
  updateEvidenceLinks();
  paintFindings();
}
function updateEvidenceLinks() {
  const id = state.active?.id;
  if (!id) return;
  const layer = element("result-layer").value;
  const selected = {layer};
  element("saved-image").src = resURL(id,"view.png") + "?" + settings(selected);
  element("download-plate").href = resURL(id,"plate.png") + "?" + settings(selected);
  element("download-grid").href = resURL(id,"grid.csv");
  element("download-table").href = resURL(id,"table.csv") + "?" + settings({name:element("table-choice").value});
}
async function review(status) {
  const data = state.active;
  if (!data) return;
  const payload = {
    status, revision:data.review.decision?.revision || 0, reviewer:element("reviewer").value,
    note:element("review-note").value,
  };
  await fetchJSON(resURL(data.id,"review"),json(payload));
  await listFindings();
  await showFinding(data.id);
  notice("Inspection decision saved.");
}
async function saveBundle() {
  if (!state.survey) return;
  const ids = Array.from(element("exchange-items").querySelectorAll(":checked")).map(input => input.value);
  if (!ids.length) throw new Error("Mark the findings to include first.");
  const response = await fetch(surveyURL("exchange"), json({results:ids,include_captures:element("with-original").checked}));
  if (!response.ok) throw new Error((await response.json()).error);
  await saveDownload(response,"capillarybench-evidence.zip");
}
async function saveDownload(response, name) {
  const anchor = make("a");
  const href = URL.createObjectURL(await response.blob());
  anchor.href = href;
  anchor.download = name;
  document.body.append(anchor);
  anchor.click();
  anchor.remove();
  window.setTimeout(() => URL.revokeObjectURL(href),3000);
}
const on = (id,event,handler) => element(id).addEventListener(event,handler);
const click = (id,action) => on(id,"click",() => Promise.resolve().then(action).catch(err));
const submit = (id,action) => on(id,"submit",ev => {ev.preventDefault(); Promise.resolve().then(action).catch(err);});
on("overlay","pointermove",ev => {
  const point = pointer(ev);
  if (point) element("cursor-position").textContent = "x " + point[0] + " · y " + point[1];
});
on("overlay","click",ev => pick(ev).catch(err));
on("capture-image","load",drawOverlay);
on("operation","change",() => {resetMarks(); updateFields();});
on("survey-select","change",ev => {if (ev.target.value) loadSurvey(ev.target.value).catch(err);});
on("view-style","change",() => paintView().catch(err));
on("palette","change",() => paintView().catch(err));
on("result-layer","change",updateEvidenceLinks);
on("table-choice","change",updateEvidenceLinks);
click("clear-marks",resetMarks);
click("open-demo",async () => {
  notice("Opening the surface plate…");
  const survey = await fetchJSON("/api/workspaces/demo",json({}));
  await listSurveys();
  await loadSurvey(survey.id);
  notice("Demo strip ready.");
});
click("new-survey",() => element("survey-dialog").showModal());
click("upload-capture",() => element("upload-dialog").showModal());
click("save-spot",() => element("spot-dialog").showModal());
for (const key of tabs) click(key + "-tab",() => showTab(key));
for (const button of document.querySelectorAll("[data-close]")) button.addEventListener("click",() => element(button.dataset.close).close());
click("preview",() => measure(false));
click("save",() => measure(true));
click("retake-result",() => review("retake"));
click("reproduce-result",async () => {
  if (!state.active) return;
  const data = await fetchJSON(resURL(state.active.id,"reproduce"),json({}));
  notice(data.match ? "The rerun matches the saved report and all measurement planes." : "One or more saved measurements differ from a rerun.", !data.match);
});
click("export-exchange",saveBundle);
click("export-field-sheet",async () => {
  if (!state.survey) return;
  const ids = Array.from(element("exchange-items").querySelectorAll(":checked")).map(input => input.value);
  if (!ids.length) throw new Error("Mark the findings to include first.");
  const response = await fetch(surveyURL("field-sheet.pdf"),json({results:ids}));
  if (!response.ok) throw new Error((await response.json()).error);
  await saveDownload(response,"capillarybench-field-sheet.pdf");
});
submit("batch-form",async () => {
  if (!state.survey) throw new Error("Open the target survey first.");
  const form = element("batch-form");
  const data = await fetchJSON(surveyURL("intake/preview"),{method:"POST",body:new FormData(form)});
  state.batch = {survey:state.survey.id, file:form.elements.bundle.files[0], checksum:data.checksum};
  element("batch-verification").replaceChildren(
    make("p",data.title + " · " + data.count + " capture(s)"),
    ...data.captures.map(item => make("p",item.name + " · " + item.measured_pixels + " measured pixels"))
  );
  element("batch-commit").disabled = false;
});
click("batch-commit",async () => {
  const form = element("batch-form");
  const batch = state.batch;
  if (!state.survey || !batch || batch.survey !== state.survey.id || batch.file !== form.elements.bundle.files[0]) {
    throw new Error("Preview the selected capture archive in this survey first.");
  }
  const body = new FormData(form);
  body.set("checksum",batch.checksum);
  const data = await fetchJSON(surveyURL("intake/commit"),{method:"POST",body});
  await loadSurvey(state.survey.id);
  element("batch-commit").disabled = true;
  notice(data.previously_imported ? "This capture archive was previously imported." : "Capture archive imported.");
});
submit("survey-form",async () => {
  const form = element("survey-form");
  const survey = await fetchJSON("/api/workspaces",json(Object.fromEntries(new FormData(form))));
  element("survey-dialog").close();
  form.reset();
  await listSurveys();
  await loadSurvey(survey.id);
});
submit("upload-form",async () => {
  if (!state.survey) return;
  const form = element("upload-form");
  const item = await fetchJSON(surveyURL("captures"),{method:"POST",body:new FormData(form)});
  element("upload-dialog").close();
  form.reset();
  await listSurveys();
  await loadSurvey(state.survey.id,item.id);
  notice("Capture saved.");
});
submit("spot-form",async () => {
  if (!state.current || !state.pixel) return;
  const form = element("spot-form");
  const body = Object.fromEntries(new FormData(form));
  [body.x,body.y] = state.pixel;
  await fetchJSON(capURL(state.current.id,"spots"),json(body));
  element("spot-dialog").close();
  form.reset();
  await listSpots();
});
submit("review-form",() => review("verified"));
submit("check-exchange",async () => {
  const form = element("check-exchange");
  const response = await fetchJSON("/api/exchange/verify",{method:"POST",body:new FormData(form)});
  element("restore-exchange").hidden = !response.originals.every(item => item.original_included);
  element("exchange-verification").replaceChildren(
    make("p",response.survey + " · " + response.results.length + " findings · all declared checksums verified."),
    ...response.originals.map(item => make("p",item.name + " · " + (item.original_included ? "Original plane checked" : "Reference only")))
  );
});
click("restore-exchange",async () => {
  const form = element("check-exchange");
  const data = await fetchJSON("/api/exchange/restore",{method:"POST",body:new FormData(form)});
  await listSurveys();
  await loadSurvey(data.survey.id);
  notice("Restored " + data.results + " findings for independent review.");
});
// ---------------------------------------------------------------------------
// Dye reference rack workflow (ledger, mixer work order, same-grid repeat)
// ---------------------------------------------------------------------------

const dyeExercise = {
  tubes: [
    {tube:"D1", window:[[30,52],[66,198]], fill_line:[48,168], colour_point:[48,194], sealed_sample:false},
    {tube:"D2", window:[[90,52],[126,198]], fill_line:[108,168], colour_point:[108,194], sealed_sample:false},
    {tube:"D3", window:[[150,52],[186,198]], fill_line:[168,168], colour_point:[168,194], sealed_sample:false},
    {tube:"D4", window:[[210,52],[246,198]], fill_line:[228,168], colour_point:[228,194], sealed_sample:false},
    {tube:"D5", window:[[270,52],[306,198]], fill_line:[288,168], colour_point:[288,194], sealed_sample:false},
    {tube:"D6", window:[[330,52],[366,198]], fill_line:[348,168], colour_point:[348,194], sealed_sample:false},
    {tube:"D7", window:[[390,52],[426,198]], fill_line:[408,168], colour_point:[408,194], sealed_sample:true},
    {tube:"D8", window:[[450,52],[486,198]], fill_line:[468,168], colour_point:[468,194], sealed_sample:true},
  ],
  calibration: [
    {grey:0.835, concentration:"0"}, {grey:0.7375, concentration:"1/8"},
    {grey:0.655, concentration:"1/4"}, {grey:0.49, concentration:"1/2"},
    {grey:0.4075, concentration:"5/8"}, {grey:0.325, concentration:"3/4"},
    {grey:0.15, concentration:"1"},
  ],
};
const dyeTargetsExample = [
  {tube:"D1", concentration:"1/8"}, {tube:"D2", concentration:"1/8"},
];

function dyeCurrent() {
  return state.captures.find(item => item.id === state.current?.id) || state.captures[0] || null;
}
function dyeMeasurePayload(extra, save) {
  const selected = dyeCurrent();
  if (!selected) throw new Error("Open a dye rack capture first.");
  return { operation: extra.operation, captures: [selected.id], params: extra.params, save };
}
function dyeParseAnnotations() {
  const raw = element("dye-annotations").value.trim();
  if (!raw) throw new Error("Paste the tube annotation JSON (tubes and calibration).");
  const data = JSON.parse(raw);
  if (!data || typeof data !== "object" || !Array.isArray(data.tubes)) {
    throw new Error("Annotation JSON must contain a tubes array.");
  }
  if (!Array.isArray(data.calibration) || data.calibration.length < 2) {
    throw new Error("Provide at least two same-optical-path grey-code calibration entries.");
  }
  return data;
}
function dyeLedgerParams() {
  const data = dyeParseAnnotations();
  return {
    tubes: data.tubes, calibration: data.calibration,
    edge_minimum: Number(element("dye-edge").value),
    line_tolerance_rows: Number(element("dye-tolerance").value),
    colour_radius_px: Number(element("dye-radius").value),
    calibration_snap: Number(element("dye-snap").value),
  };
}
function dyeRenderStats(target, statistics) {
  metrics(target, statistics);
}
function dyeStatusPill(value) {
  const span = make("span", value, "pill " + (value === "pass" ? "pass" : value === "fail" ? "fail" : "warn"));
  return span;
}
function dyeShowReport(report) {
  element("dye-result").hidden = false;
  element("dye-result-title").textContent = report.title;
  dyeRenderStats(element("dye-stats"), report.statistics);
  const host = element("dye-details");
  const blocks = [];
  if (report.decision?.reason) blocks.push(make("p", report.decision.reason));
  if (report.legend) blocks.push(make("p", report.legend, "dye-hint"));
  const tableKeys = [
    "tubes", "missing_read_points", "calibration", "work_order", "targets",
    "starting_concentrations", "final_concentrations", "opened_sealed_samples",
    "retained_sealed_samples", "product_checks", "retained_sample_checks",
    "observed_errors", "meniscus_revalidation",
  ];
  for (const key of tableKeys) {
    const rows = report[key];
    if (!Array.isArray(rows) || !rows.length) continue;
    const detail = make("details", undefined, "data-block");
    detail.open = ["tubes", "work_order", "product_checks", "retained_sample_checks", "observed_errors", "missing_read_points"].includes(key);
    const summary = make("summary", itemLabel(key) + " · " + rows.length);
    const scroll = make("div", undefined, "table-scroll");
    const table = make("table");
    const header = make("tr");
    const cols = Object.keys(rows[0]);
    header.append(...cols.map(name => make("th", itemLabel(name))));
    table.append(header);
    for (const row of rows.slice(0, 120)) {
      const tr = make("tr");
      for (const name of cols) {
        const td = make("td");
        if (name === "status") td.append(dyeStatusPill(String(row[name])));
        else td.textContent = valueLabel(row[name]);
        tr.append(td);
      }
      table.append(tr);
    }
    scroll.append(table);
    detail.append(summary, scroll);
    blocks.push(detail);
  }
  host.replaceChildren(...blocks);
}
async function dyeRun(operation, params, save) {
  const body = dyeMeasurePayload({ operation, params }, save);
  const response = await fetchJSON(surveyURL("measure"), json(body));
  dyeShowReport(response.report);
  if (save) {
    await listFindings();
    await dyeSyncSelectors();
    notice("Dye finding saved.");
  }
  return response;
}
async function dyeLedger(save) {
  const params = dyeLedgerParams();
  const response = await dyeRun("dye-rack-ledger", params, save);
  if (save) {
    state.dyeLedger = response.report;
    const saved = state.results.find(item => item.operation === "dye-rack-ledger");
    if (saved) {
      element("dye-ledger-choice").value = saved.id;
      element("dye-repeat-ledger").value = saved.id;
    }
  }
  return response;
}
function dyeSelectedLedgerReport() {
  const id = element("dye-ledger-choice").value;
  const finding = state.results.find(item => item.id === id && item.operation === "dye-rack-ledger");
  if (!finding) throw new Error("Choose a saved dye rack ledger.");
  return finding.report;
}
function dyePlanParams(save) {
  const ledger = dyeSelectedLedgerReport();
  let targets;
  try {
    targets = JSON.parse(element("dye-targets").value.trim() || "[]");
  } catch {
    throw new Error("Finished tube targets must be a JSON array of {tube, concentration}.");
  }
  if (!Array.isArray(targets) || !targets.length) throw new Error("Add at least one finished tube target.");
  return {
    ledger_finding: ledger, max_mixes: Number(element("dye-max-mixes").value), targets,
  };
}
async function dyePlan(save) {
  const params = dyePlanParams();
  const response = await dyeRun("dye-mix-plan", params, save);
  if (!response.report.decision.feasible) {
    notice(save
      ? "No work order saved: the rack cannot be made up within the given mixer operations."
      : "No work order would be issued: infeasible within the given mixer operations.", true);
  }
  if (save && response.report.decision.feasible) state.dyePlan = response.report;
  return response;
}
async function dyeRepeat(save) {
  const ledgerId = element("dye-repeat-ledger").value;
  const ledgerFinding = state.results.find(item => item.id === ledgerId && item.operation === "dye-rack-ledger");
  if (!ledgerFinding) throw new Error("Choose the saved ledger for the repeat check.");
  const repeatId = element("dye-repeat-capture").value;
  if (!repeatId) throw new Error("Choose the independent same-grid repeat photo.");
  const planId = element("dye-repeat-plan").value;
  const planFinding = state.results.find(item => item.id === planId && item.operation === "dye-mix-plan");
  const params = {
    ledger_finding: ledgerFinding.report,
    concentration_tolerance: Number(element("dye-conc-tolerance").value),
  };
  if (planFinding) params.plan_finding = planFinding.report;
  const body = { operation: "dye-rack-repeat", captures: [repeatId], params, save };
  const response = await fetchJSON(surveyURL("measure"), json(body));
  dyeShowReport(response.report);
  if (save) {
    await listFindings();
    await dyeSyncSelectors();
    notice("Repeat finding saved.");
  }
  return response;
}
function dyeOption(id, title) {
  return option(id, title);
}
async function dyeSyncSelectors() {
  const ledgers = state.results.filter(item => item.operation === "dye-rack-ledger");
  const plans = state.results.filter(item => item.operation === "dye-mix-plan");
  const fill = (selectId, items, emptyLabel, labeler) => {
    const select = element(selectId);
    const previous = select.value;
    select.replaceChildren(dyeOption("", emptyLabel), ...items.map(item => dyeOption(item.id, labeler(item))));
    if (items.some(item => item.id === previous)) select.value = previous;
  };
  fill("dye-ledger-choice", ledgers, "Choose a saved ledger",
    item => item.report.captures[0]?.name + " · " + item.report.statistics.mixer_eligible_tubes + " eligible");
  fill("dye-repeat-ledger", ledgers, "Choose a saved ledger",
    item => item.report.captures[0]?.name + " · ledger");
  fill("dye-repeat-plan", plans, "No work order (geometry only)",
    item => item.report.decision.feasible ? item.report.statistics.requested_mixes + " mixes" : "infeasible plan");
  const repeatSelect = element("dye-repeat-capture");
  const priorRepeat = repeatSelect.value;
  repeatSelect.replaceChildren(...state.captures.map(item => dyeOption(item.id, item.measurement.name)));
  if (state.captures.some(item => item.id === priorRepeat)) repeatSelect.value = priorRepeat;
  else if (state.captures.length > 1) repeatSelect.value = state.captures[1].id;
}
function dyePaintImage() {
  const selected = dyeCurrent();
  const figure = element("dye-figure");
  if (!selected) {
    element("dye-empty").hidden = false;
    figure.hidden = true;
    return;
  }
  element("dye-empty").hidden = true;
  figure.hidden = false;
  const img = element("dye-image");
  img.src = capURL(selected.id, "view.png") + "?view=original";
  img.onload = () => {
    const canvas = element("dye-overlay");
    canvas.width = selected.width;
    canvas.height = selected.height;
    dyeDrawOverlay();
  };
}
function dyeDrawOverlay() {
  const canvas = element("dye-overlay");
  const context = canvas.getContext("2d");
  context.clearRect(0, 0, canvas.width, canvas.height);
  let data;
  try { data = JSON.parse(element("dye-annotations").value); } catch { return; }
  if (!data?.tubes) return;
  context.lineWidth = Math.max(1, canvas.width / 450);
  for (const tube of data.tubes) {
    const colour = tube.sealed_sample ? "#f6c177" : "#9ad8da";
    context.strokeStyle = colour;
    context.fillStyle = colour + "33";
    const w = tube.window;
    if (Array.isArray(w) && w.length === 2) {
      const x0 = Math.min(w[0][0], w[1][0]), x1 = Math.max(w[0][0], w[1][0]);
      const y0 = Math.min(w[0][1], w[1][1]), y1 = Math.max(w[0][1], w[1][1]);
      context.strokeRect(x0, y0, x1 - x0, y1 - y0);
    }
    if (tube.fill_line) {
      context.strokeStyle = "#ecf4c2";
      context.beginPath();
      context.moveTo(tube.fill_line[0] - 12, tube.fill_line[1]);
      context.lineTo(tube.fill_line[0] + 12, tube.fill_line[1]);
      context.stroke();
    }
    if (tube.colour_point) {
      context.fillStyle = "#f49fb4";
      context.beginPath();
      context.arc(tube.colour_point[0], tube.colour_point[1], Math.max(2, canvas.width / 220), 0, 2 * Math.PI);
      context.fill();
    }
    context.fillStyle = "#ffffff";
    context.font = `${Math.max(9, canvas.width / 46)}px sans-serif`;
    if (tube.fill_line) context.fillText(String(tube.tube), tube.fill_line[0] - 8, Math.max(10, (Array.isArray(w) ? w[0][1] : 10) - 3));
  }
}
function dyePointer(event) {
  const bounds = element("dye-overlay").getBoundingClientRect();
  const selected = dyeCurrent();
  if (!selected || !bounds.width) return null;
  const x = Math.max(0, Math.min(selected.width - 1, Math.floor((event.clientX - bounds.left) * selected.width / bounds.width)));
  const y = Math.max(0, Math.min(selected.height - 1, Math.floor((event.clientY - bounds.top) * selected.height / bounds.height)));
  return [x, y];
}
async function bootDye() {
  element("dye-annotations").value = JSON.stringify({tubes: [], calibration: []}, null, 2);
  element("dye-targets").value = JSON.stringify(dyeTargetsExample, null, 2);
  element("dye-annotations").addEventListener("input", dyeDrawOverlay);
  element("dye-overlay").addEventListener("pointermove", event => {
    const point = dyePointer(event);
    if (point) element("dye-cursor").textContent = "x " + point[0] + " · y " + point[1] + " (click to copy a [x, y] point)";
  });
  element("dye-overlay").addEventListener("click", event => {
    const point = dyePointer(event);
    if (!point) return;
    navigator.clipboard?.writeText(JSON.stringify(point)).catch(() => {});
    element("dye-cursor").textContent = "Copied " + JSON.stringify(point) + " — paste it into a fill_line or colour_point field.";
  });
  click("dye-load-geometry", () => {
    element("dye-annotations").value = JSON.stringify(dyeExercise, null, 2);
    element("dye-targets").value = JSON.stringify(dyeTargetsExample, null, 2);
    dyeDrawOverlay();
    notice("Exercise geometry loaded for the D-12 dye rack.");
  });
  click("dye-ledger-preview", () => dyeLedger(false));
  click("dye-ledger-save", () => dyeLedger(true));
  click("dye-plan-preview", () => dyePlan(false));
  click("dye-plan-save", () => dyePlan(true));
  click("dye-repeat-run", () => dyeRepeat(false));
  click("dye-repeat-save", () => dyeRepeat(true));
  click("open-dye-demo", async () => {
    notice("Opening dye rack D-12…");
    const survey = await fetchJSON("/api/workspaces/dye-demo", json({}));
    await listSurveys();
    await loadSurvey(survey.id);
    showTab("dye");
    await dyeSyncSelectors();
    notice("Dye rack D-12 ready. Load exercise geometry to begin.");
  });
}

async function boot() {
  bootDye();
  const toolData = await fetchJSON("/api/tools");
  setTools(toolData.tools);
  updateFields();
  await listSurveys();
  let recent = null;
  try { recent = JSON.parse(localStorage.getItem("capillarybench-last")); } catch {}
  if (recent?.survey && state.workspaces.some(item => item.id === recent.survey)) await loadSurvey(recent.survey,recent.capture);
  await dyeSyncSelectors();
  dyePaintImage();
}
boot().catch(err);
