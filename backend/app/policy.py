"""Versioned synthetic routing rules. Bump VERSION when changing any rule."""

from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, StringConstraints, model_validator

VERSION = "1.0"
SOC = "Cyber/SOC"
TEAMS = {
    "Application": "Application Support",
    "Database": "Database Operations",
    "Network": "Network Operations",
    "Infrastructure": "Infrastructure Operations",
    "Cybersecurity": SOC,
    "AI Security": SOC,
    "Unclassified": "Service Desk",
}
SUBCATEGORIES = {
    "Application": ["HTTP 5xx", "Performance", "Availability"],
    "Database": ["Connectivity", "Performance", "Availability"],
    "Network": ["Connectivity", "DNS", "Latency"],
    "Infrastructure": ["Compute", "Storage", "Availability"],
    "Cybersecurity": [
        "Suspicious authentication activity", "Unauthorized access", "Malware detection",
        "Phishing reports", "Data exposure", "Suspicious network activity",
        "Endpoint security alerts", "Security policy violations",
    ],
    "AI Security": [
        "Suspected prompt injection", "Unauthorized agent activity", "Suspicious tool invocation",
        "Potential data leakage", "Agent permission violation", "Unexpected autonomous behavior",
    ],
    "Unclassified": ["Other"],
}
INDICATORS = SUBCATEGORIES["Cybersecurity"] + SUBCATEGORIES["AI Security"]
HIGH_RISK = {
    "Data exposure", "Unauthorized access", "Unauthorized agent activity",
    "Potential data leakage", "Agent permission violation",
}
MATRIX = {
    "high": {"high": "P1", "medium": "P2", "low": "P3"},
    "medium": {"high": "P2", "medium": "P3", "low": "P4"},
    "low": {"high": "P3", "medium": "P4", "low": "P4"},
}
# Minutes to first response and resolution, respectively.
TARGETS = {"P1": (15, 240), "P2": (30, 480), "P3": (60, 1440), "P4": (240, 4320)}

Level = Literal["high", "medium", "low"]
Label = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)]


class Classification(BaseModel):
    model_config = ConfigDict(extra="forbid")

    service: Label
    category: Label
    subcategory: Label
    impact: Level
    urgency: Level
    security_indicator: Label | None = None

    @model_validator(mode="after")
    def validate_categories(self) -> "Classification":
        if self.subcategory not in SUBCATEGORIES.get(self.category, []):
            raise ValueError("Unsupported category/subcategory pair. See /api/v1/routing-policy")
        if self.security_indicator is not None and self.security_indicator not in INDICATORS:
            raise ValueError("Unsupported security indicator")
        return self


def decide(inputs: Classification) -> tuple[str, str, str]:
    team = TEAMS[inputs.category]
    priority = MATRIX[inputs.impact][inputs.urgency]
    reasons = [f"{inputs.impact} impact and {inputs.urgency} urgency give {priority}"]
    if inputs.security_indicator:
        team = SOC
        reasons.append(f"security indicator {inputs.security_indicator} routes to {SOC}")
    else:
        reasons.append(f"{inputs.category} routes to {team}")
    if {inputs.subcategory, inputs.security_indicator} & HIGH_RISK:
        if priority in ("P3", "P4"):
            priority = "P2"
        reasons.append(f"high-risk P2 minimum applied, final priority {priority}")
    return team, priority, ". ".join(reasons)
