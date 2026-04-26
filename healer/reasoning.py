import time
from heal_evaluator import get_heal_stats, signature_is_distrusted

confidence_memory = {}
DECAY_SECONDS = 120
repeat_penalty = 0.15
failure_memory = {}
repeat_memory_seconds = 180

pattern_memory = {}
correlation_window_seconds = 120
correlated_failures = []

human_override_memory = {}
OVERRIDE_DECAY_SECONDS = 600
human_override_patterns = {}
HUMAN_PATTERN_THRESHOLD = 2

LONG_TERM_DECAY_SECONDS = 1800
TRUST_RECOVERY_RATE = 0.1

def build_failure_signature(pod, status, failure_type, evidence):
    key_evidence = []

    for item in evidence:
        if (
            item.startswith("exit_code=")
            or item.startswith("terminated_reason=")
            or item.startswith("waiting_reason=")
        ):
            key_evidence.append(item)
        
    key_evidence.sort()

    return "|".join([failure_type,",".join(key_evidence),f"container={status.name}"])


def classify_failure(pod, status):
    negative_evidence = []
    evidence = []
    confidence = 0.0
    failure_type = "UNKNOWN_FAILURE"
    human_override = False

    # Strong signal: container keeps restarting
    if status.restart_count > 0:
        evidence.append(f"restart_count={status.restart_count}")
        confidence += 0.3

    # Inspect last termination
    if status.last_state and status.last_state.terminated:
        term = status.last_state.terminated
        evidence.append(f"exit_code={term.exit_code}")
        confidence += 0.2

        if term.reason:
            evidence.append(f"terminated_reason={term.reason}")

        if term.reason == "OOMKilled":
            failure_type = "MEMORY_EXHAUSTION"
            confidence += 0.5
    

    # Inspect current waiting state
    if status.state and status.state.waiting:
        waiting_reason = status.state.waiting.reason
        if waiting_reason:
            evidence.append(f"waiting_reason={waiting_reason}")
            confidence += 0.2

    # Negative evidence: container is healthy
    if status.ready:
        negative_evidence.append("container_ready")
        confidence -= 0.4
    
    if pod.status.conditions:
        for cond in pod.status.conditions:
            if cond.type == "Ready" and cond.status == "True":
                negative_evidence.append("pod_ready")
                confidence -= 0.2
    

    # Final inference: repeated restarts imply app crash
    if status.restart_count >= 2 and failure_type != "MEMORY_EXHAUSTION":
        failure_type = "APPLICATION_CRASHED"
        confidence += 0.3
    
    confidence = max(0.0, confidence)

    # confidence decay
    pod_uid = pod.metadata.uid
    now = time.time()

    for sig, rec in list(human_override_patterns.items()):
        age = now - rec["last_seen"]

        if age > LONG_TERM_DECAY_SECONDS:
            rec["trust"] += TRUST_RECOVERY_RATE
            rec["trust"] = min(1.0, rec["trust"])
            rec["count"] = max(0, rec["count"] - 1)

        if rec["count"] == 0 and rec["trust"] >= 1.0:
            del human_override_patterns[sig]


    record = failure_memory.get(pod_uid)
    repeat_count = 0

    if record:
        if record["failure_type"] == failure_type and now - record["last_seen"] < repeat_memory_seconds:
            record["count"] += 1
        else:
            record = {
                "failure_type": failure_type,
                "count": 1,
                "last_seen": now
            }
    else:
        record = {
            "failure_type": failure_type,
            "count": 1,
            "last_seen": now
        }
    failure_memory[pod_uid] = record
    repeat_count = record["count"]

    if repeat_count > 1:
        penalty = repeat_penalty * (repeat_count - 1)
        confidence -= penalty
    
    confidence = max(0.0, confidence)

    previous = confidence_memory.get(pod_uid)

    if previous:
        prev_confidence = previous["confidence"]
        last_update = previous["timestamp"]

        elapsed = now - last_update
        decay_factor = max(0.0, 1 - (elapsed / DECAY_SECONDS))
        decayed_confidence = prev_confidence * decay_factor

        confidence = max(confidence, decayed_confidence)

    confidence = max(0.0, min(confidence, 1.0))

    confidence_memory[pod_uid] = {
        "confidence": confidence,
        "timestamp": now
    }

    override = False

    if pod_uid in human_override_memory:
        record = human_override_memory[pod_uid]
        if now - record["timestamp"] < OVERRIDE_DECAY_SECONDS:
            override = True
            confidence *= 0.5

    # Build failure signature
    signature = build_failure_signature(pod, status, failure_type, evidence)
    
    #heal outcome learning
    heal_stats = get_heal_stats(signature)

    if signature_is_distrusted(signature):
        confidence *= 0.55
        evidence.append(f"signature_distrusted_fail_count={heal_stats.get('fail', 0)}")

    if "human_override" in evidence:
        human_override = True  
    
    if human_override:
        record = human_override_patterns.get(signature,{"count": 0, "last_seen": 0, "trust": 1.0})
        record["count"] += 1
        record["last_seen"] = now
        human_override_patterns[signature] = record
    
    # Record failure into correlation memoryy
    correlated_failures.append({
        "timestamp": now,
        "namespace": pod.metadata.namespace,
        "deployment": pod.metadata.labels.get("app"),
        "pod": pod.metadata.name,
        "failure_type": failure_type,
        "signature": signature
    })

    #purning old correlated failures
    correlated_failures[:] = [
        f for f in correlated_failures
        if now - f["timestamp"] <= correlation_window_seconds
    ]

    # 
    unique_deployments = set()
    matching_signatures = 0

    for f in correlated_failures:
        if f["namespace"] == pod.metadata.namespace:
            if f["deployment"]:
                unique_deployments.add(f["deployment"])
            if f["signature"] == signature:
                matching_signatures += 1
    
    correlated = False
    #multiple deployements failed together
    if len(unique_deployments) >= 2:
        correlated = True

    # same failure signature repeating across the pods
    if matching_signatures >= 2:
        correlated = True
    
    # Boosting confidence when correlation is detected
    if correlated:
        confidence *= 0.85
        confidence = min(confidence, 1.0)

    pattern_override = False

    pattern_record = human_override_patterns.get(signature)

    if (pattern_record and pattern_record["count"] >= HUMAN_PATTERN_THRESHOLD and pattern_record.get("trust",1.0) < 0.5):
        if now - pattern_record["last_seen"] < OVERRIDE_DECAY_SECONDS:
            pattern_override = True
            confidence *= 0.4

    record = pattern_memory.get(signature, {"seen": 0, "successful_heals":0, "failed_heals": 0, "last_seen": 0})

    record["seen"] += 1
    record["last_seen"] = now

    pattern_memory[signature] = record

    full_evidence = evidence + negative_evidence

    history = pattern_memory.get(signature)

    if history:
        heal_outcome = status.restart_count == 0

        if history and heal_outcome:
            history["successful_heals"] += 1
        elif history and status.restart_count >= 2:
            history["failed_heals"] += 1
        history["last_seen"] = now
        pattern_memory[signature] = history
    
        total = history["successful_heals"] + history["failed_heals"]

        if heal_outcome and signature in human_override_patterns:
            human_override_patterns[signature]["trust"] += TRUST_RECOVERY_RATE
            human_override_patterns[signature]["trust"] = min(human_override_patterns[signature]["trust"], 1.0)

        if total >= 3: # minium evidence threshold
            success_rate = history["successful_heals"] / total

            if success_rate < 0.3:
                confidence *= 0.6 #strong distrust

            elif success_rate > 0.7:
                confidence *= 1.15 #cautious trust
                confidence = max(0.0, min(confidence, 1.0))
    

    confidence = max(0.0, min(confidence, 1.0))

    risk_level = "LOW"

    if pattern_override or override:
        risk_level = "HIGH"

    elif correlated:
        risk_level = "HIGH"

    elif heal_stats.get("fail", 0) >= 2:
        risk_level = "HIGH"
        
    elif signature in human_override_patterns and human_override_patterns[signature].get("trust", 1.0) < 0.5:
        risk_level = "MEDIUM"

    elif repeat_count >= 3 or confidence < 0.4:
        risk_level = "HIGH"

    elif repeat_count == 2 or confidence < 0.6:
        risk_level = "MEDIUM"
    


    return {
        "failure_type": failure_type,
        "evidence": full_evidence,
        "confidence": confidence,
        "repeat_count" : repeat_count,
        "correlated": correlated,
        "signature": signature,
        "risk_level": risk_level,
        "human_override": override,
        "pattern_override": pattern_override,
        "heal_stats": heal_stats
    }
