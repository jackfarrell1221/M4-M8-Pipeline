"""Natural-language parameter editor for M4 concepts (Ollama + deterministic regex fallback)."""

from __future__ import annotations

import json
import re

from modules.llm_client import query_ollama
from schemas.pipeline import ConceptParameters


_PARAM_ALIASES: dict[str, tuple[str, ...]] = {
    "top_flange_length_mm": ("top flange", "track flange", "top pad"),
    "side_flange_height_mm": ("side flange", "flange height", "flange"),
    "inside_bend_radius_mm": ("bend radius", "inside radius", "radius"),
    "base_length_mm": ("base length", "footprint length", "length"),
    "base_width_mm": ("base width", "width"),
    "rib_depth_mm": ("rib depth", "gusset depth", "rib"),
    "rib_width_mm": ("rib width", "gusset width"),
    "thickness_mm": ("sheet thickness", "thickness", "gauge"),
    "height_mm": ("riser height", "bracket height", "height"),
}


def apply_nl_parameter_edit(
    params: ConceptParameters,
    instruction: str,
) -> tuple[ConceptParameters, str, bool]:
    """Apply an engineer's text prompt (e.g. 'raise height to 62 mm') to ConceptParameters."""
    prompt = (
        "You are an engineering CAD parameter assistant. Update only the numeric fields requested.\n"
        f"Current parameters JSON: {params.model_dump_json()}\n"
        f"Engineer instruction: {instruction}\n"
        "Return ONLY valid JSON for the updated parameters."
    )
    llm_resp, used_llm = query_ollama(prompt, timeout_s=5.0)
    if used_llm and llm_resp:
        match = re.search(r"\{.*\}", llm_resp, re.DOTALL)
        if match:
            try:
                updated = ConceptParameters.model_validate_json(match.group(0))
                return updated, f"Updated via Ollama LLM for '{instruction}'", True
            except Exception:
                pass

    # Deterministic fallback parser ("set/raise/change/increase/decrease <field> to/by <num> mm")
    text = instruction.lower()
    updates: dict[str, float] = {}

    num_match = re.search(r"(-?\d+(?:\.\d+)?)\s*(?:mm)?", text)
    if not num_match:
        raise ValueError(f"Could not find a numeric dimension in instruction: '{instruction}'")
    val = float(num_match.group(1))

    matched_field: str | None = None
    for field_name, aliases in _PARAM_ALIASES.items():
        if any(re.search(rf"\b{re.escape(alias)}\b", text) for alias in aliases):
            matched_field = field_name
            break

    if matched_field is None:
        raise ValueError(f"Could not map instruction '{instruction}' to a known parameter field")

    is_delta = any(kw in text for kw in ("by ", "increase by", "decrease by", "reduce by", "add "))
    current_val = float(getattr(params, matched_field))
    if "decrease" in text or "reduce" in text or "lower" in text:
        new_val = current_val - abs(val) if is_delta else val
    else:
        new_val = current_val + val if is_delta else val

    updates[matched_field] = round(new_val, 3)
    updated = params.model_copy(update=updates)
    # Re-validate bounds via Pydantic
    validated = ConceptParameters.model_validate(updated.model_dump())
    return validated, f"Rule-parsed '{matched_field}' = {validated.model_dump()[matched_field]} mm", False

