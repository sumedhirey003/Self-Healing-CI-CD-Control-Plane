from dataclasses import dataclass,asdict
from datetime import datetime
import json
import logging

logger = logging.getLogger("self-healer")

@dataclass
class DecisionRecord:
    timestamp: str
    namespace: str
    pod: str
    container: str
    failure_type: str
    evidence: list[str]
    action: str
    confidence: float
    cooldown: bool
    observed_only: bool
    escalation_level: int
    risk_level: str
    explanation: dict | None = None

    def emit(self):
        logger.info(json.dumps(asdict(self)))