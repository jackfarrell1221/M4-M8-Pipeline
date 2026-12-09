"""Grounded chat and editable bracket dimensions for the CAD workbench."""

from __future__ import annotations

import json
import math
import os
import re

import requests

from modules.m4_concepts.nl_editor import explicit_parameter_changes
from schemas.pipeline import ConceptParameters


COMMON_DIMENSIONS = {
    "thickness_mm", "height_mm", "base_length_mm", "base_width_mm",
    "top_flange_length_mm", "inside_bend_radius_mm",
}
TEMPLATE_DIMENSIONS = {
    "hat_with_rib": {"rib_depth_mm", "rib_width_mm"},
    "gusseted_L": {"side_flange_height_mm"},
}

SYSTEM = """You are the VAIPER seat-riser bracket workbench assistant. Use the provided run evidence. Give exact values and units. Distinguish measured CAD, analytical M5 screening, M8 mesh checks and M9 solver results. Never infer test results. Return one JSON object with a short string reply and updates as a key-to-number object. For a question or comparison return updates {}. For an explicit edit, use exact keys from draft_dimensions_mm and return every requested change, e.g. {"reply":"I can preview both changes.","updates":{"height_mm":58,"thickness_mm":2.7}}. The user starts a pipeline with Solve. Drafts are geometry previews and leave the saved run unchanged."""

REPLY_SCHEMA = {
    "type": "object",
    "properties": {
        "reply": {"type": "string"},
        "updates": {"type": "object", "additionalProperties": {"type": "number"}},
    },
    "required": ["reply", "updates"],
    "additionalProperties": False,
}

EDIT_REQUEST = re.compile(
    r"^(?:(?:please|can you|could you|would you)\s+)*(?:set|raise|lower|increase|decrease|reduce|adjust|change|make)\b",
    re.IGNORECASE,
)


def dimensions_for(template: str) -> set[str]:
    return COMMON_DIMENSIONS | TEMPLATE_DIMENSIONS.get(template, set())


def proposed_dimensions(current: dict, changes: dict) -> tuple[ConceptParameters, dict]:
    fields = dimensions_for(current["template_name"])
    if not isinstance(changes, dict) or changes.keys() - fields:
        raise ValueError("Choose dimensions supported by this bracket template.")
    if any(isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v)
           for v in changes.values()):
        raise ValueError("Dimensions must be finite numeric values in millimeters.")
    params = ConceptParameters.model_validate({**current, **changes})
    return params, {key: getattr(params, key) for key in changes if getattr(params, key) != current[key]}


def provider_info() -> dict:
    provider = os.getenv("VAIPER_LLM_PROVIDER", "ollama").lower()
    if provider == "openrouter":
        return {
            "provider": "OpenRouter",
            "model": os.getenv("VAIPER_LLM_MODEL", "openrouter/auto"),
            "configured": bool(os.getenv("OPENROUTER_API_KEY")),
        }
    if provider == "local":
        return {
            "provider": "Local llama.cpp",
            "model": os.getenv("VAIPER_LLM_MODEL", "vaiper-local"),
            "configured": bool(os.getenv("VAIPER_LLM_BASE_URL")),
        }
    return {
        "provider": "Ollama",
        "model": os.getenv("VAIPER_LLM_MODEL", os.getenv("OLLAMA_MODEL", "llama3.1:8b")),
        "configured": True,
    }


def call_model(messages: list[dict]) -> str:
    info = provider_info()
    model = info["model"]
    payload = {"model": model, "messages": messages, "stream": False}
    headers = {}
    if info["provider"] == "OpenRouter":
        if not info["configured"]:
            raise RuntimeError("OpenRouter credentials are missing.")
        url = "https://openrouter.ai/api/v1/chat/completions"
        headers["Authorization"] = "Bearer " + os.environ["OPENROUTER_API_KEY"]
        payload.update(temperature=0, max_tokens=350)
    elif info["provider"] == "Local llama.cpp":
        if not info["configured"]:
            raise RuntimeError("Configure a local model endpoint.")
        url = os.environ["VAIPER_LLM_BASE_URL"].rstrip("/") + "/chat/completions"
        if key := os.getenv("VAIPER_LLM_API_KEY"):
            headers["Authorization"] = "Bearer " + key
        payload.update(temperature=0, max_tokens=350, response_format={
            "type": "json_schema",
            "json_schema": {"name": "workbench_reply", "schema": REPLY_SCHEMA},
        })
    else:
        url = os.getenv("VAIPER_OLLAMA_CHAT_URL", "http://127.0.0.1:11434/api/chat")
        payload.update(format="json", options={"temperature": 0, "num_predict": 350})
    response = requests.post(url, json=payload, headers=headers, timeout=(3, 80))
    response.raise_for_status()
    data = response.json()
    if info["provider"] == "Ollama":
        return data["message"]["content"]
    return data["choices"][0]["message"]["content"]


def bracket_context(run: dict, concept: dict | None, draft: dict, spec: dict) -> dict:
    screen = run.get("screening", {})
    mesh = run.get("mesh") or {}
    dvp = run.get("dvp") or {}
    cid = concept["artifact"]["parameters"]["concept_id"] if concept else None
    score_keys = (
        "concept_id", "mass_g", "weighted_score", "dfm_pass", "estimated_cost_inr",
        "coarse_max_von_mises_MPa", "coarse_first_mode_Hz", "coarse_vertical_stiffness_kN_mm",
    )
    context = {
        "requirement_document": spec["document_id"] + " Rev " + spec["revision"],
        "assumptions": {key: spec["assumptions"][key] for key in ("A4", "A17", "A19", "A23", "A24")},
        "run": run.get("id"),
        "run_status": run.get("status"),
        "awaiting_gate": run.get("gate"),
        "completed_stages": [e["module_id"] for e in run.get("audit", [])],
        "screening_method": "analytical proxy",
        "recommended_concept": screen.get("recommended_concept_id"),
        "downstream_concept": screen.get("selected_concept_id"),
        "screening": [{k: row[k] for k in score_keys} for row in screen.get("scores", [])],
        "DFMEA_items": [{"id": r["item_id"], "mode": r["failure_mode"], "priority": r["action_priority"]}
                        for r in run.get("dfmea", [])],
        "CAE_cases": [{k: c[k] for k in ("load_case_id", "name", "req_ids", "force_vector_N")}
                      for c in dvp.get("cae_load_cases", [])],
        "physical_test_count": len(dvp.get("physical_tests", [])),
        "calculix_deck_count": sum(
            name.startswith("m8_cae/") and name.endswith(".inp") and not name.endswith(("_mesh.inp", "_sets.inp"))
            for name in run.get("files", [])
        ),
        "mesh": {k: mesh[k] for k in (
            "concept_id", "element_type", "node_count", "element_count", "sop_compliant", "sop_deviations"
        )} if mesh else None,
        "solver_results": "No M9 results in this workbench.",
    }
    if concept:
        artifact = concept["artifact"]
        params = artifact["parameters"]
        context["active_concept"] = {
            "id": cid, "template": params["template_name"],
            "screening_family": artifact.get("screening_family"),
            "saved_dimensions_mm": {k: params[k] for k in sorted(dimensions_for(params["template_name"]))},
            "draft_dimensions_mm": draft,
            "saved_mass_g": artifact["mass_g"], "saved_envelope_mm": artifact["bbox_mm"],
            "saved_DFM": concept["dfm"],
        }
    return context


def offline_answer(message: str, context: dict) -> tuple[str, dict]:
    from modules.m4_concepts.nl_editor import parse_parameter_instruction

    concept = context.get("active_concept")
    if re.match(r"^(?:please\s+)?(?:set|raise|change|increase|decrease|reduce|lower|make)\b",
                message.strip(), re.I) and not message.rstrip().endswith("?") and concept:
        try:
            edit, _ = parse_parameter_instruction(
                ConceptParameters.model_validate({**concept["draft_dimensions_mm"], "concept_id": concept["id"],
                                                  "template_name": concept["template"]}), message)
            changes = {k: getattr(edit, k) for k, v in concept["draft_dimensions_mm"].items()
                       if getattr(edit, k) != v}
            return "I staged the requested dimension for a CAD preview.", changes
        except ValueError as exc:
            return str(exc), {}
    if "mesh" in message.lower() or "solver" in message.lower():
        mesh = context["mesh"]
        if mesh:
            flags = "passed" if mesh["sop_compliant"] else "flagged deviations"
            return (f"M8 produced {mesh['element_count']:,} {mesh['element_type']} elements and "
                    f"{mesh['node_count']:,} nodes for {mesh['concept_id']}. The configured checks {flags}. "
                    "The workbench has no M9 solver result."), {}
    if concept:
        dfm = concept["saved_DFM"]
        summary = " / ".join(dfm["violations"]) if dfm["violations"] else "The saved concept passed the configured DFM checks."
        return f"{concept['id']} weighs {concept['saved_mass_g']:.2f} g in the saved run. {summary}", {}
    return "Run M4 to generate and inspect seat bracket concepts.", {}


def answer(messages: list[dict], context: dict) -> dict:
    prompt = messages[-1]["content"]
    dimensions = context.get("active_concept", {}).get("draft_dimensions_mm", {})
    explicit = explicit_parameter_changes(dimensions, prompt) if dimensions else None
    allow_updates = bool(dimensions and EDIT_REQUEST.match(prompt.strip()))
    request = [
        {"role": "system", "content": SYSTEM + "\nEvidence:\n" + json.dumps(context, ensure_ascii=False, separators=(",", ":"))},
        *messages,
    ]
    info = provider_info()
    try:
        content = call_model(request)
        match = re.search(r"\{.*\}", content, re.S)
        parsed = json.loads(match.group()) if match else None
        if not isinstance(parsed, dict) or not isinstance(parsed.get("reply"), str) or not parsed["reply"].strip():
            raise ValueError("Model response did not contain a reply.")
        updates = parsed.get("updates")
        if not isinstance(updates, dict):
            raise ValueError("Model response did not contain an updates object.")
        reply = parsed["reply"].strip()
        if explicit:
            updates = explicit
            details = ", ".join(f"{key.removesuffix('_mm').replace('_', ' ')} {value:g} mm" for key, value in updates.items())
            reply = f"I’ll preview {details}. Use Solve when you’re ready to run M4–M8."
        return {"reply": reply, "updates": updates if allow_updates else {}, "model": info["model"],
                "provider": info["provider"], "mode": "llm"}
    except (requests.RequestException, ValueError, RuntimeError, KeyError, IndexError, TypeError):
        reply, updates = offline_answer(messages[-1]["content"], context)
        if explicit:
            reply, updates = "I staged the requested dimensions for a CAD preview.", explicit
        return {"reply": reply, "updates": updates, "model": info["model"],
                "provider": info["provider"], "mode": "fallback"}
