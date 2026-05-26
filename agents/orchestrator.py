"""Orchestrator Agent for coordinating multi-agent cost optimization workflows."""

import asyncio
import json
from datetime import datetime, timezone, timedelta
from typing import Dict, List, Any, Optional
from dataclasses import dataclass
from enum import Enum

from .base_agent import BaseAgent
from .monitor import MonitorAgent
from .analyzer import AnalyzerAgent
from .executor import ExecutorAgent


class WorkflowStatus(Enum):
    """Status of optimization workflows."""
    IDLE = "idle"
    MONITORING = "monitoring"
    ANALYZING = "analyzing"
    EXECUTING = "executing"
    WAITING_APPROVAL = "waiting_approval"
    COMPLETED = "completed"
    ERROR = "error"


@dataclass
class OptimizationWorkflow:
    """Optimization workflow definition."""
    workflow_id: str
    name: str
    description: str
    schedule: str  # cron-like schedule
    enabled: bool
    last_run: Optional[datetime]
    next_run: Optional[datetime]
    status: WorkflowStatus
    
    def to_dict(self) -> Dict[str, Any]:
        return {
            "workflow_id": self.workflow_id,
            "name": self.name,
            "description": self.description,
            "schedule": self.schedule,
            "enabled": self.enabled,
            "last_run": self.last_run.isoformat() if self.last_run else None,
            "next_run": self.next_run.isoformat() if self.next_run else None,
            "status": self.status.value
        }


class OrchestratorAgent(BaseAgent):
    """Main orchestrator agent that coordinates all cost optimization activities."""
    
    def __init__(
        self,
        agent_id: str = "orchestrator_agent",
        **kwargs
    ):
        super().__init__(agent_id, **kwargs)
        
        # Initialize sub-agents
        self.monitor_agent = MonitorAgent(memory_path=kwargs.get("memory_path", "./memory"))
        self.analyzer_agent = AnalyzerAgent(memory_path=kwargs.get("memory_path", "./memory"))
        self.executor_agent = ExecutorAgent(memory_path=kwargs.get("memory_path", "./memory"))
        
        # Workflow management
        self.workflows: Dict[str, OptimizationWorkflow] = {}
        self.current_workflow: Optional[str] = None
        self._workflow_task: Optional[asyncio.Task] = None
        
        # Initialize default workflows
        self._initialize_default_workflows()
    
    def _initialize_default_workflows(self) -> None:
        """Initialize default optimization workflows."""
        self.workflows = {
            "daily_optimization": OptimizationWorkflow(
                workflow_id="daily_optimization",
                name="Daily Cost Optimization",
                description="Daily analysis and safe action execution",
                schedule="0 9 * * *",  # 9 AM daily
                enabled=True,
                last_run=None,
                next_run=None,
                status=WorkflowStatus.IDLE
            ),
            "continuous_monitoring": OptimizationWorkflow(
                workflow_id="continuous_monitoring",
                name="Continuous Resource Monitoring", 
                description="Real-time monitoring with anomaly detection",
                schedule="*/5 * * * *",  # Every 5 minutes
                enabled=True,
                last_run=None,
                next_run=None,
                status=WorkflowStatus.IDLE
            ),
            "weekly_deep_analysis": OptimizationWorkflow(
                workflow_id="weekly_deep_analysis",
                name="Weekly Deep Analysis",
                description="Comprehensive analysis with tree-of-thought reasoning",
                schedule="0 6 * * 1",  # 6 AM every Monday
                enabled=True,
                last_run=None,
                next_run=None,
                status=WorkflowStatus.IDLE
            )
        }
        
        # Load saved workflow states
        saved_workflows = self.memory.retrieve("workflows", {})
        for workflow_id, workflow_data in saved_workflows.items():
            if workflow_id in self.workflows:
                workflow = self.workflows[workflow_id]
                workflow.enabled = workflow_data.get("enabled", workflow.enabled)
                workflow.last_run = datetime.fromisoformat(workflow_data["last_run"]) if workflow_data.get("last_run") else None
    
    async def execute(self, **kwargs) -> Dict[str, Any]:
        """Execute orchestration cycle."""
        self.logger.info("Starting orchestration cycle")
        
        try:
            # Check workflow schedules
            await self._check_workflow_schedules()
            
            # Process any pending communications
            await self._process_communications()
            
            # Health check all agents
            health_status = await self._check_agent_health()
            
            # Generate orchestrator insights
            insights = await self._generate_orchestrator_insights()
            
            result = {
                "orchestration_timestamp": datetime.now(timezone.utc).isoformat(),
                "agent_health": health_status,
                "active_workflows": [w.to_dict() for w in self.workflows.values() if w.status != WorkflowStatus.IDLE],
                "insights": insights,
                "current_workflow": self.current_workflow
            }
            
            self.memory.store("latest_orchestration", result)
            self.memory.append_to_history("orchestration_cycles", result)
            
            return result
            
        except Exception as e:
            self.logger.error("Orchestration cycle failed", error=str(e))
            return {"error": str(e)}
    
    async def _check_workflow_schedules(self) -> None:
        """Check if any workflows need to be executed."""
        current_time = datetime.now(timezone.utc)
        
        for workflow in self.workflows.values():
            if not workflow.enabled or workflow.status != WorkflowStatus.IDLE:
                continue
            
            # Simple schedule checking (in production, use proper cron parser)
            should_run = False
            
            if workflow.schedule == "*/5 * * * *":  # Every 5 minutes
                if not workflow.last_run or (current_time - workflow.last_run).total_seconds() >= 300:
                    should_run = True
            elif workflow.schedule == "0 9 * * *":  # Daily at 9 AM
                if not workflow.last_run or (
                    workflow.last_run.date() < current_time.date() and current_time.hour >= 9
                ):
                    should_run = True
            elif workflow.schedule == "0 6 * * 1":  # Weekly Monday 6 AM
                if not workflow.last_run or (
                    current_time.weekday() == 0 and current_time.hour >= 6 and 
                    (current_time - workflow.last_run).days >= 7
                ):
                    should_run = True
            
            if should_run:
                await self._execute_workflow(workflow.workflow_id)
    
    async def _execute_workflow(self, workflow_id: str) -> Dict[str, Any]:
        """Execute a specific workflow."""
        if workflow_id not in self.workflows:
            return {"error": f"Workflow {workflow_id} not found"}
        
        workflow = self.workflows[workflow_id]
        workflow.status = WorkflowStatus.MONITORING
        workflow.last_run = datetime.now(timezone.utc)
        self.current_workflow = workflow_id
        
        self.logger.info("Executing workflow", workflow_id=workflow_id, name=workflow.name)
        
        try:
            if workflow_id == "continuous_monitoring":
                result = await self._execute_monitoring_workflow()
            elif workflow_id == "daily_optimization":
                result = await self._execute_optimization_workflow()
            elif workflow_id == "weekly_deep_analysis":
                result = await self._execute_deep_analysis_workflow()
            else:
                result = {"error": f"Unknown workflow type: {workflow_id}"}
            
            workflow.status = WorkflowStatus.COMPLETED
            self.current_workflow = None
            
            # Save workflow state
            self._save_workflow_states()
            
            return result
            
        except Exception as e:
            workflow.status = WorkflowStatus.ERROR
            self.current_workflow = None
            self.logger.error("Workflow execution failed", workflow_id=workflow_id, error=str(e))
            return {"error": str(e)}
    
    async def _execute_monitoring_workflow(self) -> Dict[str, Any]:
        """Execute continuous monitoring workflow."""
        # Run monitoring agent
        monitor_result = await self.monitor_agent.execute()
        
        # Check for immediate actions needed
        if monitor_result.get("anomalies_detected", 0) > 0:
            # Trigger quick analysis for anomalies
            analyzer_result = await self.analyzer_agent.execute(monitor_data=monitor_result)
            
            # Execute safe actions immediately
            recommendations = analyzer_result.get("recommendations", [])
            safe_recommendations = [r for r in recommendations if r.get("automation_eligible", False)]
            
            if safe_recommendations:
                executor_result = await self.executor_agent.execute(recommendations=safe_recommendations)
                return {
                    "workflow_type": "monitoring",
                    "monitor_result": monitor_result,
                    "analyzer_result": analyzer_result,
                    "executor_result": executor_result
                }
        
        return {
            "workflow_type": "monitoring",
            "monitor_result": monitor_result
        }
    
    async def _execute_optimization_workflow(self) -> Dict[str, Any]:
        """Execute daily optimization workflow."""
        # Step 1: Monitor current state
        self.workflows["daily_optimization"].status = WorkflowStatus.MONITORING
        monitor_result = await self.monitor_agent.execute()
        
        # Step 2: Analyze for optimization opportunities
        self.workflows["daily_optimization"].status = WorkflowStatus.ANALYZING
        analyzer_result = await self.analyzer_agent.execute(monitor_data=monitor_result)
        
        # Step 3: Execute safe optimizations
        self.workflows["daily_optimization"].status = WorkflowStatus.EXECUTING
        recommendations = analyzer_result.get("recommendations", [])
        executor_result = await self.executor_agent.execute(recommendations=recommendations)
        
        # Step 4: Check if waiting for approvals
        if executor_result.get("actions_pending_approval", 0) > 0:
            self.workflows["daily_optimization"].status = WorkflowStatus.WAITING_APPROVAL
        
        return {
            "workflow_type": "daily_optimization",
            "monitor_result": monitor_result,
            "analyzer_result": analyzer_result,
            "executor_result": executor_result,
            "total_potential_savings": analyzer_result.get("total_potential_savings", 0),
            "actions_executed": executor_result.get("safe_actions_executed", 0),
            "pending_approvals": executor_result.get("actions_pending_approval", 0)
        }
    
    async def _execute_deep_analysis_workflow(self) -> Dict[str, Any]:
        """Run weekly deep analysis with higher-confidence filtering."""
        # Enhanced monitoring with longer lookback
        monitor_result = await self.monitor_agent.execute()
        
        # Deep analysis with multiple reasoning paths
        analyzer_result = await self.analyzer_agent.execute(monitor_data=monitor_result)
        
        # Generate strategic insights using orchestrator-level reasoning
        strategic_insights = await self._generate_strategic_insights(monitor_result, analyzer_result)
        
        # Conservative execution for deep analysis (focus on highest confidence items)
        recommendations = analyzer_result.get("recommendations", [])
        high_confidence_recs = [r for r in recommendations if r.get("confidence_score", 0) > 0.8]
        
        executor_result = await self.executor_agent.execute(recommendations=high_confidence_recs)
        
        return {
            "workflow_type": "weekly_deep_analysis",
            "monitor_result": monitor_result,
            "analyzer_result": analyzer_result,
            "strategic_insights": strategic_insights,
            "executor_result": executor_result,
            "high_confidence_actions": len(high_confidence_recs),
            "total_recommendations": len(recommendations)
        }
    
    async def _generate_strategic_insights(
        self,
        monitor_result: Dict[str, Any],
        analyzer_result: Dict[str, Any]
    ) -> Dict[str, Any]:
        """Generate high-level strategic insights from recent agent activity."""
        context = {
            "monitor_data": monitor_result,
            "analysis_data": analyzer_result,
            "historical_workflows": self.memory.get_history("orchestration_cycles", limit=10),
            "cost_trends": self.memory.get_history("total_savings", limit=30),
            "organization_patterns": self.memory.retrieve("learned_patterns", {})
        }
        
        reasoning_result = await self.tree_of_thought_reasoning(
            problem="Generate strategic insights about cloud cost optimization patterns, trends, and opportunities for this organization",
            context=context,
            num_paths=3
        )
        
        insights = reasoning_result.final_decision
        
        # Update learned patterns
        if "patterns" in insights:
            current_patterns = self.memory.retrieve("learned_patterns", {})
            current_patterns.update(insights["patterns"])
            self.memory.store("learned_patterns", current_patterns)
        
        return insights
    
    async def _process_communications(self) -> None:
        """Process communications from other agents."""
        # Get recent communications
        communications = self.memory.get_history("communications", limit=10)
        
        for comm in communications:
            if comm.get("to") == self.agent_id and not comm.get("processed"):
                await self._handle_agent_communication(comm)
                # Mark as processed
                comm["processed"] = True
    
    async def _handle_agent_communication(self, communication: Dict[str, Any]) -> None:
        """Handle communication from another agent."""
        from_agent = communication.get("from")
        message = communication.get("message", "")
        
        self.logger.info("Processing communication", from_agent=from_agent, message=message)
        
        if "anomaly" in message.lower() or "urgent" in message.lower():
            # Trigger immediate analysis
            await self._execute_workflow("daily_optimization")
        elif "approval" in message.lower():
            # Check for pending approvals
            pending = self.executor_agent.get_pending_approvals()
            if pending:
                await self.communicate(
                    f"Found {len(pending)} actions pending approval: {[p['action_id'] for p in pending]}",
                    target_agent="notification_system"
                )
    
    async def _check_agent_health(self) -> Dict[str, Any]:
        """Check health status of all sub-agents."""
        health_checks = await asyncio.gather(
            self.monitor_agent.health_check(),
            self.analyzer_agent.health_check(),
            self.executor_agent.health_check(),
            return_exceptions=True
        )
        
        return {
            "monitor_agent": health_checks[0] if not isinstance(health_checks[0], Exception) else {"status": "error", "error": str(health_checks[0])},
            "analyzer_agent": health_checks[1] if not isinstance(health_checks[1], Exception) else {"status": "error", "error": str(health_checks[1])},
            "executor_agent": health_checks[2] if not isinstance(health_checks[2], Exception) else {"status": "error", "error": str(health_checks[2])},
            "orchestrator_agent": await self.health_check()
        }
    
    async def _generate_orchestrator_insights(self) -> Dict[str, Any]:
        """Generate insights about overall system performance and optimization opportunities."""
        # Get performance data from all agents
        monitor_metrics = self.monitor_agent.get_performance_summary()
        analyzer_metrics = self.analyzer_agent.get_performance_summary()
        executor_metrics = self.executor_agent.get_performance_summary()
        
        # Calculate system-wide metrics
        total_savings_tracked = self.memory.get_history("total_savings", limit=30)
        recent_executions = self.memory.get_history("orchestration_cycles", limit=10)
        
        context = {
            "agent_metrics": {
                "monitor": monitor_metrics,
                "analyzer": analyzer_metrics,
                "executor": executor_metrics
            },
            "system_performance": {
                "total_savings_history": total_savings_tracked,
                "recent_executions": recent_executions,
                "workflow_efficiency": self._calculate_workflow_efficiency()
            }
        }
        
        reasoning_result = await self.tree_of_thought_reasoning(
            problem="Analyze the overall system performance and identify opportunities to improve the cost optimization agent system itself",
            context=context,
            num_paths=2
        )
        
        return reasoning_result.final_decision
    
    def _calculate_workflow_efficiency(self) -> Dict[str, float]:
        """Calculate efficiency metrics for each workflow."""
        efficiency = {}
        
        for workflow_id, workflow in self.workflows.items():
            if workflow.last_run:
                # Simple efficiency calculation (can be enhanced)
                runs_last_week = len([
                    cycle for cycle in self.memory.get_history("orchestration_cycles", limit=50)
                    if cycle.get("current_workflow") == workflow_id and
                    datetime.fromisoformat(cycle["orchestration_timestamp"]) > 
                    datetime.now(timezone.utc) - timedelta(days=7)
                ])
                
                efficiency[workflow_id] = {
                    "runs_last_week": runs_last_week,
                    "success_rate": 0.9,  # Placeholder - calculate from actual results
                    "avg_savings_per_run": 25.0  # Placeholder
                }
        
        return efficiency
    
    def _save_workflow_states(self) -> None:
        """Save workflow states to memory."""
        workflow_states = {
            workflow_id: {
                "enabled": workflow.enabled,
                "last_run": workflow.last_run.isoformat() if workflow.last_run else None,
                "status": workflow.status.value
            }
            for workflow_id, workflow in self.workflows.items()
        }
        self.memory.store("workflows", workflow_states)
    
    async def start_continuous_orchestration(self) -> None:
        """Start continuous orchestration in background."""
        if self._workflow_task:
            self.logger.warning("Orchestration already running")
            return
        
        self._workflow_task = asyncio.create_task(self._orchestration_loop())
        self.logger.info("Started continuous orchestration")
    
    async def stop_orchestration(self) -> None:
        """Stop continuous orchestration."""
        if self._workflow_task:
            self._workflow_task.cancel()
            try:
                await self._workflow_task
            except asyncio.CancelledError:
                pass
            self._workflow_task = None
        
        # Stop all sub-agents
        await self.monitor_agent.stop_monitoring()
        
        self.logger.info("Stopped orchestration")
    
    async def _orchestration_loop(self) -> None:
        """Main orchestration loop."""
        while True:
            try:
                await self.execute()
                await asyncio.sleep(60)  # Check every minute
            except asyncio.CancelledError:
                break
            except Exception as e:
                self.logger.error("Error in orchestration loop", error=str(e))
                await asyncio.sleep(300)  # Wait 5 minutes before retrying
    
    # Management API methods
    
    def enable_workflow(self, workflow_id: str) -> Dict[str, Any]:
        """Enable a workflow."""
        if workflow_id not in self.workflows:
            return {"error": f"Workflow {workflow_id} not found"}
        
        self.workflows[workflow_id].enabled = True
        self._save_workflow_states()
        return {"status": f"Workflow {workflow_id} enabled"}
    
    def disable_workflow(self, workflow_id: str) -> Dict[str, Any]:
        """Disable a workflow."""
        if workflow_id not in self.workflows:
            return {"error": f"Workflow {workflow_id} not found"}
        
        self.workflows[workflow_id].enabled = False
        self._save_workflow_states()
        return {"status": f"Workflow {workflow_id} disabled"}
    
    def get_workflow_status(self) -> Dict[str, Any]:
        """Get status of all workflows."""
        return {
            "workflows": [w.to_dict() for w in self.workflows.values()],
            "current_workflow": self.current_workflow,
            "orchestration_active": self._workflow_task is not None
        }
    
    async def trigger_workflow(self, workflow_id: str) -> Dict[str, Any]:
        """Manually trigger a workflow."""
        if workflow_id not in self.workflows:
            return {"error": f"Workflow {workflow_id} not found"}
        
        return await self._execute_workflow(workflow_id)
    
    def get_system_dashboard(self) -> Dict[str, Any]:
        """Get comprehensive system dashboard data."""
        return {
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "workflows": self.get_workflow_status(),
            "agent_performance": {
                "monitor": self.monitor_agent.get_performance_summary(),
                "analyzer": self.analyzer_agent.get_performance_summary(),
                "executor": self.executor_agent.get_performance_summary()
            },
            "recent_savings": self.memory.get_history("total_savings", limit=7),
            "pending_approvals": self.executor_agent.get_pending_approvals(),
            "system_health": "healthy"  # Can be enhanced with real health metrics
        }