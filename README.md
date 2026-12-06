# VAIPER Project 1 — Modules M4 to M8 (`SRB-REQ-001`)

Open-source engineering pipeline taking the **Driver Seat Riser Bracket** specification (`SRB-REQ-001` Rev B) from parametric sheet-metal concepts (**M4**) through concept screening (**M5**), AIAG-VDA DFMEA (**M6**), DVP & RTM v1 (**M7**), to SOP-checked `Gmsh` + `CalculiX` solver decks (**M8**).

## Pipeline Overview

| Module | Purpose | Key Files |
| :--- | :--- | :--- |
| **M4** | 2D SIMP topology optimization (`load_path.png`), parametric `build123d` templates (`hat_with_rib`, `flanged_L`, `u_channel`, `gusseted_L`), NL parameter editor, `.step` + `TaggedRegion` export, deterministic DFM & `KOZ-07` checks | `modules/m4_concepts/templates.py`, `modules/m4_concepts/topo_opt.py`, `modules/m4_concepts/nl_editor.py`, `modules/m4_concepts/dfm_check.py` |
| **M5** | Concept screening: should-cost (`<= INR 50/foot`), structural proxy (or live `ccx`), DFM/structural gates, weighted decision matrix + Ollama rationale | `modules/m5_screening/screener.py` |
| **M6** | AIAG-VDA 7-step DFMEA draft linked to preventions/detections & `SRB-QUA-003` Special Characteristics (JSON + CSV) + Action Priority calculator | `modules/m6_dfmea/dfmea_generator.py` |
| **M7** | Design Verification Plan (9 CAE load cases + 6 physical/DFMEA tests) & StrictDoc RTM v1 (`rtm_v1.sdoc`) | `modules/m7_dvp/dvp_generator.py` |
| **M8** | Automated `Gmsh` `C3D10` meshing from `TaggedRegion` bounding boxes + `CalculiX` `.inp` solver decks (`ROT NODE` couplings) + `ccx` runner + `cae_sop.yaml` checks | `modules/m8_cae_prep/mesher.py`, `modules/m8_cae_prep/deck_builder.py`, `modules/m8_cae_prep/ccx_runner.py` |

## Quickstart

Requires [uv](https://docs.astral.sh/uv/) (Python `>= 3.12`).

```bash
# 1. Install reproducible dependencies (CAD, CAE, and Streamlit UI)
uv sync --extra cad --extra cae --extra ui

# 2. Run the full M4 -> M8 pipeline on SRB-REQ-001 (rear inboard foot)
uv run --no-sync python orchestrator.py

# 3. Launch the interactive Engineer Gate Workbench
uv run --no-sync streamlit run app.py

# 4. Run automated unit/integration tests
uv run --no-sync python -m unittest discover -s tests -v
```

Outputs are written under `runs/full_m4_m8_demo/`:
- `m4_concepts/` — `.step` CAD models and `*_metadata.json` (`TaggedRegion` selectors)
- `m5_screening/screening_result.json` — ranked concept scores & trade-off summary
- `m6_dfmea/` — `*_dfmea.csv` and `*_dfmea.json`
- `m7_dvp/dvp_package.json` — CAE load cases, physical test procedures, and RTM links
- `m8_cae/` — `C3D10` mesh (`_mesh.inp`, `_sets.inp`) and 9 `CalculiX` `.inp` solver decks
- `ai_log.jsonl` & `gate_approvals.json` — traceability and Engineer Gate records

## Repository Layout

```text
├── inputs/
│   ├── srb_req_001.json     # Structured SRB-REQ-001 Rev B spec (A1-A24, LC1-LC7, KOZ-01-KOZ-10, DFM)
│   └── cae_sop.yaml         # M8 meshing & solver SOP rules
├── schemas/
│   └── pipeline.py          # Shared Pydantic v2 contracts across M4-M8
├── modules/
│   ├── m4_concepts/
│   ├── m5_screening/
│   ├── m6_dfmea/
│   ├── m7_dvp/
│   └── m8_cae_prep/
├── scripts/
│   └── run_thin_slice.py    # Minimal M4 -> M8 smoke script
├── orchestrator.py          # End-to-end M4 -> M8 runner
├── pyproject.toml
└── uv.lock
```

## Notes & Next Extensions
- **CalculiX (`ccx`)**: M8 generates complete `.inp` decks, and M5 checks for `ccx` on `PATH` (or `CCX_BIN`); when `ccx` is absent, M5 uses a transparent analytical structural proxy (`analytical_proxy_no_ccx`).
- **Planned**: Live `ccx` solve & `.frd`/`.dat` parser, `beso` topology optimization in M4, local `Ollama` NL parameter editing & rationale generation, and a `Streamlit` Engineer Gate UI (`uv sync --extra ui`).

