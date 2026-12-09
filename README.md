# VAIPER Project 1 · Seat riser bracket workbench

VAIPER takes the **rear-inboard driver-seat riser foot** in `SRB-REQ-001` Rev B from bracket requirements to a meshed CAE input package. The foot connects the seat track to the floor. In the demonstrator’s layout, the buckle is mounted on the inboard track, so the rear-inboard foot carries the governing belt-anchorage load. LC4 uses an estimated **13 kN** for initial sizing. Each concept is checked against the configured sheet-metal rules and the **300 g per foot** target. Screening uses the **₹50 per foot** cost target.

The companion documents are *VAIPER Project 1: AI-led Seat Bracket Demonstrator – Pipeline Modules* and *Driver Seat Riser Bracket – Requirements Specification*. The runnable requirements are in [`inputs/srb_req_001.json`](inputs/srb_req_001.json).

## Start locally

From the repository root, install the locked dependencies with [uv](https://docs.astral.sh/uv/) and Python 3.12 or later.

```powershell
uv sync --locked --extra cad --extra cae --extra ui
uv run --no-sync python -m workbench.server
```

Open [VAIPER Workbench](http://127.0.0.1:8876). Open **design** to choose **Demo run** or **Engineer gates**, then select **solve** on the toolbar. At M5, a gated run lets the engineer choose the concept that feeds M6 and M8. **Needs changes** records the feedback and holds the run. **End run at this gate** preserves the completed outputs and allows a new revision.

Choose a concept in the left panel. Orbit its STEP-derived geometry, inspect tagged interfaces and DFM findings, or switch to the load path. Move a slider or ask **chat** to `raise height to 62 mm`, inspect the draft, and select **solve**. The workbench reruns M4–M8 in a new folder linked to the source run. If M5 selects a different concept after re-screening, the risk and CAE outputs follow that selection.

The command-line demo and original Streamlit interface are also available.

```powershell
uv run --no-sync python orchestrator.py
uv run --no-sync streamlit run app.py
uv run --no-sync python -m unittest discover -s tests -v
```

### Assistant

The toolbar’s **chat** opens beside the findings rail over the CAD canvas. It reads the selected run’s parameters, M4 findings, M5 screening, DFMEA, test plan, and mesh report. Explicit dimension edits populate the sliders and trigger a local CAD preview. The **solve** button starts a new pipeline run using the draft.

On the configured Windows workstation, `./Start-VAIPER.ps1` brings up the workbench and the local Qwen2.5 model. The portable llama.cpp runtime and model weights are installed separately under `runs/local-llm/`. With another OpenAI-compatible local endpoint, point the workbench at that service.

```powershell
$env:VAIPER_LLM_PROVIDER = 'local'
$env:VAIPER_LLM_BASE_URL = 'http://127.0.0.1:8899/v1'
$env:VAIPER_LLM_MODEL = 'vaiper-local'
uv run --no-sync python -m workbench.server
```

Set `VAIPER_LLM_API_KEY` if the local endpoint requires a bearer token.

Alternatively use the default local Ollama connection and set `VAIPER_LLM_MODEL` to an installed model. To use OpenRouter as in the TE workbench, set `VAIPER_LLM_PROVIDER=openrouter`, `VAIPER_LLM_MODEL` to the desired model ID and `OPENROUTER_API_KEY` in the server environment. OpenRouter receives the current chat and the relevant run context. The chat labels its rules fallback when the model cannot respond.

The left panel controls bracket dimensions, the right panel shows CAD evidence, and the toolbar opens design, physics, and assistant overlays. **Register** saves a comparison outline on the canvas for the current concept.

#### Where the LLM is used

The Windows demo launcher serves **Qwen2.5-3B-Instruct Q4_K_M** via llama.cpp as **vaiper-local**. The chat sends the relevant run evidence and recent messages to that model. It expects a JSON reply with text and optional dimension updates. Python validates those updates, regenerates the preview, and starts M4–M8 when you select **solve**.

| Stage | What executes | LLM involvement |
| --- | --- | --- |
| M4 | Numerical topology study, parametric CAD kernel, and DFM rules | Workbench chat can propose dimensions. M4 builds and checks the geometry in Python. |
| M5 | Cost and structural estimates, penalties, and weighted ranking | Optional Ollama summary of the completed ranking. |
| M6 | Python DFMEA recipes | None. |
| M7 | Python load-case, physical-test, and traceability recipes | None. |
| M8 | Gmsh meshing, SOP checks, and Python CalculiX deck generation | Optional Ollama explanation if mesh checks flag deviations. |

The two optional stage explanations use the [separate Ollama client](modules/llm_client.py), which defaults to `llama3.1:8b` via `OLLAMA_MODEL`. If it is unavailable, the pipeline uses rule-based text. The [workbench chat contract](workbench/assistant.py) uses the provider configured by `VAIPER_LLM_PROVIDER` and follows its own fallback path.

### Use a CadQuery rear bracket

Install CadQuery in its own Python environment from the repository root. VAIPER exchanges STEP and JSON with that environment so its existing CAD viewer can keep its own OpenCascade version.

```powershell
uv venv --python 3.12 .venv-cadquery
uv pip install --python .venv-cadquery/Scripts/python.exe "cadquery==2.8.0"
```

Save your CadQuery code as `inputs/cadquery_bracket.py`. Keep the adapter and builder in that file so each run can preserve the source it used. Reload the workbench, open **design**, select **CadQuery rear bracket**, and click **solve**. This runs the reference as one candidate through M4–M8. Change a dimension to preview the regenerated shape. Clicking **solve** with a draft builds a linked revision from the source saved in that run.

The script exposes three names.

| Name | Contract |
| --- | --- |
| `DEFAULT_PARAMETERS` | A dict with `thickness_mm`, `height_mm`, `base_length_mm`, `base_width_mm`, `top_flange_length_mm`, `side_flange_height_mm`, and `inside_bend_radius_mm`. Set an unused side flange height to zero. Optional hole diameters and foot position follow [ConceptParameters](schemas/pipeline.py). |
| `SCREENING_FAMILY` | Select `flanged_L`, `u_channel`, `hat_with_rib`, or `gusseted_L` for the closest existing M5 cost and structural proxy. The workbench displays the proxy used. |
| `build_bracket(params)` | Build with the incoming dimensions in millimetres. Return `(shape, tagged_regions, dfm_metrics)`, where `shape` is a CadQuery Workplane or Shape containing one valid solid. |

Orient the part in the vehicle coordinate system with the floor in XY, vertical along +Z, and the floor seating surface at Z=0. Select the actual floor support, floor bolt wall, upper track datum, and track bolt wall from the rebuilt CAD. Each must have a face tag so Gmsh can map it onto the corresponding node set. This shows how to wrap your own builder and face selections.

```python
from scripts.export_cadquery_bracket import face_region


def build_bracket(params):
    shape = make_part(params)  # Your parametric CadQuery builder
    # Resolve these from the rebuilt shape. Set any bolt centre from its axis.
    floor_pad, floor_wall, track_datum, track_wall = select_interfaces(shape, params)
    regions = [
        face_region("floor_pad_bottom", floor_pad),
        face_region("floor_mount_hole", floor_wall, centroid_mm=floor_bolt_center(params)),
        face_region("track_face_datum_A", track_datum),
        face_region("track_mount_hole", track_wall, centroid_mm=track_bolt_center(params)),
    ]
    return shape, regions, measure_dfm(shape, params)
```

Pass lists of CadQuery faces to `face_region`. `measure_dfm` returns the measured `hole_to_edge_mm`, `hole_to_bend_mm`, `min_flange_flat_mm`, and `tool_clearance_radial_mm`. M4 computes mass and envelope from the exported solid. Check the highlighted fixtures at M4. M8 stops if any required faces map to empty node sets or the two bolt sets overlap.

## How the stages fit together

```mermaid
flowchart TD
    SPEC["SRB-REQ-001 Rev B"] --> M4["M4 · Generate bracket concepts"]
    M4 -->|"STEP models and DFM findings"| M5["M5 · Screen and select"]
    M5 -->|"Selected concept"| M6["M6 · Draft the DFMEA"]
    M6 -->|"Risk controls and detection tests"| M7["M7 · Build the verification plan"]
    M7 -->|"CAE load cases"| M8["M8 · Prepare solver inputs"]
    M5 -->|"Selected CAD and interface tags"| M8
    M8 -->|"Mesh, node sets and decks"| M9["M9 · Solve and assess"]
```

| Stage | What it takes in | What it does | What to inspect before proceeding |
| --- | --- | --- | --- |
| **M4 · Requirements to CAD** | [Bracket specification](inputs/srb_req_001.json), including LC4, envelope and DFM rules | Runs a 2D SIMP load-path study and builds five parametric STEP candidates across four templates. Checks geometry against configured DFM rules and attaches interface selectors. | Check the model, dimensions, mass, tool access and flagged DFM rules. STEP and selector metadata live in `m4_concepts/`. |
| **M5 · Screen and select** | M4 candidates and DFM findings, with the baseline cost model and structural proxy | Ranks the concepts using mass, estimated cost, DFM, stress, stiffness and first-mode estimates. The gated run carries the engineer’s selection forward. | Review the trade-offs and record the reason for any override. See `m5_screening/screening_result.json`. |
| **M6 · Draft the DFMEA** | Selected concept and bracket requirements | Drafts failure modes, effects, causes, prevention and detection controls. Flags proposed special characteristics and links risks to verification cases. | Review the draft with the cross-functional team. Pending severity, occurrence and detection ratings can be edited in the original Streamlit app for the CLI demo run. See `m6_dfmea/`. |
| **M7 · Plan verification** | Requirements, configured load cases and DFMEA detection links | Produces nine CAE cases, six physical test definitions and a requirements traceability matrix (RTM). Each case carries acceptance criteria and requirement IDs. | Check fixtures, load application, acceptance criteria and requirement coverage. See `m7_dvp/dvp_package.json` and `rtm_v1.sdoc`. |
| **M8 · Prepare the CAE model** | Selected STEP and interface tags, M7 CAE cases and the [CAE SOP](inputs/cae_sop.yaml) | Uses Gmsh to produce a C3D10 mesh and node sets, checks configured mesh limits, and writes one CalculiX deck per CAE case. | Review mesh metrics, interface sets and any SOP deviations. Keep the `_mesh.inp` and `_sets.inp` includes beside each exported deck. See `m8_cae/`. |

## Stage internals

### M4 · Generate and check bracket concepts

```mermaid
flowchart TD
    S["Rear-inboard dimensions and LC4 sizing load"] --> G["Discretize the X–Z design area"]
    S --> B{"Model source"}
    B -->|"Built-in"| T["Instantiate five parameter sets across four templates"]
    G --> E["Solve plane-stress displacements"]
    E --> D["Filter sensitivities and update material densities"]
    D --> Q{"SIMP iteration budget reached?"}
    Q -->|"No"| E
    Q -->|"Yes"| P["Write the load-path PNG"]
    T --> C["Build and fillet sheet-metal sections with holes and slots"]
    B -->|"CadQuery"| CQ["Run the reference builder"]
    CQ --> M
    C --> M["Measure mass and envelope and attach interface tags"]
    M --> F{"Configured DFM checks pass?"}
    F -->|"Yes"| O["Export STEP and add the DFM result to the M5 input"]
    F -->|"No"| W["Export with violations for M5 screening"]
    P --> O
```

Changing a slider or asking the assistant for an explicit dimension change regenerates the active concept and its DFM report as a draft. **Solve** creates a linked run with that draft among the candidates. The 2D topology result is a reference image. The CAD geometry comes from the parametric templates.

### M5 · Estimate, rank, and select

```mermaid
flowchart TD
    A["Read M4 artifacts and DFM results"] --> B["Estimate piece cost from mass, process, and tooling"]
    A --> C["Estimate LC4 stress, stiffness, and first mode"]
    B --> D["Score DFM, mass, cost, and structure"]
    C --> D
    D --> E{"DFM and structural criteria clear?"}
    E -->|"Yes"| F["Keep weighted score"]
    E -->|"No"| H["Apply the scoring penalty"]
    F --> R["Rank by score and recommend the top candidate"]
    H --> R
    R --> J{"Run mode"}
    J -->|"Demo"| K["Carry forward the recommendation"]
    J -->|"Engineer gates"| L["Record selected concept and override rationale"]
    K --> M["Send selected concept to M6 and its STEP and tags to M8"]
    L --> M
```

Structural values in the ranking are analytical estimates. The weighting in the current implementation is 20% DFM, 25% mass, 20% cost, and 35% structure. A DFM or structural flag multiplies the score by 0.4.

### M6 · Turn design risks into verification hooks

```mermaid
flowchart TD
    C["Read selected concept ID and sheet thickness"] --> T["Instantiate the seat-bracket DFMEA rows"]
    T --> X["Bind functions to requirement IDs"]
    X --> F["Describe failure mode, effect, and cause"]
    F --> P["Attach prevention and detection controls"]
    P --> S["Mark safety or fit/function characteristics"]
    S --> R{"All three S/O/D ratings supplied?"}
    R -->|"No"| W["Mark Action Priority pending review"]
    R -->|"Yes"| H["Assign Action Priority using the repository helper"]
    W --> E["Export DFMEA JSON and CSV"]
    H --> E
    E --> V["Hand linked DVP IDs and requirement IDs to M7"]
```

The default generator leaves occurrence and detection pending. The workbench exposes draft rows, their evidence links, and the gate decision. The original Streamlit interface provides the rating editor for the CLI demo run.

### M7 · Assemble verification cases and their traceability

```mermaid
flowchart TD
    R["Load the requirement document ID"] --> C["Instantiate nine explicit CAE case definitions"]
    R --> P["Instantiate six physical test definitions"]
    C --> D["Attach fixture tags, load vectors, and acceptance criteria"]
    P --> I["Attach sample counts, instrumentation, and acceptance criteria"]
    D --> L["Index requirements by linked DVP ID"]
    I --> L
    F["Read linked DVP and requirement IDs from M6"] --> L
    L --> E["Write DVP JSON and StrictDoc RTM"]
    E --> N["Hand CAE cases to M8"]
```

The current generator uses the repository’s explicit case recipes. The workbench exposes the setup and requirement IDs for each case.

### M8 · Mesh, check, and write per-case inputs

```mermaid
flowchart TD
    A["Load selected STEP, interface tags, and CAE SOP"] --> B["Import the solid into Gmsh"]
    B --> C["Refine near tagged holes and slots and generate C3D10 tets"]
    C --> D["Map tagged surface nodes into CalculiX sets"]
    D --> E{"Mesh metrics and required connection sets clear?"}
    E -->|"Yes"| F["Record configured SOP pass"]
    E -->|"No"| H["Record and explain mesh or set deviations"]
    F --> J["Write common mesh and node-set includes"]
    H --> J
    J --> K["Add material, bolt couplings, and constraints"]
    L["Read M7 CAE analysis types and force vectors"] --> M["Write a static, nonlinear, or modal deck per case"]
    K --> M
    M --> N["Export decks and mesh report for M9"]
```

Minimum SICN and inverse gamma are the mesh quality measures used here. The report records the configured checks, including the required connection sets. A failed mesh check stays visible in the gate summary. All deck exports share the same mesh and node-set include files.

## Read a baseline run

1. **M4** generates five concepts for the same rear-inboard foot. The heavy hat variant flags a hole-to-bend violation.
2. **M5** recommends the 2.5 mm gusseted L in the default demo. Its mass is about 233 g and its estimated cost is ₹44.59.
3. **M6 → M7** produces the selected bracket’s risk draft and traces the verification plan back to requirements such as `SRB-SAF-003`.
4. **M8** produces nine solver decks. The workbench displays the mesh report and provides the two include files used by the decks.

Workbench runs are stored in `runs/run-*/`. The CLI demo writes to `runs/full_m4_m8_demo/`. Audit entries are in `ai_log.jsonl`, named workbench decisions are in `engineer_reviews.json`, and the orchestrator’s gate summary is in `gate_approvals.json` after a full run. The command-line demo records automatic demo gates.

## Analysis boundary

M5 reports analytical screening estimates. M8 checks the configured mesh and connection-set criteria and prepares solver inputs. **M9 owns solver execution, result interpretation and pass/fail against the verification criteria.** Vehicle approval, physical validation and production release are outside this implementation. The demo uses the specification’s sizing assumptions and a placeholder plasticity curve.

CalculiX is optional for deck generation. With a local `ccx` on `PATH` or `CCX_BIN` set, the original Streamlit interface can attempt a deck solve. Ollama is optional. Without it, supported dimension instructions and screening explanations use deterministic fallbacks.

## Where to make changes

| What to change | Where |
| --- | --- |
| Requirements, cost and material targets, or CAE SOP | `inputs/` |
| Parametric templates and checks | `modules/m4_concepts/` |
| Screening, risk draft, test plan and solver decks | `modules/m5_screening/` through `modules/m8_cae_prep/` |
| Shared data contracts | `schemas/pipeline.py` |
| Stage ordering and workbench | `orchestrator.py` and `workbench/` |

