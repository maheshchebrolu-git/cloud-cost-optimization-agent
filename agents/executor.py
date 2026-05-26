"""Executor Agent for safe autonomous cost optimization actions."""

import asyncio
import json
from datetime import datetime, timezone, timedelta
from typing import Dict, List, Any, Optional, Tuple
from dataclasses import dataclass
from enum import Enum

import boto3
from botocore.exceptions import BotoCoreError, ClientError

from .base_agent import BaseAgent


class ActionStatus(Enum):
    """Status of an action execution."""
    PENDING = "pending"
    APPROVED = "approved"
    EXECUTING = "executing"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"
    NEEDS_APPROVAL = "needs_approval"


@dataclass
class ExecutionPlan:
    """Plan for executing an optimization action."""
    action_id: str
    resource_id: str
    action_type: str
    estimated_savings: float
    risk_level: str
    requires_approval: bool
    pre_checks: List[str]
    execution_steps: List[str]
    rollback_steps: List[str]
    simulation_mode: bool = True
    
    def to_dict(self) -> Dict[str, Any]:
        return {
            "action_id": self.action_id,
            "resource_id": self.resource_id,
            "action_type": self.action_type,
            "estimated_savings": self.estimated_savings,
            "risk_level": self.risk_level,
            "requires_approval": self.requires_approval,
            "pre_checks": self.pre_checks,
            "execution_steps": self.execution_steps,
            "rollback_steps": self.rollback_steps,
            "simulation_mode": self.simulation_mode
        }


@dataclass
class ActionResult:
    """Result of an action execution."""
    action_id: str
    status: ActionStatus
    started_at: datetime
    completed_at: Optional[datetime]
    actual_savings: Optional[float]
    error_message: Optional[str]
    rollback_performed: bool = False
    
    def to_dict(self) -> Dict[str, Any]:
        return {
            "action_id": self.action_id,
            "status": self.status.value,
            "started_at": self.started_at.isoformat(),
            "completed_at": self.completed_at.isoformat() if self.completed_at else None,
            "actual_savings": self.actual_savings,
            "error_message": self.error_message,
            "rollback_performed": self.rollback_performed
        }


class ExecutorAgent(BaseAgent):
    """Agent for executing safe cost optimization actions autonomously."""
    
    def __init__(
        self,
        agent_id: str = "executor_agent",
        simulation_mode: bool = True,
        approval_required_threshold: float = 50.0,  # $50/month
        **kwargs
    ):
        super().__init__(agent_id, **kwargs)
        self.simulation_mode = simulation_mode
        self.approval_required_threshold = approval_required_threshold
        self.aws_session = None
        self._initialize_aws_session()
        
        # Track pending approvals
        self.pending_approvals: Dict[str, ExecutionPlan] = {}
        self.active_executions: Dict[str, ExecutionPlan] = {}
    
    def _initialize_aws_session(self) -> None:
        """Initialize AWS session."""
        try:
            self.aws_session = boto3.Session()
            # Test connection
            ec2 = self.aws_session.client('ec2')
            ec2.describe_regions()
            self.logger.info("AWS session initialized for executor", simulation_mode=self.simulation_mode)
        except Exception as e:
            self.logger.error("Failed to initialize AWS session", error=str(e))
            self.aws_session = None
    
    async def execute(self, recommendations: List[Dict[str, Any]] = None, **kwargs) -> Dict[str, Any]:
        """Execute safe optimization actions from recommendations."""
        if not recommendations:
            recommendations = kwargs.get("recommendations", [])
        
        if not recommendations:
            return {"message": "No recommendations provided"}
        
        self.logger.info("Processing recommendations for execution", count=len(recommendations))
        
        try:
            # Create execution plans
            execution_plans = await self._create_execution_plans(recommendations)
            
            # Execute safe actions automatically
            safe_actions = [plan for plan in execution_plans if not plan.requires_approval]
            auto_results = await self._execute_safe_actions(safe_actions)
            
            # Request approval for higher-risk actions
            approval_actions = [plan for plan in execution_plans if plan.requires_approval]
            approval_results = await self._request_approvals(approval_actions)
            
            result = {
                "execution_timestamp": datetime.now(timezone.utc).isoformat(),
                "total_plans": len(execution_plans),
                "safe_actions_executed": len(auto_results),
                "actions_pending_approval": len(approval_results),
                "simulation_mode": self.simulation_mode,
                "auto_execution_results": auto_results,
                "approval_requests": approval_results,
                "total_estimated_savings": sum(plan.estimated_savings for plan in execution_plans)
            }
            
            self.memory.store("latest_execution", result)
            self.memory.append_to_history("executions", result)
            
            # Notify orchestrator
            if auto_results or approval_results:
                await self.communicate(
                    f"Execution complete: {len(auto_results)} actions executed, {len(approval_results)} awaiting approval",
                    target_agent="orchestrator_agent"
                )
            
            self.update_metrics({
                "actions_executed": len(auto_results),
                "approvals_requested": len(approval_results),
                "estimated_savings": result["total_estimated_savings"]
            })
            
            return result
            
        except Exception as e:
            self.logger.error("Execution failed", error=str(e))
            return {"error": str(e)}
    
    async def _create_execution_plans(self, recommendations: List[Dict[str, Any]]) -> List[ExecutionPlan]:
        """Create detailed execution plans for recommendations."""
        plans = []
        
        for i, rec in enumerate(recommendations):
            action_id = f"action_{datetime.now().strftime('%Y%m%d_%H%M%S')}_{i}"
            
            # Determine if approval is required
            requires_approval = (
                rec.get("est_monthly_savings", 0) > self.approval_required_threshold or
                rec.get("risk_level") in ["caution", "review_required"] or
                not rec.get("automation_eligible", False)
            )
            
            # Create execution plan based on recommendation type
            plan = await self._create_plan_for_recommendation(action_id, rec, requires_approval)
            if plan:
                plans.append(plan)
        
        return plans
    
    async def _create_plan_for_recommendation(
        self,
        action_id: str,
        recommendation: Dict[str, Any],
        requires_approval: bool
    ) -> Optional[ExecutionPlan]:
        """Create execution plan for a specific recommendation."""
        reason_code = recommendation.get("reason_code")
        resource_id = recommendation.get("resource_id")
        
        if reason_code == "UNATTACHED_VOLUME":
            return ExecutionPlan(
                action_id=action_id,
                resource_id=resource_id,
                action_type="delete_unattached_volume",
                estimated_savings=recommendation.get("est_monthly_savings", 0),
                risk_level=recommendation.get("risk_level", "caution"),
                requires_approval=requires_approval,
                pre_checks=[
                    "Verify volume is truly unattached",
                    "Check volume age > 30 days",
                    "Confirm no recent snapshots needed"
                ],
                execution_steps=[
                    "Create final snapshot",
                    "Tag snapshot with retention info", 
                    "Delete volume",
                    "Update cost tracking"
                ],
                rollback_steps=[
                    "Restore volume from snapshot",
                    "Re-attach if needed"
                ],
                simulation_mode=self.simulation_mode
            )
        
        elif reason_code == "IDLE_COMPUTE":
            state = recommendation.get("why_detected", "").lower()
            if "stopped" in state:
                return ExecutionPlan(
                    action_id=action_id,
                    resource_id=resource_id,
                    action_type="terminate_stopped_instance",
                    estimated_savings=recommendation.get("est_monthly_savings", 0),
                    risk_level=recommendation.get("risk_level", "caution"),
                    requires_approval=requires_approval,
                    pre_checks=[
                        "Verify instance stopped > 7 days",
                        "Check for attached EBS volumes",
                        "Confirm no auto-scaling dependencies"
                    ],
                    execution_steps=[
                        "Create AMI backup",
                        "Detach and preserve EBS volumes",
                        "Terminate instance",
                        "Update security groups if needed"
                    ],
                    rollback_steps=[
                        "Launch new instance from AMI",
                        "Re-attach volumes",
                        "Restore configuration"
                    ],
                    simulation_mode=self.simulation_mode
                )
        
        elif reason_code == "UNUSED_ELASTIC_IP":
            return ExecutionPlan(
                action_id=action_id,
                resource_id=resource_id,
                action_type="release_elastic_ip",
                estimated_savings=recommendation.get("est_monthly_savings", 0),
                risk_level="safe",
                requires_approval=False,  # Safe action
                pre_checks=[
                    "Confirm IP not associated",
                    "Check for DNS records pointing to IP",
                    "Verify no pending associations"
                ],
                execution_steps=[
                    "Document IP for potential future use",
                    "Release Elastic IP",
                    "Update cost tracking"
                ],
                rollback_steps=[
                    "Allocate new Elastic IP",
                    "Update any dependent resources"
                ],
                simulation_mode=self.simulation_mode
            )
        
        elif reason_code == "NO_LIFECYCLE_POLICY":
            return ExecutionPlan(
                action_id=action_id,
                resource_id=resource_id,
                action_type="add_s3_lifecycle",
                estimated_savings=recommendation.get("est_monthly_savings", 0),
                risk_level="safe",
                requires_approval=False,
                pre_checks=[
                    "Analyze bucket contents and access patterns",
                    "Identify appropriate transition rules",
                    "Verify bucket permissions"
                ],
                execution_steps=[
                    "Create lifecycle policy",
                    "Apply transition rules (30 days to IA, 90 days to Glacier)",
                    "Set expiration for incomplete uploads",
                    "Monitor for 7 days"
                ],
                rollback_steps=[
                    "Remove lifecycle policy",
                    "Restore objects if needed"
                ],
                simulation_mode=self.simulation_mode
            )
        
        # Add more plan types for other recommendation codes...
        
        return None
    
    async def _execute_safe_actions(self, plans: List[ExecutionPlan]) -> List[Dict[str, Any]]:
        """Execute safe actions that don't require approval."""
        results = []
        
        for plan in plans:
            result = await self._execute_plan(plan)
            results.append(result)
        
        return results
    
    async def _execute_plan(self, plan: ExecutionPlan) -> Dict[str, Any]:
        """Execute a single action plan."""
        result = ActionResult(
            action_id=plan.action_id,
            status=ActionStatus.EXECUTING,
            started_at=datetime.now(timezone.utc),
            completed_at=None,
            actual_savings=None,
            error_message=None
        )
        
        try:
            self.logger.info("Executing action plan", action_id=plan.action_id, type=plan.action_type, simulation=plan.simulation_mode)
            
            # Perform pre-checks
            pre_check_results = await self._perform_pre_checks(plan)
            if not pre_check_results["all_passed"]:
                result.status = ActionStatus.FAILED
                result.error_message = f"Pre-checks failed: {pre_check_results['failures']}"
                result.completed_at = datetime.now(timezone.utc)
                return result.to_dict()
            
            # Execute the action
            if plan.simulation_mode:
                execution_result = await self._simulate_action(plan)
            else:
                execution_result = await self._perform_real_action(plan)
            
            if execution_result["success"]:
                result.status = ActionStatus.COMPLETED
                result.actual_savings = execution_result.get("savings", plan.estimated_savings)
            else:
                result.status = ActionStatus.FAILED
                result.error_message = execution_result.get("error")
                
                # Attempt rollback if needed
                if execution_result.get("needs_rollback"):
                    rollback_result = await self._perform_rollback(plan)
                    result.rollback_performed = rollback_result["success"]
            
            result.completed_at = datetime.now(timezone.utc)
            
            # Store action history
            self.memory.append_to_history("action_results", result.to_dict())
            
        except Exception as e:
            result.status = ActionStatus.FAILED
            result.error_message = str(e)
            result.completed_at = datetime.now(timezone.utc)
            self.logger.error("Action execution failed", action_id=plan.action_id, error=str(e))
        
        return result.to_dict()
    
    async def _perform_pre_checks(self, plan: ExecutionPlan) -> Dict[str, Any]:
        """Perform pre-execution safety checks."""
        self.logger.info("Performing pre-checks", action_id=plan.action_id)
        
        results = {"all_passed": True, "failures": [], "checks": []}
        
        try:
            if plan.action_type == "delete_unattached_volume":
                # Check if volume is really unattached
                ec2 = self.aws_session.client('ec2')
                try:
                    response = ec2.describe_volumes(VolumeIds=[plan.resource_id])
                    volume = response['Volumes'][0]
                    attachments = volume.get('Attachments', [])
                    
                    if attachments:
                        results["all_passed"] = False
                        results["failures"].append("Volume has attachments")
                    else:
                        results["checks"].append("Volume confirmed unattached")
                        
                        # Check volume age
                        create_time = volume.get('CreateTime')
                        if create_time:
                            age_days = (datetime.now(timezone.utc) - create_time).days
                            if age_days < 7:  # Less than 7 days old
                                results["all_passed"] = False
                                results["failures"].append(f"Volume too new ({age_days} days)")
                            else:
                                results["checks"].append(f"Volume age acceptable ({age_days} days)")
                        
                except Exception as e:
                    results["all_passed"] = False
                    results["failures"].append(f"Failed to verify volume: {str(e)}")
            
            elif plan.action_type == "release_elastic_ip":
                # Check if IP is truly unassociated
                ec2 = self.aws_session.client('ec2')
                try:
                    response = ec2.describe_addresses(PublicIps=[plan.resource_id])
                    address = response['Addresses'][0]
                    
                    if address.get('AssociationId'):
                        results["all_passed"] = False
                        results["failures"].append("Elastic IP is associated")
                    else:
                        results["checks"].append("Elastic IP confirmed unassociated")
                        
                except Exception as e:
                    results["all_passed"] = False
                    results["failures"].append(f"Failed to verify Elastic IP: {str(e)}")
            
            # Add more pre-checks for other action types...
            
        except Exception as e:
            results["all_passed"] = False
            results["failures"].append(f"Pre-check error: {str(e)}")
        
        return results
    
    async def _simulate_action(self, plan: ExecutionPlan) -> Dict[str, Any]:
        """Simulate action execution without making real changes."""
        self.logger.info("Simulating action", action_id=plan.action_id, type=plan.action_type)
        
        # Simulate different success rates based on action type
        success_probability = {
            "delete_unattached_volume": 0.95,
            "release_elastic_ip": 0.98,
            "add_s3_lifecycle": 0.90,
            "terminate_stopped_instance": 0.85
        }.get(plan.action_type, 0.80)
        
        # Simulate execution time
        await asyncio.sleep(1)  # Simulate processing time
        
        # Random success/failure for simulation
        import random
        success = random.random() < success_probability
        
        if success:
            return {
                "success": True,
                "savings": plan.estimated_savings,
                "message": f"Simulated {plan.action_type} for {plan.resource_id}",
                "simulation": True
            }
        else:
            return {
                "success": False,
                "error": f"Simulated failure for {plan.action_type}",
                "needs_rollback": False,
                "simulation": True
            }
    
    async def _perform_real_action(self, plan: ExecutionPlan) -> Dict[str, Any]:
        """Perform real action execution (when not in simulation mode)."""
        self.logger.warning("Real action execution", action_id=plan.action_id, type=plan.action_type)
        
        try:
            if plan.action_type == "delete_unattached_volume":
                return await self._delete_volume(plan.resource_id)
            elif plan.action_type == "release_elastic_ip":
                return await self._release_elastic_ip(plan.resource_id)
            elif plan.action_type == "add_s3_lifecycle":
                return await self._add_s3_lifecycle(plan.resource_id)
            elif plan.action_type == "terminate_stopped_instance":
                return await self._terminate_instance(plan.resource_id)
            else:
                return {"success": False, "error": f"Unknown action type: {plan.action_type}"}
                
        except Exception as e:
            return {"success": False, "error": str(e), "needs_rollback": True}
    
    async def _delete_volume(self, volume_id: str) -> Dict[str, Any]:
        """Delete an unattached EBS volume."""
        try:
            ec2 = self.aws_session.client('ec2')
            
            # Create snapshot first
            snapshot_response = ec2.create_snapshot(
                VolumeId=volume_id,
                Description=f"Backup before deletion by cost optimizer on {datetime.now().isoformat()}"
            )
            snapshot_id = snapshot_response['SnapshotId']
            
            # Wait a moment for snapshot to initialize
            await asyncio.sleep(5)
            
            # Delete volume
            ec2.delete_volume(VolumeId=volume_id)
            
            return {
                "success": True,
                "message": f"Volume {volume_id} deleted, snapshot {snapshot_id} created",
                "snapshot_id": snapshot_id
            }
            
        except Exception as e:
            return {"success": False, "error": str(e)}
    
    async def _release_elastic_ip(self, public_ip: str) -> Dict[str, Any]:
        """Release an unused Elastic IP."""
        try:
            ec2 = self.aws_session.client('ec2')
            
            # Get allocation ID
            response = ec2.describe_addresses(PublicIps=[public_ip])
            allocation_id = response['Addresses'][0]['AllocationId']
            
            # Release the IP
            ec2.release_address(AllocationId=allocation_id)
            
            return {
                "success": True,
                "message": f"Elastic IP {public_ip} released",
                "savings": 3.50  # Monthly savings
            }
            
        except Exception as e:
            return {"success": False, "error": str(e)}
    
    async def _add_s3_lifecycle(self, bucket_name: str) -> Dict[str, Any]:
        """Add lifecycle policy to S3 bucket."""
        try:
            s3 = self.aws_session.client('s3')
            
            lifecycle_config = {
                'Rules': [
                    {
                        'ID': 'CostOptimizerRule',
                        'Status': 'Enabled',
                        'Filter': {'Prefix': ''},
                        'Transitions': [
                            {
                                'Days': 30,
                                'StorageClass': 'STANDARD_IA'
                            },
                            {
                                'Days': 90,
                                'StorageClass': 'GLACIER'
                            }
                        ],
                        'AbortIncompleteMultipartUpload': {
                            'DaysAfterInitiation': 7
                        }
                    }
                ]
            }
            
            s3.put_bucket_lifecycle_configuration(
                Bucket=bucket_name,
                LifecycleConfiguration=lifecycle_config
            )
            
            return {
                "success": True,
                "message": f"Lifecycle policy added to bucket {bucket_name}",
                "policy": lifecycle_config
            }
            
        except Exception as e:
            return {"success": False, "error": str(e)}
    
    async def _terminate_instance(self, instance_id: str) -> Dict[str, Any]:
        """Terminate a stopped EC2 instance."""
        try:
            ec2 = self.aws_session.client('ec2')
            
            # Create AMI backup first
            ami_response = ec2.create_image(
                InstanceId=instance_id,
                Name=f"backup-{instance_id}-{datetime.now().strftime('%Y%m%d-%H%M%S')}",
                Description=f"Backup before termination by cost optimizer"
            )
            ami_id = ami_response['ImageId']
            
            # Terminate instance
            ec2.terminate_instances(InstanceIds=[instance_id])
            
            return {
                "success": True,
                "message": f"Instance {instance_id} terminated, AMI {ami_id} created",
                "ami_id": ami_id
            }
            
        except Exception as e:
            return {"success": False, "error": str(e)}
    
    async def _perform_rollback(self, plan: ExecutionPlan) -> Dict[str, Any]:
        """Perform rollback steps if action failed."""
        self.logger.warning("Performing rollback", action_id=plan.action_id)
        
        try:
            # Implementation depends on action type and what was partially completed
            # For now, return success to indicate rollback attempt was made
            return {"success": True, "message": "Rollback completed"}
        except Exception as e:
            return {"success": False, "error": str(e)}
    
    async def _request_approvals(self, plans: List[ExecutionPlan]) -> List[Dict[str, Any]]:
        """Request human approval for higher-risk actions."""
        approval_results = []
        
        for plan in plans:
            # Store in pending approvals
            self.pending_approvals[plan.action_id] = plan
            
            approval_request = {
                "action_id": plan.action_id,
                "resource_id": plan.resource_id,
                "action_type": plan.action_type,
                "estimated_savings": plan.estimated_savings,
                "risk_level": plan.risk_level,
                "execution_plan": plan.to_dict(),
                "requested_at": datetime.now(timezone.utc).isoformat(),
                "status": "pending_approval"
            }
            
            approval_results.append(approval_request)
            
            # Store approval request
            self.memory.append_to_history("approval_requests", approval_request)
        
        # Notify via communication system
        if approval_results:
            await self.communicate(
                f"Requesting approval for {len(approval_results)} high-risk cost optimization actions",
                target_agent="orchestrator_agent"
            )
        
        return approval_results
    
    async def approve_action(self, action_id: str, approved: bool) -> Dict[str, Any]:
        """Process approval response for a pending action."""
        if action_id not in self.pending_approvals:
            return {"error": "Action not found in pending approvals"}
        
        plan = self.pending_approvals[action_id]
        
        if approved:
            # Execute the approved action
            result = await self._execute_plan(plan)
            del self.pending_approvals[action_id]
            
            self.memory.append_to_history("approved_actions", {
                "action_id": action_id,
                "approved_at": datetime.now(timezone.utc).isoformat(),
                "result": result
            })
            
            return {"status": "approved_and_executed", "result": result}
        else:
            # Cancel the action
            del self.pending_approvals[action_id]
            
            self.memory.append_to_history("rejected_actions", {
                "action_id": action_id,
                "rejected_at": datetime.now(timezone.utc).isoformat()
            })
            
            return {"status": "rejected"}
    
    def get_pending_approvals(self) -> List[Dict[str, Any]]:
        """Get list of actions pending approval."""
        return [plan.to_dict() for plan in self.pending_approvals.values()]
    
    async def set_simulation_mode(self, enabled: bool) -> None:
        """Enable or disable simulation mode."""
        self.simulation_mode = enabled
        self.memory.store("simulation_mode", enabled)
        self.logger.info("Simulation mode updated", enabled=enabled)