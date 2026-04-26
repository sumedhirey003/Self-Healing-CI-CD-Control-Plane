import time

heal_attempt_memory = {}
POST_HEAL_GRACE_SECONDS = 25
MAX_FAILED_ATTEMPTS_BEFORE_DISTRUST = 2

def record_heal_attempt(signature):
    now = time.time()

    rec = heal_attempt_memory.get(signature,{"attempts": 0, "success": 0, "fail": 0, "last_attempt": 0, "last_outcome": "unknown"})
    rec["attempts"] += 1
    rec["last_attempt"] = now
    rec["last_outcome"] = "unknown"

    heal_attempt_memory[signature] = rec

def evaluate_heal_outcome(pod, status, signature):
    now = time.time()
    rec = heal_attempt_memory.get(signature)

    if not rec:
        return "unknown"
    
    if now - rec["last_attempt"] < POST_HEAL_GRACE_SECONDS:
        return "unknown"
    
    if pod.status.conditions:
        for cond in pod.status.conditions:
            if cond.type == "Ready" and cond.status == "True":
                rec["success"] += 1
                rec["last_outcome"] = "success"
                heal_attempt_memory[signature] = rec
                return "success"
    
    if status.restart_count >= 2:
        rec["fail"] += 1
        rec["last_outcome"] = "failed"
        heal_attempt_memory[signature] = rec
        return "failed"
    #otherwise unknown
    return "unknown"

def signature_is_distrusted(signature):
    rec = heal_attempt_memory.get(signature)
    if not rec:
        return False
    
    return rec ["fail"] >= MAX_FAILED_ATTEMPTS_BEFORE_DISTRUST

def get_heal_stats(signature):
    return heal_attempt_memory.get(signature,{"attempts": 0, "success": 0, "fail": 0, "last_attempt": 0, "last_outcome": "unknown"})