import { createViewer } from "./viewer.js";

const STAGES = {
  M4: ["Concept design", "Inspect parametric CAD, the LC4 load path and manufacturability checks."],
  M5: ["Concept screening", "Compare manufacturing, cost and analytical structural estimates."],
  M6: ["Design risk · DFMEA", "Inspect failure modes, special characteristics and linked controls."],
  M7: ["Verification plan", "Trace requirements into CAE cases and physical tests."],
  M8: ["CAE preparation", "Inspect mesh quality and export the CalculiX solver inputs."],
  audit: ["Run log & exports", "Follow the stage history and download the run artifacts."],
};
const LABELS = {
  thickness_mm: "Sheet thickness", height_mm: "Riser height", base_length_mm: "Base length",
  base_width_mm: "Base width", top_flange_length_mm: "Top flange length",
  side_flange_height_mm: "Side flange height", inside_bend_radius_mm: "Inside bend radius",
  rib_depth_mm: "Rib depth", rib_width_mm: "Rib width",
};
const TEMPLATE_FIELDS = {
  hat_with_rib: ["rib_depth_mm", "rib_width_mm"],
  gusseted_L: ["side_flange_height_mm"],
};
const TITLE = {
  hat_with_rib: "Ribbed hat", flanged_L: "Flanged L", u_channel: "U-channel", gusseted_L: "Gusseted L",
  cadquery_reference: "CadQuery rear bracket",
};
const FLOW = {
  M4: ["Bracket specification and load cases", "STEP concepts and DFM findings  M5"],
  M5: ["M4 concepts and DFM findings", "Weighted ranking and selected CAD  M6 and M8"],
  M6: ["Selected concept and requirements", "Risk controls and proposed tests  M7"],
  M7: ["Requirements and DFMEA detections", "CAE load cases and RTM  M8"],
  M8: ["Selected STEP, DVP load cases and CAE SOP", "C3D10 mesh and decks  M9 analysis"],
};
const $ = id => document.getElementById(id);
const escapeHtml = value => String(value ?? "-").replace(/[&<>"']/g, char => ({
  "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;",
})[char]);
const enc = encodeURIComponent;
const fmt = (value, digits = 2) => value == null ? "-" : Number(value).toLocaleString(undefined, {
  maximumFractionDigits: digits,
});
const day = value => value ? new Date(value).toLocaleString(undefined, { dateStyle: "short", timeStyle: "short" }) : "";
const badge = (text, kind = "") => '<span class="pill ' + kind + '">' + escapeHtml(text) + "</span>";
const row = values => "<tr>" + values.map(value => "<td>" + value + "</td>").join("") + "</tr>";
const table = (headings, rows) => '<div class="table-wrap"><table><thead><tr>' +
  headings.map(h => "<th scope=\"col\">" + escapeHtml(h) + "</th>").join("") +
  "</tr></thead><tbody>" + rows.join("") + "</tbody></table></div>";
const list = values => "<ul>" + values.map(value => "<li>" + escapeHtml(value) + "</li>").join("") + "</ul>";
const card = (title, html) => '<article class="card"><h2>' + escapeHtml(title) + "</h2>" + html + "</article>";
const section = (title, html) => '<section class="inspector-part"><h2>' + escapeHtml(title) + "</h2>" + html + "</section>";
const metric = (label, value) => '<div class="metric"><small>' + escapeHtml(label) +
  "</small><strong>" + escapeHtml(value) + "</strong></div>";
const conceptId = item => item.artifact.parameters.concept_id;
const conceptLabel = item => TITLE[item.artifact.parameters.template_name] + " · " + fmt(item.artifact.parameters.thickness_mm) + " mm";

const RANGES = {
  thickness_mm:[2,3.2,.05], height_mm:[15,100,.5], base_length_mm:[55,140,.5], base_width_mm:[25,90,.5],
  top_flange_length_mm:[10,70,.5], inside_bend_radius_mm:[1,10,.1], side_flange_height_mm:[0,60,.5],
  rib_depth_mm:[0,15,.5], rib_width_mm:[0,25,.5],
};
const CORE = ["thickness_mm","height_mm","base_length_mm","base_width_mm"];
const state = {stage:"M4", display:"cad", runs:[], data:null, run:"", concept:"", camera:"iso", draft:{}, drawer:false};
let viewer, viewKey="", generation=0, busy=false, syncing=false, coreKey="";
let preview, timer, version=0, pending=false, previewError="", blueprint="", feature="";
const hasDraft = () => Object.keys(state.draft).length > 0;
const locked = () => state.runs.some(run => ["running","awaiting_review"].includes(run.status));
const currentConcept = () => state.data?.concepts.find(item => conceptId(item) === state.concept);
const lastReview = stage => state.data?.reviews[stage]?.at(-1);
const stageAudit = stage => state.data?.audit.find(entry => entry.module_id === stage);
const base = () => "/api/runs/" + enc(state.run);
const fileUrl = file => base() + "/files/" + file.split("/").map(enc).join("/");
function link(file, label) {
  return '<a class="button" href="' + fileUrl(file) + '">' + escapeHtml(label || file.split("/").at(-1)) + "</a>";
}
function fileLinks(predicate) {
  return '<div class="export-grid">' + state.data.files.filter(predicate).map(file => link(file)).join("") + "</div>";
}
async function api(route, body) {
  const options = body ? { method:"POST", headers:{"Content-Type":"application/json"}, body:JSON.stringify(body) } : {};
  const response = await fetch(route, options);
  const data = await response.json();
  if (!response.ok) throw new Error(data.error || "Request failed.");
  return data;
}
function message(text="") {
  $("message").textContent = text;
  $("message").hidden = !text;
}
function pressed(key, value) {
  document.querySelectorAll("[data-"+key+"]").forEach(button =>
    button.setAttribute("aria-pressed", button.dataset[key] === value));
}
function controls() {
  const options = state.runs.map(run => {
    const label = run.id === "full_m4_m8_demo" ? "Baseline demo" :
      (run.model_source === "cadquery" ? "CadQuery " : "") +
      (run.parent ? "Revision" : run.gated ? "Gated run" : "Demo run") + " · " + day(run.created_at);
    return '<option value="' + escapeHtml(run.id) + '">' + escapeHtml(label) + "</option>";
  }).join("");
  if ($("run-select").innerHTML !== options) $("run-select").innerHTML = options;
  $("run-select").value = state.run;
  $("run-select").disabled = !state.runs.length;
  $("run-new").disabled = busy || locked() || pending || Boolean(previewError);
  $("model-source").disabled = hasDraft();
  $("run-new").title = hasDraft() ? "Run M4-M8 on this draft" : "Run M4-M8 with the selected model source";
  $("register").disabled = !currentConcept() || pending || Boolean(previewError);
}
function renderCanvas() {
  const item = currentConcept();
  $("viewport-label").textContent = item ? conceptId(item) : "";
  $("cad-canvas").hidden = state.display !== "cad";
  $("topology-view").hidden = state.display !== "topology";
  pressed("display", state.display);
  if (state.display === "topology") {
    const image = "m4_concepts/load_path.png";
    $("cad-message").textContent = "";
    $("topology-view").innerHTML = state.data?.files.includes(image) ?
      '<figure><img src="' + fileUrl(image) + '" alt="SIMP material density map"><figcaption>LC4 · 13 kN sizing load · X–Z design plane</figcaption></figure>' :
      "Run M4 to generate the topology image.";
  } else {
    loadGeometry(item);
  }
}
async function loadGeometry(item) {
  const key = item ? state.run + "/" + conceptId(item) : "";
  if (key && key === viewKey) { viewer?.resize(); return; }
  const request = ++generation;
  viewKey = key;
  $("cad-message").textContent = item ? "Loading STEP geometry…" : state.data?.status === "running" ?
    "Generating bracket concepts…" : "Solve to generate seat bracket concepts.";
  if (!item) { viewer?.clear(); return; }
  try {
    viewer ??= createViewer($("cad-canvas"));
    const model = await api(base()+"/geometry/"+enc(conceptId(item)));
    if (request !== generation || preview) return;
    viewer.load(model, item.artifact.tagged_regions);
    state.camera = "iso";
    pressed("view", "iso");
    $("cad-message").textContent = "";
  } catch (error) {
    if (request === generation) {
      $("cad-message").textContent = "3D preview unavailable. Download STEP from the results panel.";
      console.error(error);
    }
  }
}
function clearDraft() {
  clearTimeout(timer);
  ++version; ++generation;
  state.draft = {};
  preview = null;
  previewError = coreKey = viewKey = feature = blueprint = "";
  pending = false;
  viewer?.clearBlueprint();
  $("feature-caption").textContent = "";
}
function setDraft(values) {
  const item = currentConcept();
  if (!item) return;
  for (const [key,value] of Object.entries(values)) {
    if (!Number.isFinite(value)) continue;
    if (item.artifact.parameters[key] === value) delete state.draft[key];
    else state.draft[key] = value;
    if ($("range-"+key)) $("range-"+key).value = value;
    if ($("input-"+key)) $("input-"+key).value = value;
  }
  const request = ++version;
  clearTimeout(timer);
  pending = true;
  previewError = "";
  controls();
  renderMetrics();
  timer = setTimeout(() => rebuildPreview(request), 170);
}
async function rebuildPreview(request) {
  if (!currentConcept()) return;
  try {
    const result = await api("/api/preview", {run:state.run, concept:state.concept, parameters:{...state.draft}});
    if (request !== version) return;
    preview = hasDraft() ? result : null;
    viewer ??= createViewer($("cad-canvas"));
    viewer.load(result.geometry, result.artifact.tagged_regions, true);
    viewer.showBlueprint(Boolean(blueprint));
    viewer.selectRegion(feature);
    $("cad-message").textContent = "";
    message();
  } catch (error) {
    if (request !== version) return;
    previewError = error.message;
    message(previewError);
  } finally {
    if (request === version) {
      pending = false;
      renderMetrics();
      controls();
    }
  }
}
function renderCore() {
  const items = state.data?.concepts || [], item = currentConcept();
  const signature = state.run + "/" + state.concept + "/" + items.length + "/" + blueprint;
  if (coreKey === signature) return;
  coreKey = signature;
  if (!item) { $("core-panel").textContent = "Solve to generate concepts."; return; }
  const parameters = item.artifact.parameters;
  function slider(key) {
    const [min,max,step] = RANGES[key], value = state.draft[key] ?? parameters[key];
    return '<div class="wb-slider"><label class="wb-label" for="input-'+key+'"><span>'+LABELS[key]+
      '</span><input type="number" id="input-'+key+'" data-dimension="'+key+'" step="any" value="'+value+
      '"><span class="wb-unit">mm</span></label><div class="wb-track"><input type="range" id="range-'+key+
      '" aria-label="'+LABELS[key]+' slider" data-dimension="'+key+'" min="'+min+'" max="'+max+'" step="'+step+
      '" value="'+value+'"></div><div class="wb-scale"><span>'+min+'</span><span>'+max+'</span></div></div>';
  }
  const extra = ["top_flange_length_mm","inside_bend_radius_mm",...(TEMPLATE_FIELDS[parameters.template_name] || [])];
  const choices = items.map(candidate => {
    const cid = conceptId(candidate);
    return '<option value="'+escapeHtml(cid)+'"'+(cid===state.concept?" selected":"")+">"+
      escapeHtml(cid.split("_")[0]+" / "+conceptLabel(candidate))+"</option>";
  }).join("");
  $("core-panel").innerHTML = CORE.map(slider).join("")+'<details><summary>Additional dimensions</summary>'+
    extra.map(slider).join("")+'</details><div class="wb-core-foot"><label class="sr-only" for="concept-select">Concept</label>'+
    '<select id="concept-select">'+choices+'</select><button id="reset-draft">reset</button></div>'+
    (blueprint?'<p class="wb-n" style="margin-top:6px">Blueprint registered</p>':"");
}
function hudRow(label, value) {
  return '<div class="wb-hud-row"><span>'+escapeHtml(label)+'</span><strong>'+escapeHtml(value)+'</strong></div>';
}
function finding(text, kind) {
  return '<details class="wb-finding"><summary><span>'+escapeHtml(text.split(":")[0])+'</span>'+
    badge(kind==="bad"?"Flagged":"Warning",kind)+"</summary><p>"+escapeHtml(text)+"</p></details>";
}
function renderMetrics() {
  const saved = currentConcept(), shown = preview || saved;
  if (!shown) { $("concept-metrics").textContent = "Awaiting CAD."; $("inspector").textContent = ""; return; }
  const art = shown.artifact, dfm = shown.dfm;
  const status = pending ? "Rebuilding…" : previewError ? "Draft invalid" : preview ? "Draft CAD" : "Saved CAD";
  $("concept-metrics").innerHTML = [
    hudRow("Geometry",status),hudRow("Mass / target",fmt(art.mass_g)+" / 300 g"),
    hudRow("Envelope X × Y × Z",art.bbox_mm.map(v=>fmt(v)).join(" × ")+" mm"),
    hudRow("Manufacturability",dfm.passed?"PASS":"FLAGGED"),
  ].join("");
  const m5 = state.data?.screening.scores?.find(score=>score.concept_id===state.concept);
  const mesh = state.data?.mesh;
  $("inspector").innerHTML = section("Findings",dfm.violations.map(t=>finding(t,"bad")).join("")+
    dfm.warnings.map(t=>finding(t,"warn")).join("")+(!dfm.warnings.length&&!dfm.violations.length?badge("DFM passed","good"):""))+
    section("Tagged interfaces",'<div class="export-grid">'+art.tagged_regions.map(region=>'<button data-feature="'+
      escapeHtml(region.tag)+'" aria-pressed="'+(region.tag===feature)+'">'+escapeHtml(region.tag.replaceAll("_"," "))+
      "</button>").join("")+"</div>")+
    (m5?section("Saved screening",hudRow("Weighted score",fmt(m5.weighted_score))+hudRow("Estimated cost","₹"+fmt(m5.estimated_cost_inr))+
      hudRow("Used downstream",state.concept===state.data.screening.selected_concept_id?"Yes":"No")):"")+
    (mesh?.concept_id===state.concept?section("Saved CAE",hudRow(mesh.element_type+" elements",fmt(mesh.element_count))+
      hudRow("Configured mesh checks",mesh.sop_compliant?"PASS":"FLAGGED")):"")+
    '<div class="inspector-part export-grid">'+link("m4_concepts/"+state.concept+".step","download saved STEP")+"</div>";
}
function renderSolver() {
  const data = state.data;
  $("solver-log").innerHTML = (data?.audit || []).slice(-5).map(entry=>'<div class="wb-log-row"><b>'+
    escapeHtml(entry.module_id)+'</b><span>'+escapeHtml(entry.step_name.replaceAll("_"," "))+"</span></div>").join("");
  const text = data?.gate ? data.gate+" · awaiting engineer review" : data?.status==="running" ?
    "Running "+(Object.keys(STAGES)[data.audit.length] || "pipeline") : "";
  $("phase").textContent = text;
  $("phase").hidden = !text;
}
function renderM5(data) {
  const scr = data.screening;
  if (!scr.scores) return "";
  const proxy = data.concepts.find(item => item.artifact.screening_family)?.artifact.screening_family;
  const rows = scr.scores.map(score => {
    const cells = row([
      '<button data-concept="' + escapeHtml(score.concept_id) + '">' + escapeHtml(score.concept_id) + "</button>",
      badge(score.dfm_pass ? "Pass" : "Flagged", score.dfm_pass ? "good" : "bad"),
      fmt(score.weighted_score), fmt(score.mass_g), fmt(score.estimated_cost_inr),
      fmt(score.coarse_max_von_mises_MPa), fmt(score.coarse_vertical_stiffness_kN_mm), fmt(score.coarse_first_mode_Hz),
    ]);
    return score.concept_id === scr.selected_concept_id ? cells.replace("<tr>", '<tr class="recommended">') : cells;
  });
  return card("Weighted decision matrix", '<p class="muted">' +
    (proxy ? "CadQuery cost and structural estimates use the " + escapeHtml(TITLE[proxy]) + " proxy." :
      "Structural values are analytical estimates.") + '</p>' +
    table(["Concept", "DFM", "Score", "Mass (g)", "Cost (?)", "Stress (MPa)", "Kz (kN/mm)", "Mode (Hz)"], rows)) +
    card("Recommended concept · " + scr.recommended_concept_id, "<p>" + escapeHtml(scr.selection_rationale) + "</p>" +
      (scr.selected_concept_id !== scr.recommended_concept_id ? "<p>Engineer selected <strong>" +
        escapeHtml(scr.selected_concept_id) + "</strong>.</p>" : ""));
}

function renderM6(data) {
  if (!data.dfmea.length) return "";
  return card("Failure modes", table(["ID", "Failure mode", "S / O / D", "Action priority", "Special characteristic"], data.dfmea.map(item => row([
    escapeHtml(item.item_id), "<strong>" + escapeHtml(item.failure_mode) + "</strong>" +
      '<details><summary>Effect, cause and controls</summary>' +
      list([item.failure_effect, item.failure_cause, item.prevention_control, item.detection_control]) +
      '<p class="small">' + escapeHtml([...item.function_and_req_ids, item.linked_dvp_id].filter(Boolean).join(" · ")) + "</p></details>",
    [item.severity, item.occurrence, item.detection].map(escapeHtml).join(" / "),
    badge(item.action_priority === "PENDING_REVIEW" ? "Pending" : item.action_priority, item.action_priority === "H" ? "bad" : "warn"),
    escapeHtml(item.special_characteristic),
  ]))));
}

function renderM7(data) {
  const dvp = data.dvp;
  if (!dvp.cae_load_cases) return "";
  function loadCases(title, cases) {
    return card(title, table(["Case", "Test", "Acceptance criterion", "Requirements"], cases.map(item => row([
      escapeHtml(item.load_case_id), escapeHtml(item.name) +
        '<details><summary>Setup</summary>' +
        list([item.analysis_type, "Fixture: " + item.fixture_tags.join(", "), "Load target: " + item.load_target_tag,
          "Force (N): " + item.force_vector_N.join(", "), "Moment (N·m): " + item.moment_vector_Nm.join(", "),
          "Samples: " + (item.sample_size || "-"), "Instrumentation: " + (item.instrumentation.join(", ") || "-")]) +
        "</details>", escapeHtml(item.acceptance_criterion), escapeHtml(item.req_ids.join(", ")),
    ]))));
  }
  return loadCases("CAE load cases", dvp.cae_load_cases) + loadCases("Physical tests", dvp.physical_tests);
}

function renderM8(data) {
  const mesh = data.mesh;
  if (!mesh.element_type) return "";
  const decks = data.files.filter(f => f.startsWith("m8_cae/") && f.endsWith(".inp") && !/_mesh\.inp$|_sets\.inp$/.test(f));
  return card("Mesh quality · " + mesh.concept_id, badge(mesh.sop_compliant ? "Configured SOP checks passed" : "SOP deviations", mesh.sop_compliant ? "good" : "bad") +
    '<div class="metrics">' + [
      metric("Nodes", fmt(mesh.node_count)), metric(mesh.element_type + " elements", fmt(mesh.element_count)),
      metric("Minimum SICN", fmt(mesh.min_jacobian, 4)), metric("Maximum aspect proxy", fmt(mesh.max_aspect_ratio)),
    ].join("") + "</div>" + (mesh.sop_deviations.length ? list(mesh.sop_deviations) : "")) +
    card(decks.length + " CalculiX decks", '<p class="muted">Keep the mesh and node-set includes beside the deck you open.</p>' +
      '<div class="export-grid">' + decks.map(file => link(file, file.split("/").pop().replace(mesh.concept_id + "_", ""))).join("") + "</div>");
}

function renderAudit(data) {
  const audit = data.audit.length ? table(["Stage", "Operation", "Output"], data.audit.map(entry => row([
    escapeHtml(entry.module_id), escapeHtml(entry.step_name.replaceAll("_", " ")),
    escapeHtml(entry.output_path),
  ]))) : '<p class="muted">Stages appear here as they finish.</p>';
  const log = data.log ? card("Pipeline console", "<pre>" + escapeHtml(data.log) + "</pre>") : "";
  return card("Stage history", audit) + log + card("Run artifacts", fileLinks(() => true));
}

function reviewPanel(stage) {
  const history = state.data?.reviews[stage] || [];
  const atGate = state.data?.gate === stage;
  if (!stageAudit(stage) || (["running", "awaiting_review"].includes(state.data?.status) && !atGate)) return "";
  const historyHtml = history.length ? '<details><summary>Review history (' + history.length + ')</summary><ul>' +
    history.slice().reverse().map(review => "<li>" + escapeHtml(
      review.engineer + " · " + review.decision.replace("_", " ") + " · " + day(review.timestamp)
    ) + (review.notes ? "<br>" + escapeHtml(review.notes) : "") + "</li>").join("") + "</ul></details>" : "";
  const conceptSelect = atGate && stage === "M5" ? '<label>Concept for M6 and M8<select name="selected_concept">' +
    state.data.screening.scores.map(score => '<option value="' + escapeHtml(score.concept_id) + '">' +
      escapeHtml(score.concept_id) + '</option>').join("") + '</select></label>' : "";
  return section("Engineer review", historyHtml + '<form class="inspector-form" id="review-form">' +
    '<label>Engineer name<input required maxlength="100" name="engineer"></label>' +
    '<label>Decision<select name="decision"><option value="reviewed">' + (atGate ? "Proceed" : "Reviewed") +
    '</option><option value="needs_changes">Needs changes</option></select></label>' + conceptSelect +
    '<label>Notes<textarea name="notes" maxlength="1000"></textarea></label><button type="submit">' +
    (atGate ? "Submit gate decision" : "Record review") + '</button>' +
    (atGate ? '<button type="button" data-stop-run>End run at this gate</button>' : "") + '</form>');
}


function renderNav() {
  $("stage-nav").innerHTML = Object.entries(STAGES).slice(0,5).map(([id,[title]])=>{
    const review = lastReview(id), audit = stageAudit(id), gate = state.data?.gate===id;
    const flag = review?.decision==="needs_changes"||audit?.deterministic_checks_passed===false?"bad":gate?"warn":audit?"good":"";
    return '<button class="stage-link" data-stage="'+id+'" aria-current="'+(state.stage===id?"page":"false")+
      '"><span class="code">'+id+'</span><span>'+escapeHtml(title)+'</span><i class="dot '+flag+'"></i></button>';
  }).join("");
}
function renderDrawer() {
  const {stage,data} = state;
  $("design-pane").hidden = !state.drawer;
  $("design-toggle").setAttribute("aria-expanded", state.drawer&&stage!=="M8");
  $("physics-toggle").setAttribute("aria-expanded", state.drawer&&stage==="M8");
  if (!state.drawer) return;
  const [title,description] = STAGES[stage];
  $("stage-title").textContent = title;
  $("stage-description").textContent = description;
  $("breadcrumb").textContent = stage==="audit"?"Run artifacts":stage+" · Rear inboard foot";
  renderNav();
  const showStage = {M5:renderM5,M6:renderM6,M7:renderM7,M8:renderM8,audit:renderAudit}[stage];
  const content = $("stage-content");
  if (stage==="M4") {
    content.innerHTML = card("Concepts",data?.concepts.length?
      table(["Concept","Template","Mass (g)","DFM"],data.concepts.map(item=>row([
        '<button data-concept="'+escapeHtml(conceptId(item))+'">'+escapeHtml(conceptId(item))+"</button>",
        escapeHtml(conceptLabel(item)),fmt(item.artifact.mass_g),badge(item.dfm.passed?"Pass":"Flagged",item.dfm.passed?"good":"bad"),
      ]))):'<p class="muted">Solve to generate the concepts.</p>');
  } else {
    content.innerHTML = (data&&showStage(data)) ||
      card("Awaiting output",'<p class="muted">Complete this stage to inspect its output.</p>');
  }
  if (FLOW[stage]) content.insertAdjacentHTML("beforeend",card("Stage handoff",hudRow("Input",FLOW[stage][0])+hudRow("Output",FLOW[stage][1])));
  if (stage==="M8"&&data?.mesh?.element_type) {
    content.insertAdjacentHTML("beforeend",card("Mesh and node sets",fileLinks(file=>/(?:_mesh\.inp|_sets\.inp|mesh_report\.json)$/.test(file))));
  }
  $("stage-review").innerHTML = reviewPanel(stage);
}
function render() {
  controls();
  const status=state.data?.status||"ready", node=$("run-status");
  node.textContent = {complete:"Run complete",running:"Running",failed:"Run failed",interrupted:"Run interrupted",
    stopped:"Stopped",awaiting_review:"Awaiting review"}[status]||"Ready";
  node.className=status==="complete"?"good":["running","awaiting_review"].includes(status)?"warn":
    ["failed","interrupted"].includes(status)?"bad":"";
  renderCanvas();
  renderCore();
  renderMetrics();
  renderSolver();
  renderDrawer();
}
async function selectRun(id, explicit=true) {
  if (!id) { render(); return; }
  if (explicit) {
    clearDraft();
    state.run=id;
    state.data=null;
    state.concept="";
    message();
  }
  const data=await api("/api/runs/"+enc(id));
  if (state.run!==id||JSON.stringify(state.data)===JSON.stringify(data)) return;
  const previous=state.data;
  state.data=data;
  if (!currentConcept()) {
    state.concept=data.concept||data.screening.selected_concept_id||(data.concepts[0]&&conceptId(data.concepts[0]))||"";
  }
  if (data.gate&&data.gate!==previous?.gate) {
    state.stage=data.gate;
    state.drawer=true;
    setChat(false);
  }
  if (data.status==="failed"&&previous?.status!=="failed") message("Run failed. Open Design → Run log & exports for details.");
  render();
}
async function sync() {
  if (syncing||busy) return;
  syncing=true;
  try {
    state.runs=await api("/api/runs");
    const choice=state.runs.find(r=>["running","awaiting_review"].includes(r.status))||
      state.runs.find(r=>r.status==="complete")||state.runs[0];
    if (!state.run&&choice) await selectRun(choice.id);
    else if (state.run) await selectRun(state.run,false);
    else render();
    controls();
  } catch (error) { message(error.message); }
  finally { syncing=false; }
}
async function solve() {
  if (busy||pending||previewError||locked()) return;
  busy=true;
  controls();
  try {
    const body={gated:$("run-mode").value==="gated",model_source:$("model-source").value};
    if (hasDraft()) Object.assign(body,{parent:state.run,concept:state.concept,parameters:state.draft});
    const job=await api("/api/runs",body);
    state.runs.unshift(job);
    state.drawer=false;
    state.stage="M4";
    state.display="cad";
    await selectRun(job.id);
  } catch (error) { message(error.message); }
  finally { busy=false; controls(); }
}
function setChat(open) {
  $("chat").hidden=!open;
  $("chat-toggle").setAttribute("aria-expanded",open);
  if (open) $("chat-input").focus();
}
function setDrawer(stage) { state.stage=stage; state.drawer=true; renderDrawer(); }
function showFeature(tag, focus=false) {
  feature=tag;
  $("feature-caption").textContent=tag.replaceAll("_"," ");
  if (focus) viewer?.selectRegion(tag,true);
  pressed("feature",tag);
}
function addChat(role,content) {
  const line=document.createElement("div");
  line.className="wb-msg wb-msg-"+(role==="user"?"user":"bot");
  line.textContent=content;
  $("chat-log").append(line);
  $("chat-log").scrollTop=$("chat-log").scrollHeight;
  return line;
}
let chatting=false;
const history=[];
async function sendChat() {
  const input=$("chat-input"), prompt=input.value.trim();
  if (!prompt||chatting) return;
  chatting=true;
  const submit=$("chat-form").querySelector("button");
  submit.disabled=true;
  const source={run:state.run,concept:state.concept,parameters:{...state.draft}};
  const before=version;
  addChat("user",prompt);
  history.push({role:"user",content:prompt});
  input.value="";
  const line=addChat("assistant","Thinking…");
  $("chat-trace").textContent=source.concept?"Reading "+source.concept+" and run evidence":"Reading project requirements";
  try {
    const result=await api("/api/chat",{...source,messages:history.slice(-7)});
    line.textContent=result.reply;
    $("chat-provider").textContent=result.mode==="llm"?result.model:"Rules fallback";
    history.push({role:"assistant",content:result.reply.slice(0,2000)});
    let trace=result.mode==="llm"?"Model answered · "+result.provider:"Model unavailable · local rule response";
    const updates=Object.entries(result.updates);
    if (updates.length) {
      if (state.run===source.run&&state.concept===source.concept&&version===before) {
        setDraft(result.updates);
        trace="Draft · "+updates.map(([key,value])=>LABELS[key]+" "+value+" mm").join(" / ");
      } else {
        trace="Draft discarded · active run, concept, or dimensions changed";
      }
    }
    $("chat-trace").textContent=trace;
  } catch (error) { line.textContent=error.message; $("chat-trace").textContent="Chat request failed"; }
  finally { chatting=false; submit.disabled=false; $("chat-log").scrollTop=$("chat-log").scrollHeight; }
}
function chooseConcept(cid) {
  if (cid!==state.concept) { clearDraft(); state.concept=cid; }
  state.drawer=false;
  state.display="cad";
  render();
}
document.addEventListener("click",event=>{
  const button=event.target.closest("button");
  if (!button) return;
  const {stage,concept,display,view,run,feature:tag}=button.dataset;
  if (stage) setDrawer(stage);
  if (concept) chooseConcept(concept);
  if (display) { state.display=display; renderCanvas(); }
  if (view) {
    state.display="cad";
    state.camera=view;
    renderCanvas();
    viewer?.setView(view);
    pressed("view",view);
  }
  if (tag) showFeature(tag,true);
  if (run) selectRun(run).catch(error=>message(error.message));
  if (button.hasAttribute("data-stop-run")) {
    button.disabled=true;
    api(base()+"/stop",{}).then(()=>message("Stopping this run at the current review gate."))
      .catch(error=>{button.disabled=false;message(error.message);});
  }
});
$("core-panel").addEventListener("input",event=>{
  const key=event.target.dataset.dimension;
  if (key&&event.target.type==="range") setDraft({[key]:event.target.valueAsNumber});
});
$("core-panel").addEventListener("change",event=>{
  if (event.target.id==="concept-select") chooseConcept(event.target.value);
  const key=event.target.dataset.dimension;
  if (key&&event.target.type==="number") {
    if (Number.isFinite(event.target.valueAsNumber)) setDraft({[key]:event.target.valueAsNumber});
    else event.target.value=state.draft[key]??currentConcept()?.artifact.parameters[key];
  }
});
$("core-panel").addEventListener("click",event=>{
  if (event.target.id==="reset-draft"&&hasDraft()) {
    const saved=currentConcept()?.artifact.parameters;
    setDraft(Object.fromEntries(Object.keys(state.draft).map(key=>[key,saved[key]])));
  }
});
$("cad-canvas").addEventListener("orbit",()=>{state.camera="iso";pressed("view","");});
$("cad-canvas").addEventListener("interface",event=>showFeature(event.detail));
$("wireframe").addEventListener("click",event=>{
  const on=event.currentTarget.getAttribute("aria-pressed")!=="true";
  event.currentTarget.setAttribute("aria-pressed",on);
  viewer?.wireframe(on);
});
$("fit").addEventListener("click",()=>{viewer?.setView(state.camera);pressed("view",state.camera);});
$("register").addEventListener("click",()=>{
  if (viewer?.register()) { blueprint=String(Date.now());renderCore();message("Blueprint registered for this concept."); }
});
$("chat-toggle").addEventListener("click",()=>setChat($("chat").hidden));
$("chat-close").addEventListener("click",()=>setChat(false));
$("design-toggle").addEventListener("click",()=>{
  if (state.drawer&&state.stage!=="M8") {state.drawer=false;renderDrawer();}
  else setDrawer("M4");
});
$("physics-toggle").addEventListener("click",()=>setDrawer("M8"));
$("design-close").addEventListener("click",()=>{state.drawer=false;renderDrawer();});
$("run-select").addEventListener("change",event=>selectRun(event.currentTarget.value).catch(error=>message(error.message)));
$("run-new").addEventListener("click",solve);
$("chat-form").addEventListener("submit",event=>{event.preventDefault();sendChat();});
$("chat-input").addEventListener("keydown",event=>{
  if (event.key==="Enter"&&!event.shiftKey&&!event.isComposing) {event.preventDefault();sendChat();}
});
document.addEventListener("keydown",event=>{
  if (event.key==="Escape"&&!$("chat").hidden) setChat(false);
  else if (event.key==="Escape"&&state.drawer) {state.drawer=false;renderDrawer();}
});
document.addEventListener("submit",async event=>{
  if (event.target.id!=="review-form") return;
  event.preventDefault();
  const data=Object.fromEntries(new FormData(event.target));
  const url=base();
  try {
    const reviews=await api(url+"/review",{...data,stage:state.stage});
    if (url===base()) {state.data.reviews=reviews;renderDrawer();message("Engineer review recorded.");}
  } catch (error) {message(error.message);}
});
api("/api/project").then(({assistant,cadquery_ready})=>{
  $("chat-provider").textContent=assistant.model;
  const option=$("model-source").options[1];
  option.disabled=!cadquery_ready;
  option.textContent=cadquery_ready?"CadQuery rear bracket":"CadQuery setup pending";
}).catch(error=>message(error.message));
sync();
setInterval(sync,1800);
