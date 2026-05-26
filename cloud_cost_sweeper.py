"""Cloud Cost Sweeper: analyze AWS resources for idle spend using .env credentials."""
from __future__ import annotations

import os
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Dict, Iterable, List, Optional, Tuple


@dataclass
class Finding:
    resource_id: str
    service: str
    reason_code: str
    why_detected: str
    suggested_action: str
    est_savings: float

    def as_dict(self) -> Dict[str, object]:
        return {
            "resource_id": self.resource_id,
            "service": self.service,
            "reason_code": self.reason_code,
            "why_detected": self.why_detected,
            "suggested_action": self.suggested_action,
            "est_savings": round(float(self.est_savings), 2),
        }


REASON_CODES = {
    "UNATTACHED_VOLUME",
    "IDLE_COMPUTE",
    "STALE_SNAPSHOT",
    "IDLE_LOAD_BALANCER",
    "OVERPROVISIONED_DB",
    "NO_LIFECYCLE_OBJECT_STORAGE",
    "UNUSED_PUBLIC_IP",
}

VOLUME_MONTHLY_RATES = {
    "gp3": 0.08,
    "gp2": 0.10,
    "io1": 0.125,
    "io2": 0.125,
    "st1": 0.045,
    "sc1": 0.025,
    "standard": 0.10,
}

INSTANCE_ONDEMAND_MONTHLY = {
    "t3.micro": 7.5,
    "t3.small": 15.0,
    "t3.medium": 31.0,
    "t3.large": 62.0,
    "t2.micro": 8.0,
    "t2.small": 16.0,
    "m5.large": 70.0,
    "m5.xlarge": 140.0,
    "c5.large": 68.0,
    "c5.xlarge": 136.0,
    "r5.large": 100.0,
}

RDS_ONDEMAND_MONTHLY = {
    "db.t3.micro": 18.0,
    "db.t3.small": 36.0,
    "db.t3.medium": 72.0,
    "db.t3.large": 144.0,
    "db.m5.large": 250.0,
    "db.r5.large": 300.0,
}

ALB_BASE_MONTHLY = 18.0
CLASSIC_ELB_BASE_MONTHLY = 16.0
SNAPSHOT_RATE = 0.05
S3_STANDARD_RATE = 0.023
UNUSED_EIP_MONTHLY = 3.5


def analyze_billing(env_path: str = ".env", region_name: Optional[str] = None) -> Dict[str, object]:
    """Analyze the AWS account referenced in ``env_path`` and flag idle resources."""

    env_values = _load_env_file(env_path)
    for key, value in env_values.items():
        os.environ[key] = value

    try:
        import boto3
        from botocore.exceptions import BotoCoreError, ClientError
    except ImportError as exc:  # pragma: no cover - dependency guard
        raise RuntimeError(
            "boto3 is required to analyze AWS resources. Install it with 'pip install boto3'."
        ) from exc

    session = boto3.Session(
        aws_access_key_id=os.environ.get("AWS_ACCESS_KEY_ID"),
        aws_secret_access_key=os.environ.get("AWS_SECRET_ACCESS_KEY"),
        aws_session_token=os.environ.get("AWS_SESSION_TOKEN"),
        region_name=region_name or os.environ.get("AWS_DEFAULT_REGION") or "us-east-1",
    )

    fetcher = AwsResourceFetcher(session)
    findings: List[Finding] = []
    errors: List[str] = []

    for detector in (
        _detect_unattached_volumes,
        _detect_idle_instances,
        _detect_stale_snapshots,
        _detect_idle_load_balancers,
        _detect_overprovisioned_dbs,
        _detect_buckets_without_lifecycle,
        _detect_unused_public_ips,
    ):
        try:
            findings.extend(detector(fetcher))
        except (BotoCoreError, ClientError) as exc:
            errors.append(f"{detector.__name__}: {exc}")

    if not findings:
        return {
            "totals": {"items": 0, "estimated_savings": 0.0},
            "resources": [],
            "checklist_md": "_No idle resources detected._",
            "errors": errors,
        }

    findings.sort(key=lambda f: f.est_savings, reverse=True)
    total_savings = round(sum(f.est_savings for f in findings), 2)
    checklist_lines = [
        f"- [ ] {f.resource_id} ({f.reason_code}): {f.suggested_action} (~${f.est_savings:.2f}/mo)"
        for f in findings
    ]

    return {
        "totals": {"items": len(findings), "estimated_savings": total_savings},
        "resources": [f.as_dict() for f in findings],
        "checklist_md": "\n".join(checklist_lines),
        "errors": errors,
    }


# ---------------------------------------------------------------------------
# AWS collectors & heuristics
# ---------------------------------------------------------------------------


class AwsResourceFetcher:
    def __init__(self, session: "boto3.Session") -> None:
        self.session = session
        self.default_region = session.region_name or "us-east-1"
        self._clients: Dict[Tuple[str, str], object] = {}

    def client(self, service: str, region: Optional[str] = None):
        region_to_use = region or self.default_region
        key = (service, region_to_use)
        if key not in self._clients:
            self._clients[key] = self.session.client(service, region_name=region_to_use)
        return self._clients[key]

    def paginator(self, service: str, operation: str, region: Optional[str] = None):
        return self.client(service, region).get_paginator(operation)

    def cloudwatch_average(
        self,
        namespace: str,
        metric_name: str,
        dimensions: Dict[str, str],
        region: Optional[str] = None,
        period_hours: int = 168,
    ) -> Optional[float]:
        client = self.client("cloudwatch", region or self.default_region)
        end_time = datetime.now(timezone.utc)
        start_time = end_time - timedelta(hours=period_hours)
        period_seconds = 3600
        response = client.get_metric_statistics(
            Namespace=namespace,
            MetricName=metric_name,
            Dimensions=[{"Name": name, "Value": value} for name, value in dimensions.items()],
            StartTime=start_time,
            EndTime=end_time,
            Period=period_seconds,
            Statistics=["Average"],
        )
        datapoints = response.get("Datapoints", [])
        if not datapoints:
            return None
        return sum(dp.get("Average", 0.0) for dp in datapoints) / len(datapoints)


def _detect_unattached_volumes(fetcher: AwsResourceFetcher) -> List[Finding]:
    findings: List[Finding] = []
    paginator = fetcher.paginator("ec2", "describe_volumes")
    for page in paginator.paginate():
        for volume in page.get("Volumes", []):
            attachments = volume.get("Attachments", [])
            if attachments:
                continue
            volume_id = volume.get("VolumeId", "<unknown>")
            size_gib = volume.get("Size", 0)
            volume_type = str(volume.get("VolumeType", "unknown")).lower()
            rate = VOLUME_MONTHLY_RATES.get(volume_type, 0.10)
            est_savings = round(max(size_gib * rate, 5.0), 2)
            findings.append(
                Finding(
                    resource_id=volume_id,
                    service="Amazon EBS",
                    reason_code="UNATTACHED_VOLUME",
                    why_detected=f"Volume of type {volume_type} is unattached (size {size_gib} GiB).",
                    suggested_action="Delete or snapshot the volume before removal if it is no longer required.",
                    est_savings=est_savings,
                )
            )
    return findings


def _detect_idle_instances(fetcher: AwsResourceFetcher) -> List[Finding]:
    findings: List[Finding] = []
    paginator = fetcher.paginator("ec2", "describe_instances")
    for page in paginator.paginate():
        for reservation in page.get("Reservations", []):
            for instance in reservation.get("Instances", []):
                instance_id = instance.get("InstanceId", "<unknown>")
                state = instance.get("State", {}).get("Name", "unknown")
                instance_type = instance.get("InstanceType", "unknown")
                avg_cpu = fetcher.cloudwatch_average(
                    "AWS/EC2",
                    "CPUUtilization",
                    {"InstanceId": instance_id},
                )
                is_idle_cpu = avg_cpu is not None and avg_cpu < 10.0
                if state in {"stopped", "stopping"} or is_idle_cpu:
                    rate = INSTANCE_ONDEMAND_MONTHLY.get(instance_type, 50.0)
                    why_bits: List[str] = []
                    if state in {"stopped", "stopping"}:
                        why_bits.append(f"instance state is {state}")
                    if avg_cpu is None:
                        why_bits.append("no CPU metrics available; treat as potentially idle")
                    elif is_idle_cpu:
                        why_bits.append(f"avg CPU {avg_cpu:.1f}% over last 7 days")
                    findings.append(
                        Finding(
                            resource_id=instance_id,
                            service="Amazon EC2",
                            reason_code="IDLE_COMPUTE",
                            why_detected="; ".join(why_bits) or "Instance shows minimal recent activity.",
                            suggested_action="Stop or right-size the instance; evaluate schedules or Spot instances.",
                            est_savings=round(rate, 2),
                        )
                    )
    return findings


def _detect_stale_snapshots(fetcher: AwsResourceFetcher) -> List[Finding]:
    findings: List[Finding] = []
    paginator = fetcher.paginator("ec2", "describe_snapshots")
    for page in paginator.paginate(OwnerIds=["self"]):
        for snapshot in page.get("Snapshots", []):
            if snapshot.get("State") != "completed":
                continue
            start_time = snapshot.get("StartTime")
            if not isinstance(start_time, datetime):
                continue
            age_days = (datetime.now(timezone.utc) - start_time).days
            if age_days <= 30:
                continue
            snap_id = snapshot.get("SnapshotId", "<unknown>")
            size_gib = snapshot.get("VolumeSize", 0)
            est_savings = round(max(size_gib * SNAPSHOT_RATE, 2.0), 2)
            findings.append(
                Finding(
                    resource_id=snap_id,
                    service="Amazon EBS Snapshots",
                    reason_code="STALE_SNAPSHOT",
                    why_detected=f"Snapshot age is {age_days} days and volume size {size_gib} GiB.",
                    suggested_action="Review retention needs, then delete or archive the snapshot.",
                    est_savings=est_savings,
                )
            )
    return findings


def _detect_idle_load_balancers(fetcher: AwsResourceFetcher) -> List[Finding]:
    findings: List[Finding] = []
    elbv2 = fetcher.client("elbv2")
    paginator_v2 = elbv2.get_paginator("describe_load_balancers")
    for page in paginator_v2.paginate():
        for lb in page.get("LoadBalancers", []):
            lb_arn = lb.get("LoadBalancerArn")
            lb_name = lb.get("LoadBalancerName", "<unknown>")
            lb_type = lb.get("Type", "application")
            metric_dim = {"LoadBalancer": lb_arn.split("loadbalancer/")[-1]}
            avg_requests = fetcher.cloudwatch_average(
                "AWS/ApplicationELB",
                "RequestCount",
                metric_dim,
            )
            if avg_requests is None or avg_requests < 1000:
                est = ALB_BASE_MONTHLY if lb_type == "application" else ALB_BASE_MONTHLY
                findings.append(
                    Finding(
                        resource_id=lb_name,
                        service="AWS Application Load Balancer" if lb_type == "application" else "AWS Network Load Balancer",
                        reason_code="IDLE_LOAD_BALANCER",
                        why_detected="<1k average requests in the last 7 days" if avg_requests is not None else "No request metrics found (treating as idle).",
                        suggested_action="Remove or downsize the load balancer; consolidate listeners where possible.",
                        est_savings=round(est, 2),
                    )
                )

    elb = fetcher.client("elb")
    paginator_classic = elb.get_paginator("describe_load_balancers")
    for page in paginator_classic.paginate():
        for lb in page.get("LoadBalancerDescriptions", []):
            lb_name = lb.get("LoadBalancerName", "<unknown>")
            avg_requests = fetcher.cloudwatch_average(
                "AWS/ELB",
                "RequestCount",
                {"LoadBalancerName": lb_name},
            )
            if avg_requests is None or avg_requests < 1000:
                findings.append(
                    Finding(
                        resource_id=lb_name,
                        service="AWS Classic Load Balancer",
                        reason_code="IDLE_LOAD_BALANCER",
                        why_detected="<1k average requests in the last 7 days" if avg_requests is not None else "No request metrics found (treating as idle).",
                        suggested_action="Remove the classic ELB or migrate workloads to a consolidated endpoint.",
                        est_savings=round(CLASSIC_ELB_BASE_MONTHLY, 2),
                    )
                )
    return findings


def _detect_overprovisioned_dbs(fetcher: AwsResourceFetcher) -> List[Finding]:
    findings: List[Finding] = []
    rds = fetcher.client("rds")
    paginator = rds.get_paginator("describe_db_instances")
    for page in paginator.paginate():
        for db in page.get("DBInstances", []):
            db_id = db.get("DBInstanceIdentifier", "<unknown>")
            instance_class = db.get("DBInstanceClass", "unknown")
            if "serverless" in instance_class:
                continue
            avg_cpu = fetcher.cloudwatch_average(
                "AWS/RDS",
                "CPUUtilization",
                {"DBInstanceIdentifier": db_id},
                region=db.get("AvailabilityZone", "").rstrip("abcdefghijklmnopqrstuvwxyz"),
            )
            if avg_cpu is None or avg_cpu >= 20.0:
                continue
            rate = RDS_ONDEMAND_MONTHLY.get(instance_class, 200.0)
            findings.append(
                Finding(
                    resource_id=db_id,
                    service="Amazon RDS",
                    reason_code="OVERPROVISIONED_DB",
                    why_detected=f"Average CPU utilization {avg_cpu:.1f}% < 20%." if avg_cpu is not None else "No CPU metrics found; treating as overprovisioned.",
                    suggested_action="Downsize the instance class or move to Aurora/RDS serverless tiers.",
                    est_savings=round(rate * 0.4, 2),
                )
            )
    return findings


def _detect_buckets_without_lifecycle(fetcher: AwsResourceFetcher) -> List[Finding]:
    findings: List[Finding] = []
    s3 = fetcher.client("s3", region="us-east-1")
    buckets = s3.list_buckets().get("Buckets", [])
    cloudwatch_global = fetcher.client("cloudwatch", region="us-east-1")
    for bucket in buckets:
        bucket_name = bucket.get("Name")
        if not bucket_name:
            continue
        has_lifecycle = True
        try:
            s3.get_bucket_lifecycle_configuration(Bucket=bucket_name)
        except Exception:
            has_lifecycle = False
        if has_lifecycle:
            continue
        size_gb = _bucket_size_gib(cloudwatch_global, bucket_name)
        est_savings = round(max(size_gb * S3_STANDARD_RATE * 0.3, 5.0), 2)
        findings.append(
            Finding(
                resource_id=bucket_name,
                service="Amazon S3",
                reason_code="NO_LIFECYCLE_OBJECT_STORAGE",
                why_detected=f"Bucket has ~{size_gb:.1f} GiB with no lifecycle policy.",
                suggested_action="Define lifecycle rules to transition or expire cold data.",
                est_savings=est_savings,
            )
        )
    return findings


def _bucket_size_gib(cloudwatch_client, bucket_name: str) -> float:
    end_time = datetime.now(timezone.utc)
    start_time = end_time - timedelta(days=2)
    try:
        response = cloudwatch_client.get_metric_statistics(
            Namespace="AWS/S3",
            MetricName="BucketSizeBytes",
            Dimensions=[
                {"Name": "BucketName", "Value": bucket_name},
                {"Name": "StorageType", "Value": "StandardStorage"},
            ],
            StartTime=start_time,
            EndTime=end_time,
            Period=86400,
            Statistics=["Average"],
        )
    except Exception:
        return 0.0
    datapoints = response.get("Datapoints", [])
    if not datapoints:
        return 0.0
    bytes_avg = max(dp.get("Average", 0.0) for dp in datapoints)
    return bytes_avg / (1024 ** 3)


def _detect_unused_public_ips(fetcher: AwsResourceFetcher) -> List[Finding]:
    findings: List[Finding] = []
    ec2 = fetcher.client("ec2")
    addresses = ec2.describe_addresses().get("Addresses", [])
    for address in addresses:
        if address.get("AssociationId"):
            continue
        public_ip = address.get("PublicIp", "<unknown>")
        findings.append(
            Finding(
                resource_id=public_ip,
                service="Amazon EC2",
                reason_code="UNUSED_PUBLIC_IP",
                why_detected="Elastic IP is allocated but not associated with any instance or ENI.",
                suggested_action="Release the Elastic IP or attach it to an active resource.",
                est_savings=round(UNUSED_EIP_MONTHLY, 2),
            )
        )
    return findings


# ---------------------------------------------------------------------------
# Utilities
# ---------------------------------------------------------------------------


def _load_env_file(path: str) -> Dict[str, str]:
    expanded = os.path.expanduser(path)
    if not os.path.exists(expanded):
        raise FileNotFoundError(f".env file not found at {expanded}")
    env_vars: Dict[str, str] = {}
    with open(expanded, "r", encoding="utf-8") as handle:
        for raw_line in handle:
            line = raw_line.strip()
            if not line or line.startswith("#"):
                continue
            if "=" not in line:
                continue
            key, value = line.split("=", 1)
            key = key.strip()
            value = value.strip().strip('"').strip("'")
            env_vars[key] = value
    return env_vars


if __name__ == "__main__":
    try:
        report = analyze_billing()
    except Exception as exc:  # pragma: no cover
        print("Failed to analyze account:", exc)
    else:
        print(report["totals"])
        for resource in report["resources"]:
            print(resource)
        print("\nChecklist:\n", report["checklist_md"])
        if report.get("errors"):
            print("\nErrors:")
            for err in report["errors"]:
                print(" -", err)
