"""Analyzer agent for AWS cost optimization recommendations."""

import json
from datetime import datetime, timezone, timedelta
from typing import Dict, List, Any, Optional
from dataclasses import dataclass

import boto3
from botocore.exceptions import BotoCoreError, ClientError

from .base_agent import BaseAgent


@dataclass
class OptimizationRecommendation:
    """Enhanced optimization recommendation with confidence scoring."""
    resource_id: str
    service: str
    reason_code: str
    why_detected: str
    suggested_action: str
    est_monthly_savings: float
    confidence_score: float
    priority: str  # "high", "medium", "low"
    risk_level: str  # "safe", "caution", "review_required"
    automation_eligible: bool
    
    def to_dict(self) -> Dict[str, Any]:
        return {
            "resource_id": self.resource_id,
            "service": self.service,
            "reason_code": self.reason_code,
            "why_detected": self.why_detected,
            "suggested_action": self.suggested_action,
            "est_monthly_savings": round(self.est_monthly_savings, 2),
            "confidence_score": round(self.confidence_score, 2),
            "priority": self.priority,
            "risk_level": self.risk_level,
            "automation_eligible": self.automation_eligible
        }


class AnalyzerAgent(BaseAgent):
    """Intelligent cost optimization analyzer with enhanced reasoning capabilities."""
    
    def __init__(
        self,
        agent_id: str = "analyzer_agent",
        **kwargs
    ):
        super().__init__(agent_id, **kwargs)
        self.aws_session = None
        self._initialize_aws_session()
        
        # Pricing constants (should be updated periodically)
        self.volume_monthly_rates = {
            "gp3": 0.08, "gp2": 0.10, "io1": 0.125, "io2": 0.125,
            "st1": 0.045, "sc1": 0.025, "standard": 0.10
        }
        
        self.instance_monthly_rates = {
            "t3.micro": 7.5, "t3.small": 15.0, "t3.medium": 31.0, "t3.large": 62.0,
            "t2.micro": 8.0, "t2.small": 16.0, "m5.large": 70.0, "m5.xlarge": 140.0,
            "c5.large": 68.0, "c5.xlarge": 136.0, "r5.large": 100.0
        }
        
        self.rds_monthly_rates = {
            "db.t3.micro": 18.0, "db.t3.small": 36.0, "db.t3.medium": 72.0,
            "db.t3.large": 144.0, "db.m5.large": 250.0, "db.r5.large": 300.0
        }
    
    def _initialize_aws_session(self) -> None:
        """Initialize AWS session."""
        try:
            self.aws_session = boto3.Session()
            # Test connection
            ec2 = self.aws_session.client('ec2')
            ec2.describe_regions()
            self.logger.info("AWS session initialized for analyzer")
        except Exception as e:
            self.logger.error("Failed to initialize AWS session", error=str(e))
            self.aws_session = None
    
    async def execute(self, **kwargs) -> Dict[str, Any]:
        """Execute comprehensive cost analysis."""
        if not self.aws_session:
            return {"error": "AWS session not initialized"}
        
        self.logger.info("Starting cost optimization analysis")
        
        try:
            # Get current monitoring data if available
            monitor_data = kwargs.get("monitor_data") or self.memory.retrieve("latest_metrics")
            
            # Perform detailed analysis
            recommendations = await self._analyze_all_resources(monitor_data)
            
            analysis_insights = await self._generate_insights(recommendations, monitor_data)
            
            # Store results
            result = {
                "analysis_timestamp": datetime.now(timezone.utc).isoformat(),
                "total_recommendations": len(recommendations),
                "total_potential_savings": sum(r.est_monthly_savings for r in recommendations),
                "high_priority_count": len([r for r in recommendations if r.priority == "high"]),
                "automation_eligible_count": len([r for r in recommendations if r.automation_eligible]),
                "recommendations": [r.to_dict() for r in recommendations],
                "insights": analysis_insights,
                "confidence_distribution": self._calculate_confidence_distribution(recommendations)
            }
            
            self.memory.store("latest_analysis", result)
            self.memory.append_to_history("analyses", result)
            
            # Notify orchestrator of significant findings
            if result["total_potential_savings"] > 100:  # $100+ potential savings
                await self.communicate(
                    f"Analysis complete: ${result['total_potential_savings']:.2f} potential monthly savings identified",
                    target_agent="orchestrator_agent"
                )
            
            self.update_metrics({
                "recommendations_generated": len(recommendations),
                "potential_savings": result["total_potential_savings"],
                "high_priority_items": result["high_priority_count"]
            })
            
            return result
            
        except Exception as e:
            self.logger.error("Analysis failed", error=str(e))
            return {"error": str(e)}
    
    async def _analyze_all_resources(self, monitor_data: Optional[Dict] = None) -> List[OptimizationRecommendation]:
        """Perform comprehensive analysis of all AWS resources."""
        recommendations = []
        
        try:
            # Analyze unattached EBS volumes
            recommendations.extend(await self._analyze_unattached_volumes())
            
            # Analyze idle EC2 instances
            recommendations.extend(await self._analyze_idle_instances())
            
            # Analyze stale snapshots
            recommendations.extend(await self._analyze_stale_snapshots())
            
            # Analyze idle load balancers
            recommendations.extend(await self._analyze_idle_load_balancers())
            
            # Analyze overprovisioned RDS
            recommendations.extend(await self._analyze_overprovisioned_databases())
            
            # Analyze S3 without lifecycle
            recommendations.extend(await self._analyze_s3_lifecycle())
            
            # Analyze unused Elastic IPs
            recommendations.extend(await self._analyze_unused_elastic_ips())
            
            enhanced_recommendations = await self._enhance_recommendations_with_reasoning(recommendations, monitor_data)
            
            return enhanced_recommendations
            
        except Exception as e:
            self.logger.error("Resource analysis failed", error=str(e))
            return []
    
    async def _analyze_unattached_volumes(self) -> List[OptimizationRecommendation]:
        """Analyze unattached EBS volumes."""
        recommendations = []
        
        try:
            ec2 = self.aws_session.client('ec2')
            paginator = ec2.get_paginator('describe_volumes')
            
            for page in paginator.paginate():
                for volume in page.get('Volumes', []):
                    attachments = volume.get('Attachments', [])
                    if attachments:
                        continue
                    
                    volume_id = volume.get('VolumeId', '<unknown>')
                    size_gib = volume.get('Size', 0)
                    volume_type = str(volume.get('VolumeType', 'unknown')).lower()
                    rate = self.volume_monthly_rates.get(volume_type, 0.10)
                    est_savings = max(size_gib * rate, 5.0)
                    
                    # Determine confidence and risk based on volume age and type
                    create_time = volume.get('CreateTime')
                    volume_age_days = 0
                    if create_time:
                        volume_age_days = (datetime.now(timezone.utc) - create_time).days
                    
                    confidence = 0.9 if volume_age_days > 7 else 0.7
                    risk_level = "safe" if volume_age_days > 30 else "caution"
                    automation_eligible = volume_age_days > 30 and size_gib < 100
                    
                    recommendations.append(OptimizationRecommendation(
                        resource_id=volume_id,
                        service="Amazon EBS",
                        reason_code="UNATTACHED_VOLUME",
                        why_detected=f"Volume of type {volume_type} unattached for {volume_age_days} days (size {size_gib} GiB)",
                        suggested_action="Create snapshot then delete volume if no longer needed",
                        est_monthly_savings=est_savings,
                        confidence_score=confidence,
                        priority="high" if est_savings > 20 else "medium",
                        risk_level=risk_level,
                        automation_eligible=automation_eligible
                    ))
        
        except Exception as e:
            self.logger.error("Failed to analyze unattached volumes", error=str(e))
        
        return recommendations
    
    async def _analyze_idle_instances(self) -> List[OptimizationRecommendation]:
        """Analyze idle EC2 instances."""
        recommendations = []
        
        try:
            ec2 = self.aws_session.client('ec2')
            cloudwatch = self.aws_session.client('cloudwatch')
            
            paginator = ec2.get_paginator('describe_instances')
            for page in paginator.paginate():
                for reservation in page.get('Reservations', []):
                    for instance in reservation.get('Instances', []):
                        instance_id = instance.get('InstanceId', '<unknown>')
                        state = instance.get('State', {}).get('Name', 'unknown')
                        instance_type = instance.get('InstanceType', 'unknown')
                        
                        # Get CPU utilization
                        avg_cpu = await self._get_cloudwatch_average(
                            cloudwatch, 'AWS/EC2', 'CPUUtilization',
                            {'InstanceId': instance_id}, hours=168  # 7 days
                        )
                        
                        is_idle = False
                        why_detected = ""
                        confidence = 0.5
                        
                        if state in {'stopped', 'stopping'}:
                            is_idle = True
                            why_detected = f"Instance state is {state}"
                            confidence = 0.95
                        elif avg_cpu is not None and avg_cpu < 10.0:
                            is_idle = True
                            why_detected = f"Average CPU {avg_cpu:.1f}% over last 7 days"
                            confidence = 0.8 if avg_cpu < 5.0 else 0.6
                        elif avg_cpu is None:
                            is_idle = True
                            why_detected = "No CPU metrics available; potentially idle"
                            confidence = 0.4
                        
                        if is_idle:
                            rate = self.instance_monthly_rates.get(instance_type, 50.0)
                            
                            recommendations.append(OptimizationRecommendation(
                                resource_id=instance_id,
                                service="Amazon EC2",
                                reason_code="IDLE_COMPUTE",
                                why_detected=why_detected,
                                suggested_action="Stop instance or rightsize to smaller type",
                                est_monthly_savings=rate,
                                confidence_score=confidence,
                                priority="high" if confidence > 0.8 else "medium",
                                risk_level="caution" if state == "running" else "safe",
                                automation_eligible=state in {'stopped', 'stopping'}
                            ))
        
        except Exception as e:
            self.logger.error("Failed to analyze idle instances", error=str(e))
        
        return recommendations
    
    async def _analyze_stale_snapshots(self) -> List[OptimizationRecommendation]:
        """Analyze stale EBS snapshots."""
        recommendations = []
        
        try:
            ec2 = self.aws_session.client('ec2')
            paginator = ec2.get_paginator('describe_snapshots')
            
            for page in paginator.paginate(OwnerIds=['self']):
                for snapshot in page.get('Snapshots', []):
                    if snapshot.get('State') != 'completed':
                        continue
                    
                    start_time = snapshot.get('StartTime')
                    if not isinstance(start_time, datetime):
                        continue
                    
                    age_days = (datetime.now(timezone.utc) - start_time).days
                    if age_days <= 30:
                        continue
                    
                    snap_id = snapshot.get('SnapshotId', '<unknown>')
                    size_gib = snapshot.get('VolumeSize', 0)
                    est_savings = max(size_gib * 0.05, 2.0)  # $0.05 per GB-month
                    
                    confidence = min(0.3 + (age_days / 365) * 0.6, 0.9)  # Higher confidence for older snapshots
                    priority = "high" if age_days > 365 else "medium" if age_days > 180 else "low"
                    
                    recommendations.append(OptimizationRecommendation(
                        resource_id=snap_id,
                        service="Amazon EBS Snapshots",
                        reason_code="STALE_SNAPSHOT",
                        why_detected=f"Snapshot age is {age_days} days (size {size_gib} GiB)",
                        suggested_action="Review retention policy and delete if no longer needed",
                        est_monthly_savings=est_savings,
                        confidence_score=confidence,
                        priority=priority,
                        risk_level="review_required",
                        automation_eligible=age_days > 730  # 2+ years old
                    ))
        
        except Exception as e:
            self.logger.error("Failed to analyze stale snapshots", error=str(e))
        
        return recommendations
    
    async def _analyze_idle_load_balancers(self) -> List[OptimizationRecommendation]:
        """Analyze idle load balancers."""
        recommendations = []
        
        try:
            # ALB/NLB analysis
            elbv2 = self.aws_session.client('elbv2')
            cloudwatch = self.aws_session.client('cloudwatch')
            
            paginator = elbv2.get_paginator('describe_load_balancers')
            for page in paginator.paginate():
                for lb in page.get('LoadBalancers', []):
                    lb_arn = lb.get('LoadBalancerArn')
                    lb_name = lb.get('LoadBalancerName', '<unknown>')
                    lb_type = lb.get('Type', 'application')
                    
                    # Get request count metrics
                    metric_dim = {'LoadBalancer': lb_arn.split('loadbalancer/')[-1]}
                    avg_requests = await self._get_cloudwatch_average(
                        cloudwatch, 'AWS/ApplicationELB', 'RequestCount', metric_dim
                    )
                    
                    if avg_requests is None or avg_requests < 1000:
                        est_savings = 18.0  # Base ALB cost
                        confidence = 0.8 if avg_requests is not None else 0.5
                        
                        recommendations.append(OptimizationRecommendation(
                            resource_id=lb_name,
                            service=f"AWS {lb_type.title()} Load Balancer",
                            reason_code="IDLE_LOAD_BALANCER",
                            why_detected="<1k requests in last 7 days" if avg_requests else "No metrics found",
                            suggested_action="Remove load balancer or consolidate listeners",
                            est_monthly_savings=est_savings,
                            confidence_score=confidence,
                            priority="medium",
                            risk_level="caution",
                            automation_eligible=False
                        ))
        
        except Exception as e:
            self.logger.error("Failed to analyze load balancers", error=str(e))
        
        return recommendations
    
    async def _analyze_overprovisioned_databases(self) -> List[OptimizationRecommendation]:
        """Analyze overprovisioned RDS instances."""
        recommendations = []
        
        try:
            rds = self.aws_session.client('rds')
            cloudwatch = self.aws_session.client('cloudwatch')
            
            paginator = rds.get_paginator('describe_db_instances')
            for page in paginator.paginate():
                for db in page.get('DBInstances', []):
                    db_id = db.get('DBInstanceIdentifier', '<unknown>')
                    instance_class = db.get('DBInstanceClass', 'unknown')
                    
                    if 'serverless' in instance_class:
                        continue
                    
                    # Get CPU utilization
                    avg_cpu = await self._get_cloudwatch_average(
                        cloudwatch, 'AWS/RDS', 'CPUUtilization',
                        {'DBInstanceIdentifier': db_id}
                    )
                    
                    if avg_cpu is not None and avg_cpu < 20.0:
                        rate = self.rds_monthly_rates.get(instance_class, 200.0)
                        est_savings = rate * 0.4  # Assume 40% savings from downsizing
                        
                        confidence = 0.7 if avg_cpu < 10.0 else 0.5
                        
                        recommendations.append(OptimizationRecommendation(
                            resource_id=db_id,
                            service="Amazon RDS",
                            reason_code="OVERPROVISIONED_DB",
                            why_detected=f"Average CPU {avg_cpu:.1f}% < 20%",
                            suggested_action="Downsize instance class or consider Aurora Serverless",
                            est_monthly_savings=est_savings,
                            confidence_score=confidence,
                            priority="medium",
                            risk_level="caution",
                            automation_eligible=False
                        ))
        
        except Exception as e:
            self.logger.error("Failed to analyze RDS instances", error=str(e))
        
        return recommendations
    
    async def _analyze_s3_lifecycle(self) -> List[OptimizationRecommendation]:
        """Analyze S3 buckets without lifecycle policies."""
        recommendations = []
        
        try:
            s3 = self.aws_session.client('s3', region_name='us-east-1')
            buckets = s3.list_buckets().get('Buckets', [])
            
            for bucket in buckets:
                bucket_name = bucket.get('Name')
                if not bucket_name:
                    continue
                
                # Check lifecycle configuration
                has_lifecycle = True
                try:
                    s3.get_bucket_lifecycle_configuration(Bucket=bucket_name)
                except Exception:
                    has_lifecycle = False
                
                if not has_lifecycle:
                    # Estimate bucket size (simplified)
                    est_size_gb = 100  # Default estimate
                    est_savings = max(est_size_gb * 0.023 * 0.3, 5.0)  # 30% savings estimate
                    
                    recommendations.append(OptimizationRecommendation(
                        resource_id=bucket_name,
                        service="Amazon S3",
                        reason_code="NO_LIFECYCLE_POLICY",
                        why_detected="Bucket lacks lifecycle management policy",
                        suggested_action="Implement lifecycle rules for cold data transition",
                        est_monthly_savings=est_savings,
                        confidence_score=0.6,
                        priority="medium",
                        risk_level="safe",
                        automation_eligible=True
                    ))
        
        except Exception as e:
            self.logger.error("Failed to analyze S3 buckets", error=str(e))
        
        return recommendations
    
    async def _analyze_unused_elastic_ips(self) -> List[OptimizationRecommendation]:
        """Analyze unused Elastic IP addresses."""
        recommendations = []
        
        try:
            ec2 = self.aws_session.client('ec2')
            addresses = ec2.describe_addresses().get('Addresses', [])
            
            for address in addresses:
                if address.get('AssociationId'):
                    continue  # IP is in use
                
                public_ip = address.get('PublicIp', '<unknown>')
                
                recommendations.append(OptimizationRecommendation(
                    resource_id=public_ip,
                    service="Amazon EC2",
                    reason_code="UNUSED_ELASTIC_IP",
                    why_detected="Elastic IP allocated but not associated",
                    suggested_action="Release IP or attach to active resource",
                    est_monthly_savings=3.50,
                    confidence_score=0.95,
                    priority="medium",
                    risk_level="safe",
                    automation_eligible=True
                ))
        
        except Exception as e:
            self.logger.error("Failed to analyze Elastic IPs", error=str(e))
        
        return recommendations
    
    async def _get_cloudwatch_average(
        self,
        cloudwatch_client,
        namespace: str,
        metric_name: str,
        dimensions: Dict[str, str],
        hours: int = 168
    ) -> Optional[float]:
        """Get CloudWatch metric average."""
        try:
            end_time = datetime.now(timezone.utc)
            start_time = end_time - timedelta(hours=hours)
            
            response = cloudwatch_client.get_metric_statistics(
                Namespace=namespace,
                MetricName=metric_name,
                Dimensions=[{'Name': k, 'Value': v} for k, v in dimensions.items()],
                StartTime=start_time,
                EndTime=end_time,
                Period=3600,
                Statistics=['Average']
            )
            
            datapoints = response.get('Datapoints', [])
            if not datapoints:
                return None
            
            return sum(dp.get('Average', 0.0) for dp in datapoints) / len(datapoints)
        
        except Exception:
            return None
    
    async def _enhance_recommendations_with_reasoning(
        self,
        recommendations: List[OptimizationRecommendation],
        monitor_data: Optional[Dict] = None
    ) -> List[OptimizationRecommendation]:
        """Prioritize recommendations using tree-of-thought reasoning."""
        if not recommendations:
            return recommendations
        
        context = {
            "recommendations": [r.to_dict() for r in recommendations],
            "monitor_data": monitor_data,
            "historical_analyses": self.memory.get_history("analyses", limit=3),
            "organization_patterns": self.memory.retrieve("organization_patterns", {})
        }
        
        reasoning_result = await self.tree_of_thought_reasoning(
            problem="Analyze and enhance cost optimization recommendations with better prioritization, risk assessment, and action sequencing",
            context=context,
            num_paths=3
        )
        
        # Apply insights from reasoning to enhance recommendations
        enhanced = []
        enhancements = reasoning_result.final_decision.get("enhancements", {})
        
        for rec in recommendations:
            # Apply any specific enhancements from reasoning
            if rec.resource_id in enhancements:
                enhancement = enhancements[rec.resource_id]
                rec.confidence_score = min(rec.confidence_score * enhancement.get("confidence_multiplier", 1.0), 1.0)
                rec.priority = enhancement.get("priority", rec.priority)
                rec.risk_level = enhancement.get("risk_level", rec.risk_level)
            
            enhanced.append(rec)
        
        return enhanced
    
    async def _generate_insights(
        self,
        recommendations: List[OptimizationRecommendation],
        monitor_data: Optional[Dict] = None
    ) -> Dict[str, Any]:
        """Generate strategic insights about cost optimization opportunities."""
        context = {
            "recommendations_summary": {
                "total_count": len(recommendations),
                "total_savings": sum(r.est_monthly_savings for r in recommendations),
                "by_service": {},
                "by_priority": {},
                "by_risk": {}
            },
            "monitor_data": monitor_data,
            "historical_trends": self.memory.get_history("analyses", limit=5)
        }
        
        # Group recommendations by various dimensions
        for rec in recommendations:
            service = context["recommendations_summary"]["by_service"].get(rec.service, {"count": 0, "savings": 0})
            service["count"] += 1
            service["savings"] += rec.est_monthly_savings
            context["recommendations_summary"]["by_service"][rec.service] = service
        
        reasoning_result = await self.tree_of_thought_reasoning(
            problem="Generate strategic insights and patterns about cost optimization opportunities",
            context=context,
            num_paths=2
        )
        
        return reasoning_result.final_decision
    
    def _calculate_confidence_distribution(self, recommendations: List[OptimizationRecommendation]) -> Dict[str, int]:
        """Calculate confidence score distribution."""
        distribution = {"high": 0, "medium": 0, "low": 0}
        
        for rec in recommendations:
            if rec.confidence_score >= 0.8:
                distribution["high"] += 1
            elif rec.confidence_score >= 0.5:
                distribution["medium"] += 1
            else:
                distribution["low"] += 1
        
        return distribution