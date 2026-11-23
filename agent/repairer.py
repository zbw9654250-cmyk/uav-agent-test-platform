"""Bounded, public-only workflow repair orchestration.

The Repairer is deliberately a workflow agent rather than a device controller.
It may ask the MCP boundary for one of the registered recovery actions and can
only accept a caller supplied, public verification result before reporting a
repair as complete.
"""
from __future__ import annotations

from typing import Any, Callable


ALLOWED_ACTIONS = frozenset({
    "retry_tool",
    "requery_rag",
    "replan",
    "stop_and_report",
})

_FORBIDDEN_DETAIL_MARKERS = (
    "truth", "fault label", "raw stdout", "api key", "private path",
    "shell", "absolute path", "\\", "/mnt/", "/tmp/", "c:\\",
)


def sanitize_public_detail(value: Any) -> str:
    """Keep failure metadata public and bounded before it crosses MCP."""
    text = str(value or "")[:300]
    lowered = text.lower()
    if any(marker in lowered for marker in _FORBIDDEN_DETAIL_MARKERS):
        return "public workflow failure metadata only; detail redacted"
    return text


class Repairer:
    """Run a bounded MCP recovery loop with an explicit postcondition.

    ``rerun`` is owned by the workflow orchestrator.  It must return a public
    result with ``verified=True`` only after the affected workflow has been
    revalidated.  The Repairer never receives a shell command, a private path,
    or simulator truth.
    """

    def __init__(self, tool_call: Callable[[str, dict[str, Any]], dict[str, Any]],
                 max_attempts: int = 2) -> None:
        self.tool_call = tool_call
        self.max_attempts = max(0, min(int(max_attempts), 3))

    @staticmethod
    def _action(result: dict[str, Any]) -> str | None:
        proposal = result.get("proposal")
        if not isinstance(proposal, dict):
            return None
        action = proposal.get("action")
        return action if action in ALLOWED_ACTIONS else None

    def recover(self, stage: str, error_code: str, details: str = "",
                rerun: Callable[[str, int], dict[str, Any]] | None = None) -> dict[str, Any]:
        """Apply and verify at most ``max_attempts`` recovery actions.

        Without ``rerun`` the method preserves the old API's planning-only
        behavior and returns ``pending``.  The main multi-agent workflow always
        supplies ``rerun`` so retry/replan/requery actions re-enter the
        registered pipeline and are checked before success is reported.
        """
        trace: list[dict[str, Any]] = []
        initial_failure = {"stage": stage, "error_code": error_code,
                           "details": sanitize_public_detail(details)}
        current_failure = dict(initial_failure)

        def finish(result: dict[str, Any]) -> dict[str, Any]:
            return {**result, "initial_failure": dict(initial_failure),
                    "current_failure": dict(current_failure)}

        if self.max_attempts == 0:
            return finish({"status": "stopped", "reason": "repair_budget_zero", "trace": trace})

        last_rerun: dict[str, Any] | None = None
        for attempt in range(1, self.max_attempts + 1):
            stage = current_failure["stage"]
            error_code = current_failure["error_code"]
            details = current_failure["details"]
            bounded_details = sanitize_public_detail(details)
            # Reserve the marker's space so a 300-character failure cannot
            # erase attempt identity at the MCP boundary.
            marker = f"[repair_attempt={attempt}] "
            try:
                mcp_result = self.tool_call("repair_workflow_failure", {
                    "stage": stage,
                    "error_code": error_code,
                    "details": marker + bounded_details[:300 - len(marker)],
                })
            except Exception as exc:  # keep repair failures fail-closed and auditable
                return finish({"status": "failed", "trace": trace,
                        "reason": "MCP_RECOVERY_EXCEPTION",
                        "error": type(exc).__name__})
            if not isinstance(mcp_result, dict):
                return finish({"status": "failed", "trace": trace,
                        "reason": "INVALID_MCP_RECOVERY_RESULT"})
            action = self._action(mcp_result)
            step: dict[str, Any] = {
                "attempt": attempt,
                "stage": stage,
                "error_code": error_code,
                "mcp_status": mcp_result.get("status"),
                "action": action,
                "mcp_result": mcp_result,
            }
            verification = mcp_result.get("verification")
            if not isinstance(verification, dict) or not verification.get("verified"):
                recovery_ref = (mcp_result.get("proposal") or {}).get("recovery_ref", "")
                if recovery_ref:
                    try:
                        verification = self.tool_call("verify_workflow_recovery", {
                            "recovery_ref": recovery_ref,
                        })
                    except Exception as exc:
                        verification = {"verified": False, "code": type(exc).__name__}
                else:
                    verification = {"verified": False, "code": "RECOVERY_REF_MISSING"}
            step["recovery_verification"] = verification
            if mcp_result.get("status") != "succeeded" or action is None:
                step["failure"] = "MCP_RECOVERY_REJECTED"
                trace.append(step)
                return finish({"status": "failed", "trace": trace,
                        "reason": "MCP_RECOVERY_REJECTED"})
            if not isinstance(verification, dict) or not verification.get("verified"):
                step["failure"] = "RECOVERY_VERIFICATION_FAILED"
                trace.append(step)
                return finish({"status": "failed", "trace": trace,
                        "reason": "RECOVERY_VERIFICATION_FAILED"})

            if action == "stop_and_report":
                step["postcondition"] = "stopped_by_policy"
                trace.append(step)
                return finish({"status": "stopped", "action": action, "trace": trace,
                        "last_rerun": last_rerun, "reason": "stop_and_report"})

            if rerun is None:
                step["postcondition"] = "awaiting_orchestrator_rerun"
                trace.append(step)
                return finish({"status": "pending", "action": action, "trace": trace,
                        "next_step": (mcp_result.get("applied") or {}).get("next_step")})

            rerun_result = rerun(action, attempt)
            if not isinstance(rerun_result, dict):
                rerun_result = {"verified": False, "code": "INVALID_RERUN_RESULT"}
            last_rerun = rerun_result
            step["rerun"] = {
                "verified": bool(rerun_result.get("verified")),
                "status": rerun_result.get("status"),
                "failure": rerun_result.get("failure"),
            }
            if rerun_result.get("verified") is True:
                step["postcondition"] = "workflow_revalidated"
                trace.append(step)
                return finish({
                    "status": "repaired",
                    "action": action,
                    "attempts": attempt,
                    "trace": trace,
                    "rerun": rerun_result,
                })
            step["postcondition"] = "rerun_not_verified"
            trace.append(step)
            failure = rerun_result.get("failure")
            if (isinstance(failure, dict)
                    and isinstance(failure.get("stage"), str)
                    and isinstance(failure.get("error_code"), str)
                    and failure["error_code"]):
                current_failure = {"stage": failure["stage"],
                                   "error_code": failure["error_code"],
                                   "details": sanitize_public_detail(failure.get("details", ""))}

        return finish({
            "status": "exhausted",
            "attempts": self.max_attempts,
            "trace": trace,
            "last_rerun": last_rerun,
            "reason": "REPAIR_ATTEMPT_EXHAUSTED",
        })
