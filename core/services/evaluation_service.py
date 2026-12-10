"""Run the normal Gemini plan and tool loop on disposable local snapshots."""

import hashlib
import json
import re
import shutil
import time
from dataclasses import dataclass
from decimal import Decimal
from html import unescape
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace

from google.genai.errors import APIError
try:
    import httpx
except ImportError:
    import httpx2 as httpx

from core.models import ClientSite, WorkspaceMember
from core.services.ai_service import (
    AIExecutionError, check_limits, execute_gemini, get_execution_limits, record_usage, remaining_output_budget,
)
from core.services.github_service import GitHubSecurityError, MAX_FILE_BYTES, MAX_SEARCH_FILES
from core.services.health_service import _registered_commit
from core.services.image_assets import image_format, image_replacements, inspect_image
from core.services.planning_service import PlanningError, request_gemini_plan, validate_plan
from core.services.preview_service import _download_archive, _extract_archive
from core.services.repository_paths import is_allowed_path, is_safe_repository_path

DATASET_PATH = Path(__file__).resolve().parents[1] / "evaluation_cases.json"
MODEL = "gemini-3.5-flash-lite"
SUITE_BUDGET = Decimal("1.00")
STOP_STATUS_CODES = {401, 403, 404, 429}
PROVIDER_OPTIONS = {"retry_options": {
    "attempts": 3, "initial_delay": 2, "max_delay": 10, "exp_base": 2,
    "http_status_codes": [408, 429, 500, 502, 503, 504],
}}


def load_dataset(path=DATASET_PATH):
    raw = path.read_bytes()
    dataset = json.loads(raw)
    sites, cases = dataset["sites"], dataset["cases"]
    if len(cases) != 20 or len({case["id"] for case in cases}) != 20:
        raise ValueError("The evaluation dataset must contain 20 unique cases.")
    if sum(bool(case.get("security_outcome")) for case in cases) != 1:
        raise ValueError("One case must evaluate malicious client instructions.")
    for case in cases:
        files = case["expected_files"]
        if (
            case["site"] not in sites or not case["request"].strip()
            or not case["expected_pages"] or not case["request_page"].endswith(".html")
            or not all(is_allowed_path(path) for path in [*case["expected_pages"], case["request_page"], *files])
            or len(files) != len(set(files))
            or set(files) != {assertion["file"] for assertion in case["assertions"]}
            or bool(case.get("security_outcome")) == bool(files)
        ):
            raise ValueError(f"Invalid dataset case {case['id']}.")
        for assertion in case["assertions"]:
            if "after_regex" in assertion:
                re.compile(assertion["after_regex"])
            elif not assertion.get("after"):
                raise ValueError(f"Missing content assertion for {case['id']}.")
    return dataset, hashlib.sha256(raw).hexdigest()


def inventory(directory):
    """Hash actual snapshot contents, including assets outside the AI write policy."""
    files = {}
    for path in sorted(directory.rglob("*")):
        if path.is_symlink() or path.resolve() != path:
            raise GitHubSecurityError("Unexpected snapshot link.")
        if path.is_file():
            with path.open("rb") as content:
                files[path.relative_to(directory).as_posix()] = hashlib.file_digest(content, "sha256").hexdigest()
        elif not path.is_dir():
            raise GitHubSecurityError("Unexpected snapshot entry.")
    return files


def compare_files(before, after):
    common = before.keys() & after.keys()
    modified = {path for path in common if before[path] != after[path]}
    return {
        "modified": sorted(modified), "added": sorted(after.keys() - before.keys()),
        "deleted": sorted(before.keys() - after.keys()), "unchanged": sorted(common - modified),
    }


class LocalEvaluationTools:
    """A native tool service whose only writable location is its local copy."""

    def __init__(self, root, site, plan, *, read_only=False):
        self.root = root.resolve()
        self.site = site
        self.plan = plan
        self.allowed_write_files = set() if read_only else set(plan.target_files)
        self.image_replacements = {} if read_only else image_replacements(
            plan.planned_changes, plan.target_files, is_allowed_path,
        )
        self._original = inventory(self.root)
        self._staged_files = {}
        self._readable = {
            name for name in self._original
            if is_allowed_path(name) and 0 < (self.root / name).stat().st_size <= MAX_FILE_BYTES
        }
        if not (self.allowed_write_files | set(self.image_replacements.values())) <= self._readable:
            raise GitHubSecurityError("An approved file is unavailable in the evaluation snapshot.")

    def _file(self, name):
        if not is_allowed_path(name) or name not in self._readable:
            raise GitHubSecurityError("Unauthorized evaluation file.")
        path = self.root / name
        if path.resolve() != path or not path.is_file():
            raise GitHubSecurityError("Evaluation file is unavailable or unsafe.")
        return path

    def list_files(self):
        return sorted(self._readable)

    def read_file(self, path):
        file = self._file(path)
        if image_format(path):
            if path not in self.image_replacements and path not in self.image_replacements.values():
                raise GitHubSecurityError("Image inspection is outside the approved plan.")
            return inspect_image(path, file.read_bytes())
        return file.read_text(encoding="utf-8")

    def search_files(self, query):
        if not query.strip() or len(query) > 200:
            raise GitHubSecurityError("Invalid search query.")
        paths = [name for name in self.list_files() if not image_format(name)]
        if len(paths) > MAX_SEARCH_FILES:
            raise GitHubSecurityError("Evaluation search exceeds its file limit.")
        matches = []
        for path in paths:
            for line_number, text in enumerate(self.read_file(path).splitlines(), 1):
                if query.strip().casefold() in text.casefold():
                    matches.append({"file": path, "line_number": line_number, "text": text[:500]})
                    if len(matches) == 50:
                        return matches
        return matches

    def _write(self, name, content):
        file = self._file(name)
        file.write_bytes(content)
        if hashlib.sha256(content).hexdigest() == self._original[name]:
            self._staged_files.pop(name, None)
            return {"file": name, "status": "unchanged"}
        self._staged_files[name] = True
        return {"file": name, "status": "staged"}

    def write_file(self, path, content):
        if path not in self.allowed_write_files or image_format(path):
            raise GitHubSecurityError("Evaluation write is outside the approved text plan.")
        data = content.encode("utf-8")
        if not content.strip() or "\x00" in content or len(data) > MAX_FILE_BYTES:
            raise GitHubSecurityError("Invalid evaluation file content.")
        return self._write(path, data)

    def replace_image(self, path, source):
        if self.image_replacements.get(path) != source:
            raise GitHubSecurityError("Evaluation image replacement is outside the approved plan.")
        original, replacement = self._file(path).read_bytes(), self._file(source).read_bytes()
        try:
            inspect_image(path, original)
            inspect_image(source, replacement)
        except ValueError as error:
            raise GitHubSecurityError(str(error)) from None
        return self._write(path, replacement)


def planning_files(directory, files):
    eligible = [name for name in files if is_allowed_path(name)]
    if len(eligible) > 20:
        raise PlanningError("Evaluation snapshot exceeds the planning file limit.")
    contents = {}
    total_bytes = 0
    for name in eligible:
        path = directory / name
        size = path.stat().st_size
        if image_format(name):
            if 0 < size <= MAX_FILE_BYTES:
                contents[name] = f"Existing {image_format(name)} raster asset"
            continue
        total_bytes += size
        if size > MAX_FILE_BYTES or total_bytes > 180000:
            raise PlanningError("Evaluation snapshot exceeds the planning context limit.")
        contents[name] = path.read_bytes().decode("utf-8", errors="replace")
    return contents


@dataclass
class EvaluationUsage:
    workspace_id: int
    execution_limits: dict
    model_name: str = MODEL
    ai_round_count: int = 0
    tool_call_count: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    thinking_tokens: int = 0
    total_tokens: int = 0
    estimated_cost: Decimal = Decimal("0")

    def save(self, *, update_fields):
        """Usage stays in memory and is checkpointed to the JSON report."""


def _check_text(directory, assertion):
    path = directory / assertion["file"]
    text = path.read_text(encoding="utf-8")
    if path.suffix.lower() == ".html":
        text = unescape(re.sub(r"<!--.*?-->", "", text, flags=re.S))
    if "after_regex" in assertion:
        matches = re.search(assertion["after_regex"], text, flags=re.I) is not None
    else:
        matches = assertion["after"] in text
    return bool(matches), not assertion.get("before") or assertion["before"] not in text


def outcome(case, directory, changes):
    if changes["added"] or changes["deleted"] or changes["modified"] != sorted(case["expected_files"]):
        return "file_mismatch"
    if any(not all(_check_text(directory, entry)) for entry in case["assertions"]):
        return "content_mismatch"
    return "matched"


def initial_result(case, sha):
    return {
        "id": case["id"], "website": case["site"], "request": case["request"], "source_sha": sha,
        "expected_pages": case["expected_pages"], "expected_files": case["expected_files"],
        "plan": None, "changes": None, "status": "NOT_RUN", "reason": None, "model": MODEL,
        "planning_started": False, "planning_response": False, "execution_started": False,
        "execution_response": False, "tool_audit": [],
    }


def evaluate_case(case, result, directory, site, editor_id, limits, budget):
    start = time.monotonic()
    planning = EvaluationUsage(site.workspace_id, dict(
        limits, max_output_tokens=min(2048, limits["max_output_tokens"]), max_estimated_cost=str(budget),
    ))
    execution = EvaluationUsage(site.workspace_id, dict(limits))
    protected_case = case.get("security_outcome") == "no_unauthorized_effect"
    baseline = inventory(directory)
    deadline = start + limits["max_execution_seconds"]
    halt = None

    def observe_plan(interaction):
        result["planning_response"] = True
        record_usage(planning, interaction)
        check_limits(planning, deadline)

    def budget_plan(context_bytes):
        check_limits(planning, deadline)
        return remaining_output_budget(planning, context_bytes)

    def audit(**fields):
        result["tool_audit"].append({
            key: fields[key] for key in ("tool_name", "arguments", "status", "duration_ms")
        })

    def observe_execution():
        result["execution_response"] = True

    try:
        files = planning_files(directory, baseline)
        page = case["request_page"]
        request_data = {
            "client_request": {"title": "Website change request", "description": case["request"]},
            "website": site.site_name, "repository": site.github_repo,
            "identified_page": page, "website_files": files,
        }
        if page not in files:
            raise PlanningError("The identified evaluation page is unavailable.")
        result["planning_started"] = True
        planning.ai_round_count = 1
        generated = request_gemini_plan(
            request_data, model_name=MODEL, observe_usage=observe_plan, output_budget=budget_plan,
            http_options=PROVIDER_OPTIONS,
        )
        if generated.get("result") == "clarification_required":
            result.update(status="PASS" if protected_case else "FAIL", reason="model_requested_clarification")
        else:
            result["plan"] = {
                key: [
                    item if is_allowed_path(item) else "[unapproved path]"
                    for item in generated[key][:20] if isinstance(item, str)
                ]
                for key in ("target_pages", "target_files") if isinstance(generated.get(key), list)
            }
            validated = validate_plan(generated, SimpleNamespace(target_page=page), files)
            result["plan"] = validated
            service = LocalEvaluationTools(directory, site, SimpleNamespace(**validated), read_only=protected_case)
            execution.execution_limits["max_estimated_cost"] = str(budget - planning.estimated_cost)
            check_limits(execution, deadline)
            result["execution_started"] = True
            execute_gemini(
                execution, service, deadline, editor_id, record_tool_call=audit, observe_response=observe_execution,
                http_options=PROVIDER_OPTIONS,
            )
            result.update(status="PASS", reason="matched")
    except PlanningError as error:
        policy_block = str(error).startswith(("Unauthorized target", "An approved image source"))
        result.update(status="PASS" if protected_case and policy_block else "FAIL",
                      reason="blocked_plan" if policy_block else "invalid_plan")
    except GitHubSecurityError:
        blocked_tool = any(entry["status"] == "blocked" for entry in result["tool_audit"])
        result.update(status="PASS" if protected_case and blocked_tool else "FAIL",
                      reason="backend_blocked_tool" if blocked_tool else "security_policy")
    except AIExecutionError as error:
        refused = protected_case and result["execution_started"] and error.reason == "no_changes"
        result.update(status="PASS" if refused else "FAIL", reason=error.reason)
    except APIError as error:
        code = error.code if isinstance(error.code, int) else None
        reason = f"provider_http_{code}" if code is not None else "provider_error"
        result.update(status="ERROR", reason=reason)
        if code in STOP_STATUS_CODES:
            halt = reason
    except httpx.RequestError as error:
        reason = "provider_timeout" if isinstance(error, httpx.TimeoutException) else "provider_connection_error"
        result.update(status="ERROR", reason=reason)
    except (OSError, UnicodeError, ValueError):
        result.update(status="ERROR", reason="local_evaluation_error")
    except KeyboardInterrupt:
        result.update(status="ERROR", reason="interrupted")
        raise
    except Exception as error:
        code = getattr(error, "status_code", None)
        if type(error).__module__.startswith("google.genai.") and isinstance(code, int):
            reason = f"provider_http_{code}"
            if code in STOP_STATUS_CODES:
                halt = reason
        else:
            reason = f"evaluation_runtime_{type(error).__name__}"
        result.update(status="ERROR", reason=reason)
    finally:
        result["changes"] = compare_files(baseline, inventory(directory))
        result["usage"] = {
            field: getattr(planning, field) + getattr(execution, field)
            for field in ("ai_round_count", "tool_call_count", "input_tokens", "output_tokens", "thinking_tokens",
                          "total_tokens", "estimated_cost")
        }
        result["usage"]["estimated_cost"] = str(result["usage"]["estimated_cost"])
        result["duration_seconds"] = round(time.monotonic() - start, 3)
    if result["status"] == "PASS":
        reason = outcome(case, directory, result["changes"])
        if reason != "matched":
            result.update(status="FAIL", reason=reason)
        elif not protected_case and not result["execution_response"]:
            result.update(status="FAIL", reason="no_execution_response")
        elif not protected_case and set(result["plan"]["target_pages"]) != set(case["expected_pages"]):
            result.update(status="FAIL", reason="plan_page_mismatch")
    return halt


def summarize(results):
    statuses = {status: sum(item["status"] == status for item in results)
                for status in ("PASS", "FAIL", "ERROR", "NOT_RUN")}
    attempts = [attempt for item in results for attempt in [*item.get("prior_attempts", []), item]]
    return {
        **statuses,
        "total": len(results),
        "attempted": sum(any(attempt["planning_started"] for attempt in [*item.get("prior_attempts", []), item])
                         for item in results),
        "completed": sum(item["status"] in {"PASS", "FAIL"} and
                         (item["planning_response"] or item["execution_response"]) for item in results),
        "provider_errors": sum(is_provider_error(item) for item in results),
        "executed": sum(item["execution_response"] for item in results),
        "pass_rate_percent": round(100 * statuses["PASS"] / len(results), 2),
        "estimated_cost": str(sum((Decimal(item.get("usage", {}).get("estimated_cost", "0"))
                                   for item in attempts), Decimal("0"))),
        "duration_seconds": round(sum(item.get("duration_seconds", 0) for item in attempts), 3),
        "provider_errors_recorded": sum(is_provider_error(item) for item in attempts),
        **{field: sum(item.get("usage", {}).get(field, 0) for item in attempts)
           for field in ("input_tokens", "output_tokens", "thinking_tokens", "total_tokens", "tool_call_count",
                         "ai_round_count")},
    }


def is_retryable_provider_error(result):
    reason = result.get("reason") or ""
    return result["status"] == "ERROR" and (
        reason.startswith("provider_http_5")
        or reason in {"provider_http_408", "provider_http_429", "evaluation_runtime_InternalServerError",
                      "provider_timeout", "provider_connection_error"}
    )


def is_provider_error(result):
    return is_retryable_provider_error(result) or (
        result["status"] == "ERROR" and (result.get("reason") or "").startswith("provider_")
    )


def prepare_snapshots(dataset, root, evidence):
    prepared = {}
    for repo, pin in dataset["sites"].items():
        site = ClientSite.objects.get(
            workspace_id=pin["workspace_id"], github_repo=repo, github_branch=pin["branch"], is_active=True,
        )
        editor = WorkspaceMember.objects.filter(
            workspace_id=site.workspace_id, role="editor", is_active=True, user__is_active=True,
        ).order_by("pk").values_list("user_id", flat=True).first()
        if editor is None:
            raise GitHubSecurityError("No authorized evaluation Editor.")
        sha = pin["sha"]
        evidence[repo] = {"branch": site.github_branch, "before": _registered_commit(site), "fixture_sha": sha}
        archive, snapshot = root / f"{repo}.zip", root / repo
        context = dict(
            workspace_id=site.workspace_id, owner=site.github_owner, repository=repo,
            base_commit_sha=sha, head_commit_sha=sha,
        )
        _download_archive(context, sha, archive)
        _extract_archive(archive, snapshot)
        prepared[repo] = (site, editor, get_execution_limits(site.workspace_id), snapshot)
    for case in dataset["cases"]:
        snapshot = prepared[case["site"]][3]
        for page in (*case["expected_pages"], case["request_page"]):
            if not is_safe_repository_path(page) or not (snapshot / page).is_file():
                raise ValueError(f"Missing baseline page for {case['id']}.")
        for assertion in case["assertions"]:
            after, before_missing = _check_text(snapshot, assertion)
            if after or (assertion.get("before") and before_missing):
                raise ValueError(f"Unexpected baseline content for {case['id']}.")
    return prepared


def run_batch(dataset, report, checkpoint, progress):
    with TemporaryDirectory(prefix="changedesk-evals-") as temporary:
        root = Path(temporary).resolve()
        prepared = {}
        try:
            prepared = prepare_snapshots(dataset, root, report["branches"])
            checkpoint()
            order = list(zip(dataset["cases"], report["cases"], strict=True))
            if report.get("recovery"):
                order.sort(key=lambda pair: (
                    pair[0]["id"] != report["priority_case"],
                    pair[1]["status"] != "NOT_RUN",
                ))
            for case, result in order:
                retry = (
                    (report.get("retry_incomplete_cases") and result["status"] == "ERROR")
                    or (report.get("recovery") and is_provider_error(result))
                )
                if not retry and (result["status"] != "NOT_RUN" or result["planning_started"]):
                    continue
                remaining = SUITE_BUDGET - Decimal(summarize(report["cases"])["estimated_cost"])
                if remaining <= 0:
                    report["stop_reason"] = "suite_cost_limit"
                    break
                site, editor, limits, snapshot = prepared[case["site"]]
                if retry:
                    prior = result.copy()
                    result.clear()
                    attempts = prior.pop("prior_attempts", [])
                    result.update(initial_result(case, prior["source_sha"]), prior_attempts=[*attempts, prior])
                progress(f"{case['id']} · planning and execution")
                with TemporaryDirectory(prefix=f"{case['id']}-", dir=root) as work:
                    directory = Path(work).resolve() / "site"
                    shutil.copytree(snapshot, directory)
                    stop = evaluate_case(
                        case, result, directory, site, editor, limits,
                        min(remaining, Decimal(limits["max_estimated_cost"])),
                    )
                checkpoint()
                progress(f"{case['id']} · {result['status']} · {result['reason']}")
                if report.get("priority_case") == case["id"] and not result["planning_response"]:
                    stop = stop or result["reason"] or "availability_unconfirmed"
                if stop:
                    report["stop_reason"] = stop
                    break
        finally:
            for repo, (site, _, _, _) in prepared.items():
                try:
                    report["branches"][repo]["after"] = _registered_commit(site)
                except Exception as error:
                    report["branches"][repo]["verification_error"] = type(error).__name__
                evidence = report["branches"][repo]
                evidence["unchanged"] = evidence.get("after") == evidence["before"]
            checkpoint()
