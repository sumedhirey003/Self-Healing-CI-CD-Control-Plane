from datetime import datetime

class Explanation:
    def __init__(
            self,
            failure_type,
            confidence,
            threshold,
            risk_levels,
            action,
            reasons,
            suppressed_by=None,
            future_recovery=None
            ):
        self.explanation = {
            "timestamp": datetime.utcnow().isoformat(),
            "failure_type": failure_type,
            "confidence": round(confidence, 3),
            "threshold": round(threshold, 3),
            "risk_levels": risk_levels,
            "action": action,
            "reasons": reasons,
            "suppressed_by": suppressed_by,
            "future_recovery": future_recovery
        }
    
    def to_dict(self):
        return self.explanation
        