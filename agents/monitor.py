"""Monitor Agent for continuous AWS resource and cost tracking."""

import asyncio
import json
from datetime import datetime, timezone, timedelta
from typing import Dict, List, Any, Optional

import boto3
from botocore.exceptions import BotoCoreError, ClientError

from .base_agent import BaseAgent


class MonitorAgent(BaseAgent):
    """Continuous monitoring agent for AWS resources and cost metrics."""
    
    def __init__(
        self,
        agent_id: str = "monitor_agent",
        monitoring_interval: int = 300,  # 5 minutes
        **kwargs
    ):
        super().__init__(agent_id, **kwargs)
        self.monitoring_interval = monitoring_interval
        self.aws_session = None
        self._monitoring_task = None
        self._is_monitoring = False
        
        # Initialize AWS session
        self._initialize_aws_session()
    
    def _initialize_aws_session(self) -> None:
        """Initialize AWS session with credentials from environment."""
        try:
            self.aws_session = boto3.Session()
            # Test connection
            ec2 = self.aws_session.client('ec2')
            ec2.describe_regions()
            self.logger.info("AWS session initialized successfully")
        except Exception as e:
            self.logger.error("Failed to initialize AWS session", error=str(e))
            self.aws_session = None
    
    async def execute(self, **kwargs) -> Dict[str, Any]:
        """Execute monitoring cycle."""
        if not self.aws_session:
            return {"error": "AWS session not initialized"}
        
        self.logger.info("Starting monitoring cycle")
        
        try:
            # Collect real-time metrics
            metrics = await self._collect_metrics()
            
            anomalies = await self._detect_anomalies(metrics)
            
            # Update agent memory
            self.memory.store("latest_metrics", metrics)
            self.memory.append_to_history("metrics", metrics)
            
            if anomalies:
                self.memory.append_to_history("anomalies", anomalies)
                await self.communicate(
                    f"Detected {len(anomalies)} cost anomalies requiring attention",
                    target_agent="orchestrator_agent"
                )
            
            # Update performance metrics
            self.update_metrics({
                "metrics_collected": len(metrics),
                "anomalies_detected": len(anomalies),
                "last_check": datetime.now(timezone.utc).timestamp()
            })
            
            return {
                "status": "success",
                "metrics_collected": len(metrics),
                "anomalies_detected": len(anomalies),
                "next_check": datetime.now(timezone.utc) + timedelta(seconds=self.monitoring_interval)
            }
            
        except Exception as e:
            self.logger.error("Monitoring cycle failed", error=str(e))
            return {"error": str(e)}
    
    async def _collect_metrics(self) -> Dict[str, Any]:
        """Collect real-time AWS metrics."""
        metrics = {
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "resources": {},
            "costs": {},
            "utilization": {}
        }
        
        try:
            # Collect EC2 metrics
            ec2_metrics = await self._collect_ec2_metrics()
            metrics["resources"]["ec2"] = ec2_metrics
            
            # Collect EBS metrics
            ebs_metrics = await self._collect_ebs_metrics()
            metrics["resources"]["ebs"] = ebs_metrics
            
            # Collect RDS metrics
            rds_metrics = await self._collect_rds_metrics()
            metrics["resources"]["rds"] = rds_metrics
            
            # Collect S3 metrics
            s3_metrics = await self._collect_s3_metrics()
            metrics["resources"]["s3"] = s3_metrics
            
            # Collect cost metrics (if billing API available)
            cost_metrics = await self._collect_cost_metrics()
            metrics["costs"] = cost_metrics
            
        except Exception as e:
            self.logger.error("Failed to collect metrics", error=str(e))
            metrics["error"] = str(e)
        
        return metrics
    
    async def _collect_ec2_metrics(self) -> Dict[str, Any]:
        """Collect EC2 instance metrics."""
        try:
            ec2 = self.aws_session.client('ec2')
            cloudwatch = self.aws_session.client('cloudwatch')
            
            # Get instances
            instances = ec2.describe_instances()
            instance_metrics = []
            
            for reservation in instances['Reservations']:
                for instance in reservation['Instances']:
                    instance_id = instance['InstanceId']
                    state = instance['State']['Name']
                    
                    # Get CPU utilization if running
                    cpu_utilization = None
                    if state == 'running':
                        try:
                            cpu_data = cloudwatch.get_metric_statistics(
                                Namespace='AWS/EC2',
                                MetricName='CPUUtilization',
                                Dimensions=[{'Name': 'InstanceId', 'Value': instance_id}],
                                StartTime=datetime.now(timezone.utc) - timedelta(hours=1),
                                EndTime=datetime.now(timezone.utc),
                                Period=300,
                                Statistics=['Average']
                            )
                            if cpu_data['Datapoints']:
                                cpu_utilization = sum(dp['Average'] for dp in cpu_data['Datapoints']) / len(cpu_data['Datapoints'])
                        except Exception:
                            pass
                    
                    instance_metrics.append({
                        "instance_id": instance_id,
                        "instance_type": instance.get('InstanceType'),
                        "state": state,
                        "cpu_utilization": cpu_utilization,
                        "launch_time": instance.get('LaunchTime', '').isoformat() if instance.get('LaunchTime') else None
                    })
            
            return {
                "total_instances": len(instance_metrics),
                "running_instances": len([i for i in instance_metrics if i['state'] == 'running']),
                "stopped_instances": len([i for i in instance_metrics if i['state'] == 'stopped']),
                "instances": instance_metrics
            }
            
        except Exception as e:
            self.logger.error("Failed to collect EC2 metrics", error=str(e))
            return {"error": str(e)}
    
    async def _collect_ebs_metrics(self) -> Dict[str, Any]:
        """Collect EBS volume metrics."""
        try:
            ec2 = self.aws_session.client('ec2')
            
            volumes = ec2.describe_volumes()
            volume_metrics = []
            
            for volume in volumes['Volumes']:
                volume_metrics.append({
                    "volume_id": volume['VolumeId'],
                    "size": volume['Size'],
                    "volume_type": volume['VolumeType'],
                    "state": volume['State'],
                    "attached": len(volume.get('Attachments', [])) > 0,
                    "create_time": volume['CreateTime'].isoformat()
                })
            
            unattached = [v for v in volume_metrics if not v['attached']]
            
            return {
                "total_volumes": len(volume_metrics),
                "unattached_volumes": len(unattached),
                "total_size_gb": sum(v['size'] for v in volume_metrics),
                "unattached_size_gb": sum(v['size'] for v in unattached),
                "volumes": volume_metrics
            }
            
        except Exception as e:
            self.logger.error("Failed to collect EBS metrics", error=str(e))
            return {"error": str(e)}
    
    async def _collect_rds_metrics(self) -> Dict[str, Any]:
        """Collect RDS instance metrics."""
        try:
            rds = self.aws_session.client('rds')
            cloudwatch = self.aws_session.client('cloudwatch')
            
            instances = rds.describe_db_instances()
            rds_metrics = []
            
            for db in instances['DBInstances']:
                db_id = db['DBInstanceIdentifier']
                
                # Get CPU utilization
                cpu_utilization = None
                try:
                    cpu_data = cloudwatch.get_metric_statistics(
                        Namespace='AWS/RDS',
                        MetricName='CPUUtilization',
                        Dimensions=[{'Name': 'DBInstanceIdentifier', 'Value': db_id}],
                        StartTime=datetime.now(timezone.utc) - timedelta(hours=1),
                        EndTime=datetime.now(timezone.utc),
                        Period=300,
                        Statistics=['Average']
                    )
                    if cpu_data['Datapoints']:
                        cpu_utilization = sum(dp['Average'] for dp in cpu_data['Datapoints']) / len(cpu_data['Datapoints'])
                except Exception:
                    pass
                
                rds_metrics.append({
                    "db_instance_id": db_id,
                    "db_instance_class": db['DBInstanceClass'],
                    "engine": db['Engine'],
                    "status": db['DBInstanceStatus'],
                    "cpu_utilization": cpu_utilization,
                    "allocated_storage": db.get('AllocatedStorage')
                })
            
            return {
                "total_instances": len(rds_metrics),
                "available_instances": len([i for i in rds_metrics if i['status'] == 'available']),
                "instances": rds_metrics
            }
            
        except Exception as e:
            self.logger.error("Failed to collect RDS metrics", error=str(e))
            return {"error": str(e)}
    
    async def _collect_s3_metrics(self) -> Dict[str, Any]:
        """Collect S3 bucket metrics."""
        try:
            s3 = self.aws_session.client('s3')
            
            buckets = s3.list_buckets()
            bucket_metrics = []
            
            for bucket in buckets['Buckets']:
                bucket_name = bucket['Name']
                
                # Check lifecycle configuration
                has_lifecycle = True
                try:
                    s3.get_bucket_lifecycle_configuration(Bucket=bucket_name)
                except s3.exceptions.NoSuchLifecycleConfiguration:
                    has_lifecycle = False
                except Exception:
                    has_lifecycle = None  # Unknown
                
                bucket_metrics.append({
                    "bucket_name": bucket_name,
                    "creation_date": bucket['CreationDate'].isoformat(),
                    "has_lifecycle": has_lifecycle
                })
            
            return {
                "total_buckets": len(bucket_metrics),
                "buckets_without_lifecycle": len([b for b in bucket_metrics if b['has_lifecycle'] is False]),
                "buckets": bucket_metrics
            }
            
        except Exception as e:
            self.logger.error("Failed to collect S3 metrics", error=str(e))
            return {"error": str(e)}
    
    async def _collect_cost_metrics(self) -> Dict[str, Any]:
        """Collect cost and billing metrics."""
        try:
            # Note: Cost Explorer API requires special permissions
            # For now, return placeholder structure
            return {
                "daily_spend": None,
                "monthly_spend": None,
                "cost_trend": None,
                "note": "Cost metrics require AWS Cost Explorer API access"
            }
        except Exception as e:
            return {"error": str(e)}
    
    async def _detect_anomalies(self, metrics: Dict[str, Any]) -> List[Dict[str, Any]]:
        """Detect cost and utilization anomalies from collected metrics."""
        if not metrics or "resources" not in metrics:
            return []
        
        # Prepare context for anomaly detection
        context = {
            "current_metrics": metrics,
            "historical_data": self.memory.get_history("metrics", limit=10),
            "previous_anomalies": self.memory.get_history("anomalies", limit=5)
        }
        
        reasoning_result = await self.tree_of_thought_reasoning(
            problem="Analyze the provided AWS metrics for cost anomalies, waste patterns, and optimization opportunities",
            context=context,
            num_paths=3
        )
        
        anomalies = []
        
        # Extract anomalies from reasoning result
        decision = reasoning_result.final_decision
        if "anomalies" in decision:
            anomalies.extend(decision["anomalies"])
        
        # Add simple heuristic-based anomalies as backup
        heuristic_anomalies = self._detect_heuristic_anomalies(metrics)
        anomalies.extend(heuristic_anomalies)
        
        return anomalies
    
    def _detect_heuristic_anomalies(self, metrics: Dict[str, Any]) -> List[Dict[str, Any]]:
        """Simple heuristic-based anomaly detection as backup."""
        anomalies = []
        
        # Check for stopped instances
        if "ec2" in metrics["resources"] and "instances" in metrics["resources"]["ec2"]:
            stopped_instances = [i for i in metrics["resources"]["ec2"]["instances"] if i["state"] == "stopped"]
            if stopped_instances:
                anomalies.append({
                    "type": "stopped_instances",
                    "severity": "medium",
                    "count": len(stopped_instances),
                    "description": f"{len(stopped_instances)} EC2 instances are stopped but still incurring EBS costs"
                })
        
        # Check for unattached volumes
        if "ebs" in metrics["resources"] and metrics["resources"]["ebs"]["unattached_volumes"] > 0:
            anomalies.append({
                "type": "unattached_volumes",
                "severity": "high",
                "count": metrics["resources"]["ebs"]["unattached_volumes"],
                "size_gb": metrics["resources"]["ebs"]["unattached_size_gb"],
                "description": f"{metrics['resources']['ebs']['unattached_volumes']} unattached EBS volumes consuming storage costs"
            })
        
        # Check for S3 buckets without lifecycle
        if "s3" in metrics["resources"] and metrics["resources"]["s3"]["buckets_without_lifecycle"] > 0:
            anomalies.append({
                "type": "s3_no_lifecycle",
                "severity": "medium",
                "count": metrics["resources"]["s3"]["buckets_without_lifecycle"],
                "description": f"{metrics['resources']['s3']['buckets_without_lifecycle']} S3 buckets lack lifecycle policies"
            })
        
        return anomalies
    
    async def start_continuous_monitoring(self) -> None:
        """Start continuous monitoring in background."""
        if self._is_monitoring:
            self.logger.warning("Monitoring already active")
            return
        
        self._is_monitoring = True
        self._monitoring_task = asyncio.create_task(self._monitoring_loop())
        self.logger.info("Started continuous monitoring", interval=self.monitoring_interval)
    
    async def stop_monitoring(self) -> None:
        """Stop continuous monitoring."""
        if self._monitoring_task:
            self._monitoring_task.cancel()
            try:
                await self._monitoring_task
            except asyncio.CancelledError:
                pass
        
        self._is_monitoring = False
        self.logger.info("Stopped continuous monitoring")
    
    async def _monitoring_loop(self) -> None:
        """Main monitoring loop."""
        while self._is_monitoring:
            try:
                await self.execute()
                await asyncio.sleep(self.monitoring_interval)
            except asyncio.CancelledError:
                break
            except Exception as e:
                self.logger.error("Error in monitoring loop", error=str(e))
                await asyncio.sleep(60)  # Wait before retrying