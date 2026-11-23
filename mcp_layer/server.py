"""MCP stdio server for the UAV local tools."""
from __future__ import annotations

from .registry import call_tool

try:
    from mcp.server.fastmcp import FastMCP
except (ImportError, ModuleNotFoundError):  # MCP SDK 2.x renamed FastMCP to MCPServer
    try:
        from mcp.server.mcpserver import MCPServer as FastMCP
    except ImportError as exc:  # pragma: no cover
        raise SystemExit("请安装 MCP Python SDK：python -m pip install mcp") from exc

mcp = FastMCP("uav-local-tools")


@mcp.tool()
def retrieve_public_knowledge(query: str, role: str, scenario_id: str | None = None, top_k: int = 4) -> dict:
    return call_tool("retrieve_public_knowledge", {"query": query, "role": role,
                                                    "scenario_id": scenario_id, "top_k": top_k})


@mcp.tool()
def validate_test_plan(public_plan: dict) -> dict:
    return call_tool("validate_test_plan", {"public_plan": public_plan})


@mcp.tool()
def run_ground_test(plan_ref: str) -> dict:
    return call_tool("run_ground_test", {"plan_ref": plan_ref})


@mcp.tool()
def get_public_observations(job_ref: str) -> dict:
    return call_tool("get_public_observations", {"job_ref": job_ref})


@mcp.tool()
def diagnose_simulated_fault(job_ref: str) -> dict:
    return call_tool("diagnose_simulated_fault", {"job_ref": job_ref})


@mcp.tool()
def classify_workflow_failure(stage: str, error_code: str, details: str = "") -> dict:
    return call_tool("classify_workflow_failure", {"stage": stage, "error_code": error_code, "details": details})


@mcp.tool()
def repair_workflow_failure(stage: str, error_code: str, details: str = "") -> dict:
    return call_tool("repair_workflow_failure", {"stage": stage, "error_code": error_code, "details": details})


@mcp.tool()
def verify_workflow_recovery(recovery_ref: str) -> dict:
    return call_tool("verify_workflow_recovery", {"recovery_ref": recovery_ref})


if __name__ == "__main__":
    mcp.run(transport="stdio")

