"""Minimal Google ADK multi-tool agent for cloud cost lookups."""

from google.adk.agents import Agent

REASON_CODES = {
    "UNATTACHED_VOLUME": "EBS volume with no instance attachment",
    "IDLE_COMPUTE": "EC2 instance with low utilization or stopped state",
    "STALE_SNAPSHOT": "Snapshot older than retention threshold",
    "IDLE_LOAD_BALANCER": "Load balancer with little or no traffic",
    "OVERPROVISIONED_DB": "RDS instance with low CPU utilization",
    "NO_LIFECYCLE_OBJECT_STORAGE": "S3 bucket missing lifecycle rules",
    "UNUSED_PUBLIC_IP": "Elastic IP not associated with a resource",
}


def list_reason_codes() -> dict:
    """Return supported idle-spend reason codes and descriptions."""
    return {
        "status": "success",
        "reason_codes": [
            {"code": code, "description": description}
            for code, description in REASON_CODES.items()
        ],
    }


def estimate_monthly_savings(reason_code: str, resource_count: int = 1) -> dict:
    """Estimate monthly savings for a reason code using rough pricing defaults."""
    if reason_code not in REASON_CODES:
        return {
            "status": "error",
            "error_message": f"Unknown reason code: {reason_code}",
        }

    defaults = {
        "UNATTACHED_VOLUME": 8.0,
        "IDLE_COMPUTE": 62.0,
        "STALE_SNAPSHOT": 5.0,
        "IDLE_LOAD_BALANCER": 18.0,
        "OVERPROVISIONED_DB": 72.0,
        "NO_LIFECYCLE_OBJECT_STORAGE": 12.0,
        "UNUSED_PUBLIC_IP": 3.5,
    }
    per_resource = defaults[reason_code]
    total = round(per_resource * max(resource_count, 1), 2)

    return {
        "status": "success",
        "reason_code": reason_code,
        "resource_count": resource_count,
        "estimated_monthly_savings_usd": total,
    }


root_agent = Agent(
    name="cloud_cost_lookup_agent",
    model="gemini-2.0-flash",
    description="Answers questions about supported idle-spend categories and rough savings estimates.",
    instruction=(
        "You help users understand cloud cost waste categories. "
        "Use the provided tools instead of guessing savings numbers."
    ),
    tools=[list_reason_codes, estimate_monthly_savings],
)
