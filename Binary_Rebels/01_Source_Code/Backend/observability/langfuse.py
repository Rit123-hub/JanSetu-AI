"""Opt-in metadata-only OTLP/HTTP JSON export to Langfuse Cloud.

Only opaque trace IDs, fixed agent names, timestamps, generic outcomes and
allowlisted operational summaries are exported. Citizen identifiers, raw
grievance text, prompts, audio, claims, API responses, internal references
and sensitive policy details are excluded.
"""

import hashlib
import json
import logging
import os
import re
import time

import httpx

from backend.core.database import transaction


LOG = logging.getLogger("jansetu.langfuse")

HOSTS = {
    "eu": "https://cloud.langfuse.com",
    "us": "https://us.cloud.langfuse.com",
    "jp": "https://jp.cloud.langfuse.com",
}

AGENT_NAMES = {
    1: "Intake",
    2: "Policy",
    3: "Case memory",
    4: "Duplicate detection",
    5: "SLA prediction",
    6: "Mock action",
}

STEP_STATUSES = (
    "complete", "blocked", "skipped", "waiting", "review", "error", "interrupted"
)
RUN_STATES = ("completed", "review", "error", "interrupted")
PROCESSING = ("attempted", "not_run", "unknown")
REASONS = (
    "policy_review_required", "ticket_not_awaiting_action",
    "officer_authorization_required", "required_analysis_incomplete",
    "duplicate_review_required", "policy_changed", "execution_gate_blocked",
    "workflow_error", "worker_interrupted", "completion_gate_pending",
)

INPUT_RULES = {
    1: {"source_kind": ("persisted_complaint",)},
    2: {"policy_validation_requested": bool},
    3: {"policy_permitted": bool, "retrieval_mode": ("advisory",), "generate_brief_requested": bool},
    4: {"policy_permitted": bool, "duplicate_scan_requested": bool},
    5: {"policy_permitted": bool, "sla_evaluation_requested": bool},
    6: {
        "mock_execution_requested": bool,
        "required_analysis_complete": bool,
        "duplicate_scan_available": bool,
        "duplicate_candidates_found": bool,
        "policy_snapshot_consistent": bool,
        "mock_action_mode": ("apply_shared", "automate", "autonomous"),
        "evidence_required": bool,
        "evidence_approved": bool,
    },
}

OUTPUT_RULES = {
    1: {"persisted_complaint_found": bool, "new_llm_call": bool,
        "untrusted_instructions_ignored": bool, "private_details_masked": bool},
    2: {
        "policy_dataset_available": bool,
        "policy_snapshot_available": bool,
        "routine_processing_permitted": bool,
        "human_review_required": bool,
    },
    3: {
        "retrieval_result": ("success", "no_match", "error", "unavailable"),
        "evidence_count": int,
        "quarantined_record_count": int,
        "search_engine": ("FAISS IndexFlatIP", "NumPy exact cosine"),
    },
    4: {
        "scan_result": ("matches", "grouped", "no_match", "error", "unavailable"),
        "candidate_count": int,
        "records_compared": int,
        "duplicate_review_required": bool,
    },
    5: {
        "prediction_mode": ("predicted", "deadline_only", "unavailable"),
        "deadline_evaluated": bool,
        "ml_prediction_available": bool,
        "sla_alert_band": ("overdue", "due_soon", "high_risk", "monitor", "unscored"),
    },
    6: {
        "simulation_only": bool,
        "mock_execution_attempted": bool,
        "execution_gate_blocked": bool,
        "citizen_confirmation_required": bool,
        "mock_work_order_state": ("assigned", "completed", "cancelled"),
    },
}


def config():
    region = os.getenv("LANGFUSE_REGION", "eu").lower()
    secret_key = os.getenv("LANGFUSE_SECRET_KEY", "").strip()
    project_id = os.getenv("LANGFUSE_PROJECT_ID", "").strip()
    host = HOSTS.get(region)

    if (
        host
        and secret_key
        and project_id
        and os.getenv("JANSETU_LANGFUSE_EXPORT") == "1"
    ):
        return host, secret_key, project_id

    return None


def attr(key, value):
    return {"key": key, "value": {"stringValue": str(value)}}


def json_attr(key, value):
    return attr(key, json.dumps(value, ensure_ascii=False, allow_nan=False, separators=(",", ":")))


def _safe_fields(summary, rules):
    if not isinstance(summary, dict):
        return {}

    safe = {}
    for key, rule in rules.items():
        value = summary.get(key)
        if rule is bool:
            if type(value) is bool:
                safe[key] = value
        elif rule is int:
            if type(value) is int and 0 <= value <= 1_000_000:
                safe[key] = value
        elif type(value) is str and value in rule:
            safe[key] = value
    return safe


def _outcome(value, allowed):
    return value if type(value) is str and value in allowed else "unknown"


def _agent_summaries(step, agent, outcome):
    inputs = _safe_fields(
        step.get("input_summary"),
        {"processing": PROCESSING, **INPUT_RULES[agent]},
    )
    outputs = _safe_fields(
        step.get("output_summary"),
        {"reason": REASONS, **OUTPUT_RULES[agent]},
    )

    if not inputs:
        inputs = {"summary_status": "not_recorded"}
    if not outputs:
        outputs = {"summary_status": "not_recorded"}

    return (
        {"operation": AGENT_NAMES[agent], **inputs},
        {"status": outcome, **outputs},
    )


def _timestamp(value):
    if (
        (type(value) is int and value >= 0)
        or (type(value) is str and re.fullmatch(r"[0-9]{1,20}", value))
    ):
        number = int(value)
        if 0 <= number <= 2**64 - 1:
            return str(number)
    raise ValueError("Invalid workflow timestamp")


def payload(run):
    trace = run["trace_id"]
    if (
        type(trace) is not str
        or not re.fullmatch(r"[0-9a-f]{32}", trace)
        or trace == "0" * 32
    ):
        raise ValueError("Invalid workflow trace ID")

    root_id = hashlib.sha256((trace + ":root").encode()).hexdigest()[:16]

    def span(name, start, end, outcome, span_id, parent=None, *,
             observation_type="span", input_summary, output_summary):
        obj = {
            "traceId": trace,
            "spanId": span_id,
            "name": name,
            "kind": 1,
            "startTimeUnixNano": _timestamp(start),
            "endTimeUnixNano": _timestamp(end),
            "attributes": [
                attr("langfuse.observation.type", observation_type),
                attr("langfuse.observation.metadata.outcome", outcome),
                json_attr("langfuse.observation.input", input_summary),
                json_attr("langfuse.observation.output", output_summary),
            ],
            "status": {"code": 2 if outcome == "error" else 1},
        }
        if parent:
            obj["parentSpanId"] = parent
        return obj

    state = _outcome(run["state"], RUN_STATES)
    root_input = {
        "workflow": "six_agent_grievance_workflow",
        "simulation_only": True,
        **_safe_fields(run, {"execute_mock": bool}),
    }
    spans = [
        span(
            "JanSetu workflow", run["started_ns"], run["ended_ns"], state, root_id,
            input_summary=root_input,
            output_summary={
                "status": state,
                "agent_observations_recorded": len(run["steps"]),
            },
        )
    ]

    seen = set()
    for step in run["steps"]:
        agent = step["agent"]
        if type(agent) is not int or agent not in AGENT_NAMES or agent in seen:
            raise ValueError("Invalid or repeated agent number")
        seen.add(agent)

        outcome = _outcome(step["status"], STEP_STATUSES)
        input_summary, output_summary = _agent_summaries(step, agent, outcome)
        step_id = hashlib.sha256((trace + ":" + str(agent)).encode()).hexdigest()[:16]

        spans.append(
            span(
                "Agent %02d · %s" % (agent, AGENT_NAMES[agent]),
                step["started_ns"], step["ended_ns"], outcome, step_id, root_id,
                observation_type="agent",
                input_summary=input_summary,
                output_summary=output_summary,
            )
        )

    return {
        "resourceSpans": [
            {
                "resource": {
                    "attributes": [
                        attr("service.name", "jansetu-ai"),
                        attr("deployment.environment.name", "fictional-demo"),
                    ]
                },
                "scopeSpans": [
                    {"scope": {"name": "jansetu.workflow"}, "spans": spans}
                ],
            }
        ]
    }


def export_next(path):
    cfg = config()

    if not cfg:
        return False

    with transaction(path, write=True) as db:
        record = db.execute(
            """
            SELECT id, payload
            FROM workflow_runs
            WHERE state IN (
                'completed',
                'review',
                'error',
                'interrupted'
            )
            AND export_state = 'not_sent'
            ORDER BY queued_at
            LIMIT 1
            """
        ).fetchone()

        if not record:
            return False

        db.execute(
            """
            UPDATE workflow_runs
            SET export_state = 'sending', updated_at = ?
            WHERE id = ?
            """,
            (time.time(), record["id"])
        )

    host, secret_key, project_id = cfg
    export_status = "failed"

    try:
        response = httpx.post(
            host + "/api/public/otel/v1/traces",
            json=payload(json.loads(record["payload"])),
            headers={
                "Authorization": f"Bearer {secret_key}",
                "langfuse-project-id": project_id,
                "x-langfuse-ingestion-version": "4",
                "Content-Type": "application/json",
            },
            timeout=10,
            follow_redirects=False
        )

        response.raise_for_status()

        result = response.json() if response.content else {}
        partial = result.get("partialSuccess") or {}
        rejected = int(partial.get("rejectedSpans", 0) or 0)

        if rejected == 0:
            export_status = "sent"
            LOG.info(
                "Langfuse trace exported successfully. Workflow ID: %s",
                record["id"]
            )
        else:
            LOG.warning(
                "Langfuse rejected %s spans for workflow %s.",
                rejected,
                record["id"]
            )

    except httpx.HTTPStatusError as exc:
        LOG.warning("Langfuse HTTP error %s.", exc.response.status_code)

    except httpx.RequestError as exc:
        LOG.warning(
            "Langfuse network error: %s",
            type(exc).__name__
        )

    except Exception as exc:
        LOG.warning("Langfuse trace export failed: %s", type(exc).__name__)

    with transaction(path, write=True) as db:
        db.execute(
            """
            UPDATE workflow_runs
            SET export_state = ?, updated_at = ?
            WHERE id = ?
            """,
            (export_status, time.time(), record["id"])
        )

    return export_status == "sent"


def status(path):
    with transaction(path) as db:
        counts = {
            row["export_state"]: row["n"]
            for row in db.execute(
                """
                SELECT export_state, COUNT(*) AS n
                FROM workflow_runs
                GROUP BY export_state
                """
            )
        }

    return {
        "enabled": bool(config()),
        "provider": "Langfuse OTLP/HTTP",
        "metadata_only": True,
        "agent_io_summaries": True,
        "counts": counts
    }


def retry_failed(path):
    with transaction(path, write=True) as db:
        count = db.execute(
            """
            UPDATE workflow_runs
            SET export_state = 'not_sent'
            WHERE export_state = 'failed'
            OR (
                export_state = 'sending'
                AND updated_at < ?
            )
            """,
            (time.time() - 120,)
        ).rowcount

    return {"requeued": count}
