"""Automated unit and integration checks for VAIPER M4-M8."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from modules.m4_concepts.nl_editor import apply_nl_parameter_edit
from modules.m4_concepts.templates import default_rear_inboard_concepts, generate_concept
from modules.m4_concepts.topo_opt import run_topology_load_path
from modules.m5_screening.screener import screen_concepts
from modules.m6_dfmea.dfmea_generator import calculate_action_priority, generate_dfmea
from modules.m7_dvp.dvp_generator import generate_dvp_from_spec
from modules.m8_cae_prep.deck_builder import build_calculix_deck
from schemas.pipeline import MeshQualityReport
from workbench.assistant import answer


class TestM4ToM8Pipeline(unittest.TestCase):
    def test_all_concepts_and_dfm_gate(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_dir = Path(tmp)
            results = [generate_concept(p, out_dir=tmp_dir) for p in default_rear_inboard_concepts()]
            by_id = {a.parameters.concept_id: (a, d) for a, d in results}

            self.assertTrue(by_id["C1_hat_rib_2p5"][1].passed)
            self.assertFalse(by_id["C2_hat_heavy_3p0"][1].passed)
            self.assertTrue(by_id["C3_flanged_L_2p5"][1].passed)
            self.assertTrue(by_id["C4_u_channel_2p5"][1].passed)
            self.assertTrue(by_id["C5_gusseted_L_2p5"][1].passed)

            # Verify M5 recommends a passing dual-web/gusseted concept over plain flanged_L
            scr = screen_concepts(results, out_dir=tmp_dir / "m5")
            self.assertIn(scr.recommended_concept_id, {"C1_hat_rib_2p5", "C4_u_channel_2p5", "C5_gusseted_L_2p5"})

    def test_nl_parameter_editor(self) -> None:
        base = default_rear_inboard_concepts()[0]
        updated, _, _ = apply_nl_parameter_edit(base, "raise height to 64 mm")
        self.assertEqual(updated.height_mm, 64.0)
        with self.assertRaises(Exception):
            apply_nl_parameter_edit(base, "raise height to 250 mm")  # exceeds 100 mm Pydantic bound

    def test_workbench_chat_applies_explicit_edits_and_keeps_questions_read_only(self) -> None:
        context = {"active_concept": {"draft_dimensions_mm": {"height_mm": 55.0, "thickness_mm": 2.5}}}
        # A model can emit a partial edit or propose an update while answering a question.
        with patch("workbench.assistant.call_model", return_value='{"reply":"Draft ready","updates":{"thickness_mm":2.7}}'):
            edit = answer([{"role": "user", "content": "Raise the riser height to 58 mm and the sheet thickness to 2.7 mm."}], context)
            question = answer([{"role": "user", "content": "What is the current sheet thickness?"}], context)
        self.assertEqual(edit["updates"], {"height_mm": 58.0, "thickness_mm": 2.7})
        self.assertEqual(question["updates"], {})

    def test_topology_opt_png(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            img = run_topology_load_path(Path(tmp) / "load_path.png", nelx=24, nely=14, n_iters=8)
            self.assertTrue(img.exists())
            self.assertGreater(img.stat().st_size, 1000)

    def test_dfmea_dvp_and_deck_builder(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_dir = Path(tmp)
            c1, _ = generate_concept(default_rear_inboard_concepts()[0], out_dir=tmp_dir)
            dfmea = generate_dfmea(c1, out_dir=tmp_dir / "m6")
            self.assertGreaterEqual(len(dfmea), 8)
            self.assertEqual(calculate_action_priority(10, 5, 5), "H")
            self.assertEqual(calculate_action_priority(3, 2, 2), "L")

            dvp = generate_dvp_from_spec(dfmea_rows=dfmea, out_dir=tmp_dir / "m7")
            self.assertTrue((tmp_dir / "m7" / "rtm_v1.sdoc").exists())
            self.assertGreaterEqual(len(dvp.cae_load_cases), 9)

            lc4 = next(c for c in dvp.cae_load_cases if c.load_case_id == "LC4")
            dummy_rep = MeshQualityReport(
                concept_id=c1.parameters.concept_id,
                mesh_file="mesh.inp",
                element_type="C3D10",
                node_count=100,
                element_count=50,
                min_jacobian=0.3,
                max_aspect_ratio=3.0,
                sop_compliant=True,
            )
            deck = build_calculix_deck(
                dvp_case=lc4,
                concept_id=c1.parameters.concept_id,
                mesh_inp_path=tmp_dir / "mesh.inp",
                sets_inp_path=tmp_dir / "sets.inp",
                tagged_regions=c1.tagged_regions,
                mesh_report=dummy_rep,
                out_inp_path=tmp_dir / "lc4.inp",
            )
            text = Path(deck.inp_path).read_text(encoding="utf-8")
            self.assertIn("ROT NODE=900003", text)
            self.assertIn("*PLASTIC", text)


if __name__ == "__main__":
    unittest.main()

