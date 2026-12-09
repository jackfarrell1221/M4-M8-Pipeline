from __future__ import annotations

import argparse
import json
import mimetypes
import os
import re
import shutil
import subprocess
import sys
import time
import uuid
from datetime import datetime, timezone
from functools import lru_cache
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Lock
from urllib.parse import unquote, urlsplit

from modules.m4_concepts.cadquery_reference import REFERENCE_FILE, REFERENCE_SOURCE, cadquery_python
from workbench.assistant import answer, bracket_context, dimensions_for, proposed_dimensions, provider_info

ROOT = Path(__file__).resolve().parents[1]
STATIC = Path(__file__).with_name("static")
RUNS = ROOT / "runs"
STAGES = ("M4", "M5", "M6", "M7", "M8")
STAGE_DIRS = ("m4_concepts", "m5_screening", "m6_dfmea", "m7_dvp", "m8_cae")
SAFE_NAME = re.compile(r"[A-Za-z0-9_.-]+")
EDITABLE = {
    "thickness_mm", "height_mm", "base_length_mm", "base_width_mm",
    "top_flange_length_mm", "side_flange_height_mm", "inside_bend_radius_mm",
    "rib_depth_mm", "rib_width_mm",
}


def read_json(path: Path, fallback=None):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (FileNotFoundError, json.JSONDecodeError):
        return fallback


def write_json(path: Path, value) -> None:
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(value, indent=2, allow_nan=False), encoding="utf-8")
    tmp.replace(path)


def now() -> str:
    return datetime.now(timezone.utc).isoformat()


def run_path(run_id: str) -> Path:
    if not SAFE_NAME.fullmatch(run_id) or run_id in {".", ".."}:
        raise ValueError("Invalid run ID.")
    path = RUNS / run_id
    if path.is_symlink() or not path.is_dir():
        raise FileNotFoundError("Run not found.")
    return path


def entries(path: Path) -> list[dict]:
    if not path.exists():
        return []
    lines = path.read_text(encoding="utf-8").splitlines()
    return [json.loads(line) for line in lines if line.endswith("}")]


def workbench_artifacts(path: Path) -> list[str]:
    exports = [
        name for name in ("ai_log.jsonl", "gate_approvals.json", "engineer_reviews.json", "pipeline.log")
        if (path / name).is_file()
    ]
    exports += [
        file.relative_to(path).as_posix()
        for folder in STAGE_DIRS
        for file in sorted((path / folder).glob("*")) if file.is_file() and not file.is_symlink()
    ]
    return exports


def run_summary(path: Path, *, active: bool = False) -> dict:
    request = read_json(path / "workbench_request.json", {})
    result = read_json(path / "workbench_result.json", {})
    exit_code = result.get("exit_code")
    demo_complete = (path / "gate_approvals.json").is_file()
    gate = read_json(path / "workbench_gate.json", {}).get("stage") if active else None
    if exit_code is not None:
        status = {0: "complete", 2: "stopped"}.get(exit_code, "failed")
    elif gate:
        status = "awaiting_review"
    elif active:
        status = "running"
    elif demo_complete:
        status = "complete"
    else:
        status = "interrupted"
    return {"id": path.name, "status": status, "gate": gate, **request}


def run_detail(path: Path, *, active: bool) -> dict:
    summary = run_summary(path, active=active)
    screening = read_json(path / "m5_screening" / "screening_result.json", {})
    selected = screening.get("selected_concept_id")
    log = path / "pipeline.log"
    return {
        **summary,
        "concepts": read_json(path / "m4_concepts" / "m4_summary.json", []),
        "screening": screening,
        "dfmea": read_json(path / "m6_dfmea" / f"{selected}_dfmea.json", []) if selected else [],
        "dvp": read_json(path / "m7_dvp" / "dvp_package.json", {}),
        "mesh": read_json(path / "m8_cae" / "mesh_report.json", {}),
        "audit": entries(path / "ai_log.jsonl"),
        "reviews": read_json(path / "engineer_reviews.json", {}),
        "files": workbench_artifacts(path),
        "log": log.read_text(encoding="utf-8", errors="replace")[-7000:] if log.is_file() else "",
    }


def concept_from(items: list[dict], cid: str) -> dict:
    match = next((item for item in items if item["artifact"]["parameters"]["concept_id"] == cid), None)
    if not match:
        raise ValueError("Select a concept in the current run.")
    return match


@lru_cache(maxsize=20)
def tessellate(path: Path, mtime: int) -> bytes:
    from build123d import import_step

    solid = import_step(path)
    vertices, triangles = solid.tessellate(0.12, 0.18)
    if not triangles:
        raise ValueError("The STEP file contains no tessellated faces.")
    return json.dumps({
        "vertices": [round(float(x), 5) for vertex in vertices for x in tuple(vertex)],
        "triangles": [int(x) for triangle in triangles for x in triangle],
    }, separators=(",", ":")).encode()


class RunStopped(Exception):
    pass


def wait_for_review(path: Path, stage: str) -> dict:
    gate = path / "workbench_gate.json"
    write_json(gate, {"stage": stage})
    print(f"Awaiting engineer review of {stage}.")
    try:
        while True:
            if (path / "workbench_stop.json").exists():
                raise RunStopped
            reviews = read_json(path / "engineer_reviews.json", {}).get(stage, [])
            if reviews and reviews[-1]["decision"] == "reviewed":
                return reviews[-1]
            time.sleep(0.35)
    finally:
        gate.unlink()


def pipeline_worker(run_id: str) -> int:
    from modules.m4_concepts.nl_editor import apply_nl_parameter_edit
    from orchestrator import run_m4_to_m8_pipeline
    from schemas.pipeline import ConceptParameters

    path = run_path(run_id)
    body = read_json(path / "workbench_request.json")
    cadquery_source = path / REFERENCE_FILE if body.get("model_source") == "cadquery" else None
    params = None
    if "parent" in body:
        parent = run_path(body["parent"])
        saved = read_json(parent / "m4_concepts" / "m4_summary.json", [])
        params = [ConceptParameters.model_validate(item["artifact"]["parameters"]) for item in saved]
        index = next(i for i, candidate in enumerate(params) if candidate.concept_id == body["concept"])
        original = params[index]
        if body.get("instruction"):
            updated, note, _ = apply_nl_parameter_edit(original, body["instruction"])
            changes = {
                key: getattr(updated, key) for key in EDITABLE
                if getattr(updated, key) != getattr(original, key)
            }
        else:
            changes = body["parameters"]
            note = "Updated bracket dimensions."
        params[index] = ConceptParameters.model_validate({**original.model_dump(), **changes})
        if params[index] == original:
            raise ValueError("The edit did not change any supported dimension.")
        print(note)
    run_m4_to_m8_pipeline(
        run_dir=path.relative_to(ROOT),
        concept_parameters=params,
        cadquery_source=cadquery_source,
        review_stage=(lambda stage: wait_for_review(path, stage)) if body.get("gated") else None,
    )
    return 0


class WorkbenchServer(ThreadingHTTPServer):
    allow_reuse_address = False
    lock = Lock()
    geometry_lock = Lock()
    job: tuple[str, subprocess.Popen] | None = None

    def active_run(self) -> str | None:
        return self.job[0] if self.job and self.job[1].poll() is None else None

    def preview(self, body: dict) -> dict:
        from modules.m4_concepts.templates import generate_concept

        path = run_path(str(body.get("run", "")))
        items = read_json(path / "m4_concepts" / "m4_summary.json", [])
        item = concept_from(items, body.get("concept"))
        params, changes = proposed_dimensions(item["artifact"]["parameters"], body.get("parameters", {}))
        with self.geometry_lock:
            if changes:
                cadquery_source = path / REFERENCE_FILE if params.template_name == "cadquery_reference" else None
                try:
                    artifact, dfm = generate_concept(params, out_dir=RUNS / "previews", cadquery_source=cadquery_source)
                except ValueError as exc:
                    raise ValueError(str(exc) if cadquery_source else "CAD could not rebuild with these dimensions.") from exc
                except Exception as exc:
                    raise ValueError("CAD could not rebuild with these dimensions.") from exc
                file = Path(artifact.step_path)
                item = {"artifact": artifact.model_dump(mode="json"), "dfm": dfm.model_dump(mode="json")}
            else:
                file = path / "m4_concepts" / (params.concept_id + ".step")
            geometry = json.loads(tessellate(file, file.stat().st_mtime_ns))
        return {**item, "geometry": geometry}

    def chat(self, body: dict) -> dict:
        messages = body.get("messages")
        if not isinstance(messages, list) or not 1 <= len(messages) <= 7:
            raise ValueError("Send up to seven recent chat messages.")
        if any(not isinstance(m, dict) or m.get("role") not in {"user", "assistant"}
               or not isinstance(m.get("content"), str) or not m["content"].strip()
               or len(m["content"]) > 2000 for m in messages) or messages[-1]["role"] != "user":
            raise ValueError("Enter a chat question or dimension change.")
        run = {}
        item = None
        draft = {}
        if body.get("run"):
            path = run_path(str(body["run"]))
            run = run_detail(path, active=path.name == self.active_run())
            if body.get("concept"):
                item = concept_from(run["concepts"], body["concept"])
                original = item["artifact"]["parameters"]
                params, _ = proposed_dimensions(original, body.get("parameters", {}))
                draft = {k: getattr(params, k) for k in dimensions_for(params.template_name)}
        context = bracket_context(run, item, draft, read_json(ROOT / "inputs" / "srb_req_001.json"))
        if item and body.get("parameters"):
            try:
                preview = self.preview(body)
                context["draft_CAD"] = {
                    "mass_g": preview["artifact"]["mass_g"], "bbox_mm": preview["artifact"]["bbox_mm"],
                    "DFM": preview["dfm"],
                }
            except ValueError:
                context["draft_CAD"] = "The draft dimensions failed CAD regeneration."
        clean_messages = [{"role": m["role"], "content": m["content"].strip()} for m in messages]
        result = answer(clean_messages, context)
        updates = result["updates"]
        result["updates"] = {}
        if item and updates:
            try:
                _, result["updates"] = proposed_dimensions({**original, **draft}, updates)
            except ValueError:
                result["reply"] += " The proposed values fell outside the supported bracket dimensions."
        return result

    def launch_pipeline(self, body: dict) -> dict:
        if self.active_run():
            raise ValueError("A pipeline run is already in progress.")
        request = {"created_at": now(), "gated": body.get("gated") is True}
        cadquery_source = None
        if "parent" in body:
            parent = run_path(str(body["parent"]))
            concepts = read_json(parent / "m4_concepts" / "m4_summary.json", [])
            concept = body.get("concept")
            current = concept_from(concepts, concept)["artifact"]["parameters"]
            if current["template_name"] == "cadquery_reference":
                cadquery_source = parent / REFERENCE_FILE
            instruction = str(body.get("instruction", "")).strip()
            parameters = body.get("parameters", {})
            if not isinstance(parameters, dict) or parameters.keys() - EDITABLE:
                raise ValueError("Only the displayed numeric dimensions can be changed.")
            if len(instruction) > 400 or bool(instruction) == bool(parameters):
                raise ValueError("Provide either one instruction or one set of dimensions.")
            if parameters:
                _, parameters = proposed_dimensions(current, parameters)
                if not parameters:
                    raise ValueError("Change a dimension before rebuilding.")
            request.update(parent=parent.name, concept=concept, instruction=instruction, parameters=parameters)
        elif body.get("model_source") == "cadquery":
            cadquery_source = REFERENCE_SOURCE
        if cadquery_source:
            if not cadquery_source.is_file() or not cadquery_python().is_file():
                raise ValueError("The CadQuery model or Python environment is missing. See the README.")
            request["model_source"] = "cadquery"
        run_id = "run-" + datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S") + "-" + uuid.uuid4().hex[:6]
        path = RUNS / run_id
        path.mkdir(parents=True)
        if cadquery_source:
            shutil.copyfile(cadquery_source, path / REFERENCE_FILE)
        write_json(path / "workbench_request.json", request)
        env = {**os.environ, "PYTHONUNBUFFERED": "1", "PYTHONIOENCODING": "utf-8"}
        try:
            with (path / "pipeline.log").open("wb") as log:
                process = subprocess.Popen(
                    [sys.executable, "-m", "workbench.server", "--worker", run_id],
                    cwd=ROOT, env=env, stdout=log, stderr=subprocess.STDOUT,
                    creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                )
        except OSError:
            write_json(path / "workbench_result.json", {"exit_code": 1})
            raise
        self.job = (run_id, process)
        return run_summary(path, active=True)

    def save_review(self, path: Path, body: dict) -> dict:
        stage = body.get("stage")
        engineer = str(body.get("engineer", "")).strip()
        notes = str(body.get("notes", "")).strip()
        decision = body.get("decision")
        if stage not in STAGES or decision not in {"reviewed", "needs_changes"}:
            raise ValueError("Choose a valid stage and review decision.")
        if not engineer or len(engineer) > 100 or len(notes) > 1000:
            raise ValueError("Enter an engineer name and keep notes under 1,000 characters.")
        if decision == "needs_changes" and not notes:
            raise ValueError("Describe the requested changes.")
        if stage not in {item["module_id"] for item in entries(path / "ai_log.jsonl")}:
            raise ValueError("This stage has no output to review yet.")
        current = run_summary(path, active=path.name == self.active_run())
        if current["status"] in {"running", "awaiting_review"} and current["gate"] != stage:
            raise ValueError("Review the stage currently awaiting a decision.")
        selection = {}
        if current["gate"] == "M5" and decision == "reviewed":
            screening = read_json(path / "m5_screening" / "screening_result.json", {})
            concept = body.get("selected_concept")
            if concept not in {score["concept_id"] for score in screening.get("scores", [])}:
                raise ValueError("Choose a concept to carry into M6 and M8.")
            selection["selected_concept"] = concept
            if concept != screening["recommended_concept_id"] and not notes:
                raise ValueError("Enter the rationale for selecting a different concept.")
        reviews = read_json(path / "engineer_reviews.json", {})
        reviews.setdefault(stage, []).append({
            "decision": decision, "engineer": engineer, "notes": notes, "timestamp": now(), **selection,
        })
        write_json(path / "engineer_reviews.json", reviews)
        return reviews


class Handler(BaseHTTPRequestHandler):
    server: WorkbenchServer

    def send_bytes(self, content: bytes, content_type: str, *, download: str | None = None,
                   status: HTTPStatus = HTTPStatus.OK) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(content)))
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Cache-Control", "no-store")
        if download:
            self.send_header("Content-Disposition", f'attachment; filename="{download}"')
        self.end_headers()
        self.wfile.write(content)

    def send_json(self, value, status: HTTPStatus = HTTPStatus.OK) -> None:
        self.send_bytes(json.dumps(value, allow_nan=False).encode(), "application/json", status=status)

    def send_file(self, path: Path, *, download: bool = False) -> None:
        mime = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
        if path.suffix in {".js", ".mjs"}:
            mime = "text/javascript"
        self.send_bytes(path.read_bytes(), mime, download=path.name if download else None)

    def do_GET(self) -> None:
        self.dispatch("GET")

    def do_POST(self) -> None:
        self.dispatch("POST")

    def dispatch(self, method: str) -> None:
        route = unquote(urlsplit(self.path).path)
        parts = route.strip("/").split("/")
        try:
            host = self.headers.get("Host", "").lower()
            allowed = {f"127.0.0.1:{self.server.server_port}", f"localhost:{self.server.server_port}"}
            if host not in allowed:
                self.send_json({"error": "Open the workbench on localhost."}, HTTPStatus.FORBIDDEN)
                return
            if method == "POST":
                origin = self.headers.get("Origin")
                if origin and origin not in {"http://" + address for address in allowed}:
                    self.send_json({"error": "Use the workbench page to make changes."}, HTTPStatus.FORBIDDEN)
                    return
                if self.headers.get_content_type() != "application/json":
                    raise ValueError("Send an application/json request.")
                size = int(self.headers.get("Content-Length", "0"))
                if not 0 < size <= 65536:
                    raise ValueError("Invalid request size.")
                body = json.loads(self.rfile.read(size))
                if not isinstance(body, dict):
                    raise ValueError("Expected a JSON object.")
                if parts == ["api", "chat"]:
                    self.send_json(self.server.chat(body))
                    return
                if parts == ["api", "preview"]:
                    self.send_json(self.server.preview(body))
                    return
                with self.server.lock:
                    if parts == ["api", "runs"]:
                        self.send_json(self.server.launch_pipeline(body), HTTPStatus.ACCEPTED)
                    elif len(parts) == 4 and parts[:2] == ["api", "runs"] and parts[3] == "review":
                        self.send_json(self.server.save_review(run_path(parts[2]), body))
                    elif len(parts) == 4 and parts[:2] == ["api", "runs"] and parts[3] == "stop":
                        path = run_path(parts[2])
                        current = run_summary(path, active=path.name == self.server.active_run())
                        if current["status"] != "awaiting_review":
                            raise ValueError("A run can be stopped while it is waiting at a review gate.")
                        write_json(path / "workbench_stop.json", {"timestamp": now()})
                        self.send_json({"stopping": True})
                    else:
                        raise FileNotFoundError("Route not found.")
            elif route == "/":
                self.send_file(STATIC / "index.html")
            elif parts[0] == "static":
                file = STATIC.joinpath(*parts[1:]).resolve()
                if not file.is_relative_to(STATIC):
                    raise FileNotFoundError("File not found.")
                self.send_file(file)
            elif parts == ["api", "runs"]:
                active = self.server.active_run()
                self.send_json([
                    run_summary(path, active=path.name == active)
                    for path in sorted(RUNS.iterdir(), key=lambda p: p.stat().st_mtime, reverse=True)
                    if path.is_dir() and (path.name == "full_m4_m8_demo" or
                                          (path / "workbench_request.json").is_file())
                ])
            elif parts == ["api", "project"]:
                from modules.m8_cae_prep.ccx_runner import find_ccx_binary

                self.send_json({
                    "spec": read_json(ROOT / "inputs" / "srb_req_001.json"),
                    "ccx_available": bool(find_ccx_binary()),
                    "assistant": provider_info(),
                    "cadquery_ready": REFERENCE_SOURCE.is_file() and cadquery_python().is_file(),
                })
            elif len(parts) >= 3 and parts[:2] == ["api", "runs"]:
                path = run_path(parts[2])
                if len(parts) == 3:
                    self.send_json(run_detail(path, active=path.name == self.server.active_run()))
                elif len(parts) == 5 and parts[3] == "geometry" and SAFE_NAME.fullmatch(parts[4]):
                    file = path / "m4_concepts" / (parts[4] + ".step")
                    with self.server.geometry_lock:
                        result = tessellate(file, file.stat().st_mtime_ns)
                    self.send_bytes(result, "application/json")
                elif parts[3] == "files":
                    relative = "/".join(parts[4:])
                    if relative not in workbench_artifacts(path):
                        raise FileNotFoundError("Artifact not found.")
                    file = path / relative
                    if not file.resolve().is_relative_to(path):
                        raise FileNotFoundError("Artifact not found.")
                    self.send_file(file, download=file.suffix != ".png")
                else:
                    raise FileNotFoundError("Route not found.")
            else:
                raise FileNotFoundError("Route not found.")
        except (BrokenPipeError, ConnectionResetError):
            return
        except FileNotFoundError as exc:
            self.send_json({"error": str(exc)}, HTTPStatus.NOT_FOUND)
        except ValueError as exc:
            self.send_json({"error": str(exc)}, HTTPStatus.BAD_REQUEST)
        except Exception as exc:
            self.log_error("%s", exc)
            self.send_json({"error": "The workbench could not complete this request."},
                           HTTPStatus.INTERNAL_SERVER_ERROR)

    def log_request(self, code="-", size="-") -> None:
        if str(code) not in {"200", "202"}:
            super().log_request(code, size)


def main() -> int:
    parser = argparse.ArgumentParser(description="VAIPER CAD workbench")
    parser.add_argument("--port", type=int, default=8876)
    parser.add_argument("--worker", help=argparse.SUPPRESS)
    args = parser.parse_args()
    os.chdir(ROOT)
    if args.worker:
        exit_code = 1
        try:
            exit_code = pipeline_worker(args.worker)
        except RunStopped:
            print("Run stopped at the engineer review gate.")
            exit_code = 2
        finally:
            write_json(run_path(args.worker) / "workbench_result.json", {"exit_code": exit_code})
        return exit_code
    RUNS.mkdir(exist_ok=True)
    with WorkbenchServer(("127.0.0.1", args.port), Handler) as server:
        print(f"VAIPER workbench at http://127.0.0.1:{args.port}", flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
