"""Google ADK integration for the Cloud Cost Optimization Agent."""

from __future__ import annotations

import asyncio
from typing import Any, Dict, Optional

from cloud_cost_agent import CloudCostOptimizationAgent

try:
    from google.adk.agents import Agent
except ImportError as exc:  # pragma: no cover - dependency guard
    raise ImportError(
        "The Google Agent Development Kit (google-adk) is required for the ADK integration. "
        "Install it by following Google guidance for the Agent Developer Kit preview release."
    ) from exc


class CloudCostADKIntegration:
    """Expose the cloud cost optimizer through a Google ADK agent surface."""

    def __init__(
        self,
        project_id: Optional[str] = None,
        location: str = "us-central1",
        simulation_mode: bool = True,
        memory_path: str = "./memory",
        model: str = "gemini-2.0-flash",
    ) -> None:
        self._core_agent = CloudCostOptimizationAgent(
            project_id=project_id,
            location=location,
            simulation_mode=simulation_mode,
            memory_path=memory_path,
        )
        self._adk_agent = Agent(
            name="cloud_cost_optimizer",
            model=model,
            description=(
                "Coordinates monitoring, analysis, and safe execution of cloud savings actions "
                "across AWS environments."
            ),
            instruction=(
                "Respond as the orchestrator for cloud cost optimization. "
                "Do not hallucinate answers - always call one of the provided tools."
            ),
            tools=[
                self.run_optimization_cycle,
                self.run_monitoring_cycle,
                self.get_dashboard_snapshot,
                self.list_pending_approvals,
                self.approve_pending_action,
                self.toggle_simulation_mode,
            ],
        )

    @property
    def adk_agent(self) -> Agent:
        """Expose the configured Google ADK agent."""
        return self._adk_agent

    def _run_async(self, coroutine) -> Any:
        """Execute asynchronous routines from synchronous ADK tool functions."""
        return asyncio.run(coroutine)

    def run_optimization_cycle(self) -> Dict[str, Any]:
        """Tool: run a single optimization pass and return the result payload."""
        result = self._run_async(self._core_agent.run_single_optimization())
        return {"status": "success", "result": result}

    def run_monitoring_cycle(self) -> Dict[str, Any]:
        """Tool: run the monitoring workflow once."""
        result = self._run_async(self._core_agent.run_monitoring_cycle())
        return {"status": "success", "result": result}

    def get_dashboard_snapshot(self) -> Dict[str, Any]:
        """Tool: return the latest dashboard summary."""
        dashboard = self._run_async(self._core_agent.get_dashboard_data())
        return {"status": "success", "dashboard": dashboard}

    def list_pending_approvals(self) -> Dict[str, Any]:
        """Tool: list actions waiting for human approval."""
        approvals = self._core_agent.get_pending_approvals()
        return {"status": "success", "approvals": approvals, "count": len(approvals)}

    def approve_pending_action(self, action_id: str, approve: bool = True) -> Dict[str, Any]:
        """Tool: approve or reject a pending action by identifier."""
        result = self._run_async(self._core_agent.approve_action(action_id, approve))
        return {"status": "success", "result": result}

    def toggle_simulation_mode(self, enabled: Optional[bool] = None) -> Dict[str, Any]:
        """Tool: toggle the simulation guardrails on or off."""
        if enabled is None:
            enabled = not self._core_agent.simulation_mode
        self._core_agent.set_simulation_mode(enabled)
        return {"status": "success", "simulation_mode": enabled}

