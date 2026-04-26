from kubernetes import client, config, watch
from reasoning import classify_failure
from decision_journal import DecisionRecord
from datetime import datetime
from explanation import Explanation
from heal_evaluator import record_heal_attempt, evaluate_heal_outcome
import time

NAMESPACE = "dev"
APP_LABEL = "flask-app"
CONFIGMAP_NAME = "flask-config"
DEPLOYMENT_NAME = "flask-app"
last_action_time = {}
BASE_CONFIDENCE_THRESHOLD = 0.5
THRESHOLD_STEP = 0.1
#deployment-level freeze state
deployment_freeze_state = {} 

COOLDOWN_SECONDS = 60
RISK_COOLDOWN_MAP ={
    "LOW": 30,
    "MEDIUM": 90,
    "HIGH": 300
}

#escalation levels
ESCALATION_NONE = 0
ESCALATION_NOTIFY = 1
ESCALATION_FREEZE = 2

#risk escalation levels
RISK_ESCALATION_MAP = {
    "LOW": ESCALATION_NONE,
    "MEDIUM": ESCALATION_NOTIFY,
    "HIGH": ESCALATION_FREEZE
}

# Freeze state
freeze_state = {}

FREEZE_AFTER_ESCALATIONS = 3
FREEZE_DURATION_SEC = 300

#global rate limiting
GLOBAL_HEAL_HISTORY = []
GLOBAL_HEAL_LIMIT = 3
GLOBAL_HEAL_WINDOW_SEC = 600

HEAL_EVAL_DELAY_SEC = 25
HEAL_EVAL_RESTART_INCREASE = 1

def namespace_allows_self_heal(v1, namespace):
    ns = v1.read_namespace(namespace)
    labels = ns.metadata.labels or {}
    return labels.get("self-heal") == "enabled"

def is_human_override(pod, apps, namespace):
    deployment = pod.metadata.labels.get("app")
    if not deployment:
        return False
                
    dep = apps.read_namespaced_deployment(deployment, namespace)
    annotations = dep.spec.template.metadata.annotations or {}
    return "self-healed-at" not in annotations

def global_rate_limited(now):
    global GLOBAL_HEAL_HISTORY

    #prune olde entries
    GLOBAL_HEAL_HISTORY = [
        t for t in GLOBAL_HEAL_HISTORY
        if now - t <= GLOBAL_HEAL_WINDOW_SEC
    ]

    return len(GLOBAL_HEAL_HISTORY) >= GLOBAL_HEAL_LIMIT

def evaluate_heal(v1, namespace, pod_name, container_name, before_restart_count):
    try:
        pod = v1.read_namespaced_pod(name=pod_name, namespace=namespace)

        if not pod.status.container_statuses:
            return False
        
        for st in pod.status.container_statuses:
            if st.name == container_name:
                after_restart_count = st.restart_count

                if after_restart_count >= before_restart_count + HEAL_EVAL_RESTART_INCREASE:
                    return False
                
                if st.ready:
                    return True
        return False
    except Exception:
        return False

def main():
    config.load_incluster_config()

    v1 = client.CoreV1Api()
    apps = client.AppsV1Api()

    print("Self-healer started. Watching for failures...")

    w = watch.Watch()

    for event in w.stream(
        v1.list_namespaced_pod,
        namespace=NAMESPACE,
        label_selector=f"app={APP_LABEL}",
    ):
        pod = event["object"]

        if not pod.status.container_statuses:
            continue

        for status in pod.status.container_statuses:
            restart_count = status.restart_count

            print(
                f"Event={event['type']} "
                f"Pod={pod.metadata.name} "
                f"restart_count={restart_count}"
            )

            if restart_count < 1:
                continue

            # REASONING
            result = classify_failure(pod, status)

            repeat_count = result.get("repeat_count", 1)
            dynamic_threshold = BASE_CONFIDENCE_THRESHOLD + ((repeat_count - 1) * THRESHOLD_STEP)
            dynamic_threshold = min(dynamic_threshold, 0.95)

            failure_type = result["failure_type"]
            evidence = result["evidence"]
            confidence = result["confidence"]
            correlated = result.get("correlated", False)
            deployment = pod.metadata.labels.get("app")
            risk_level = result.get("risk_level", "medium")
            escalation_level = RISK_ESCALATION_MAP.get(risk_level.upper(), ESCALATION_NOTIFY)
            cooldown_seconds = RISK_COOLDOWN_MAP.get(risk_level.upper(), COOLDOWN_SECONDS)

            pattern_override = result.get("pattern_override", False)

            

            print(
                f"Failure detected | "
                f"type={failure_type} | "
                f"confidence={confidence} | "
                f"pod={pod.metadata.name}"
            )

            action = "none"
            observed_only = True
            cooldown_active = False
            #escalation_level = ESCALATION_NONE
            #default explanation
            explanation = Explanation(
                failure_type=failure_type,
                confidence=confidence,
                threshold=dynamic_threshold,
                risk_levels=risk_level,
                action=action,
                reasons=["Default decision context initialized"]
            )

            namespace = pod.metadata.namespace
            # freeze expiry early check
            pod_uid = pod.metadata.uid
            now = time.time()
            
            record = freeze_state.get(pod_uid)
            if record and record.get("until") and now >= record["until"]:
                    del freeze_state[pod_uid]
                    print(f"Freeze expired for pod {pod.metadata.name}")

            #freeze guard clause
            record = freeze_state.get(pod_uid)

            if record and record.get("until") and now < record["until"]:
                action = "freeze_active"
                observed_only = True
                cooldown_active = False
                escalation_level = ESCALATION_FREEZE

                print(f"Freeze active until {record['until']}, skipping all heals.")

                reasons = [
                    "Pod is currently in freeze mode",
                    f"Freeze expires at {record['until']}",
                    "Auto-healing suppressed to prevent repeated interventions"
                ]
                explanation = Explanation(
                    failure_type=failure_type,
                    confidence=confidence,
                    threshold=dynamic_threshold,
                    risk_levels=risk_level,
                    action=action,
                    reasons=reasons,
                    future_recovery="Confidence will decay if restart's stop"
                )

                DecisionRecord(
                    timestamp=datetime.utcnow().isoformat(),
                    namespace=pod.metadata.namespace,
                    pod=pod.metadata.name,
                    container=status.name,
                    failure_type=failure_type,
                    evidence=evidence,
                    action=action,
                    confidence=confidence,
                    cooldown=cooldown_active,
                    observed_only=observed_only,
                    escalation_level=escalation_level,
                    risk_level=risk_level,
                    explanation=explanation.to_dict()
                ).emit()
                continue

            dep_record = deployment_freeze_state.get(deployment)

            if dep_record and dep_record.get("until") and now < dep_record["until"]:
                action = "deployment_freeze_active"
                observed_only = True
                cooldown_active = False
                escalation_level = ESCALATION_FREEZE

                print(
                    f"Deployment-level freeze active for {deployment} "
                    f"until {dep_record['until']}, skipping all heals."
                )

                DecisionRecord(
                    timestamp=datetime.utcnow().isoformat(),
                    namespace=pod.metadata.namespace,
                    pod=pod.metadata.name,
                    container=status.name,
                    failure_type=failure_type,
                    evidence=evidence,
                    action=action,
                    confidence=confidence,
                    cooldown=cooldown_active,
                    observed_only=observed_only,
                    escalation_level=escalation_level,
                    risk_level=risk_level,
                    explanation=explanation.to_dict()
                ).emit()
                
                continue

            self_heal_allowed = namespace_allows_self_heal(v1, namespace)

            if not self_heal_allowed:
                action = "observe_only_namespace_opt_out"
                observed_only = True

                if confidence >= dynamic_threshold:
                    escalation_level = ESCALATION_NOTIFY
 
                print("Namespace opted out of self-healing — observation only.")
                DecisionRecord(
                    timestamp=datetime.utcnow().isoformat(),
                    namespace=pod.metadata.namespace,
                    pod=pod.metadata.name,
                    container=status.name,
                    failure_type=failure_type,
                    evidence=evidence,
                    action=action,
                    confidence=confidence,
                    cooldown=cooldown_active,
                    observed_only=observed_only,
                    escalation_level=escalation_level,
                    risk_level=risk_level,
                    explanation=explanation.to_dict()
                ).emit()
                continue

            if pattern_override:
                action = "suppressed_human_owned_pattern"
                observed_only = True
                cooldown_active = False
                escalation_level = max(escalation_level, ESCALATION_NOTIFY if risk_level != "HIGH" else ESCALATION_FREEZE)

                DecisionRecord(
                    timestamp=datetime.utcnow().isoformat(),
                    namespace=pod.metadata.namespace,
                    pod=pod.metadata.name,
                    container=status.name,
                    failure_type=failure_type,
                    evidence=evidence,
                    action=action,
                    confidence=confidence,
                    cooldown=cooldown_active,
                    observed_only=observed_only,
                    escalation_level=escalation_level,
                    risk_level=risk_level,
                    explanation=explanation.to_dict()
                ).emit()
                continue

            if risk_level == "HIGH":
                action = "suppressed_high_risk"
                observed_only = True
                cooldown_active = False
                #escalation_level = ESCALATION_FREEZE

                print(
                    f"HIGH RISK detected - suppressing auto-heal | "
                    f"confidence={confidence:.2f}"
                )

                DecisionRecord(
                    timestamp=datetime.utcnow().isoformat(),
                    namespace=pod.metadata.namespace,
                    pod=pod.metadata.name,
                    container=status.name,
                    failure_type=failure_type,
                    evidence=evidence,
                    action=action,
                    confidence=confidence,
                    cooldown=cooldown_active,
                    observed_only=observed_only,
                    escalation_level=escalation_level,
                    risk_level=risk_level,
                    explanation=explanation.to_dict()
                ).emit()
                continue



            if (failure_type == "APPLICATION_CRASHED" and confidence >= dynamic_threshold and risk_level != "HIGH"):

                print(
                    f"Decision_context | confidence={confidence:.2f} "
                    f"threshold={dynamic_threshold:.2f} "
                    f"(repeat_count={repeat_count})"
                )
                #human override check
                if is_human_override(pod, apps, namespace):
                    action = "human_override_detected"
                    observed_only = True
                    cooldown_active = False
                    escalation_level = max(escalation_level, ESCALATION_NOTIFY)

                    explanation = Explanation(
                        failure_type=failure_type,
                        confidence=confidence,
                        threshold=dynamic_threshold,
                        risk_levels=risk_level,
                        action="observe_only",
                        reasons=[
                            "Human override detected on deployment",
                            "Previous automated heal was reverted",
                            "System confidence reduced to avoid conflict"
                        ],
                        suppressed_by="human_override",
                        future_recovery="Trust will recover after stable healthy runs"
                    )

                    DecisionRecord(
                        timestamp=datetime.utcnow().isoformat(),
                        namespace=pod.metadata.namespace,
                        pod=pod.metadata.name,
                        container=status.name,
                        failure_type=failure_type,
                        evidence=evidence,
                        action=action,
                        confidence=confidence,
                        cooldown=cooldown_active,
                        observed_only=observed_only,
                        escalation_level=escalation_level,
                        risk_level=risk_level,
                        explanation=explanation.to_dict()
                    ).emit()

                    if "human_override" not in evidence:
                        evidence = evidence + ["human_override"]
                    
                    continue

                if correlated:
                    dep_record = deployment_freeze_state.get(deployment, {"count":0, "until":None})
                    dep_record["count"] += 1

                    if dep_record["count"] >= FREEZE_AFTER_ESCALATIONS:
                        deployment_freeze_state[deployment]= {
                            "count":0,
                            "until": now + FREEZE_DURATION_SEC
                        }
                        escalation_level = ESCALATION_FREEZE
                        print(f"Entering deployment-level FREEZE mode for deployment {deployment}.")
                    else:
                        deployment_freeze_state[deployment] = dep_record

                    action = "suppressed_due_to_correlation"
                    observed_only = True
                    cooldown_active = False
                    escalation_level = ESCALATION_FREEZE

                    print(f"Correlated Failures detected across deployment {deployment}| " f"confidence={confidence:.2f} - suppressing auto-heal.")                    

                    DecisionRecord(
                        timestamp=datetime.utcnow().isoformat(),
                        namespace=pod.metadata.namespace,
                        pod=pod.metadata.name,
                        container=status.name,
                        failure_type=failure_type,
                        evidence=evidence,
                        action=action,
                        confidence=confidence,
                        cooldown=cooldown_active,
                        observed_only=observed_only,
                        escalation_level=escalation_level,
                        risk_level=risk_level,
                        explanation=explanation.to_dict()
                    ).emit()

                    continue

                last_time = last_action_time.get(pod_uid, 0)

                if now - last_time < cooldown_seconds:
                    action = "cooldown_active_per_pod"
                    observed_only = True
                    cooldown_active = True
                    escalation_level = max(escalation_level, ESCALATION_NOTIFY)
                    print("Per-Pod cooldown active - skipping heal.")
                    continue
                else:
                    if global_rate_limited(now):
                        action = "global_rate_limited"
                        observed_only = True
                        cooldown_active = False
                        escalation_level = ESCALATION_NOTIFY

                        explanation = Explanation(
                            failure_type=failure_type,
                            confidence=confidence,
                            threshold=dynamic_threshold,
                            risk_levels=risk_level,
                            action=action,
                            reasons=[
                                f"Global heal rate limit reached: {GLOBAL_HEAL_LIMIT} heals per {GLOBAL_HEAL_WINDOW_SEC}s",
                                f"Auto-heal suppressed to avoid restart storm"
                            ],
                            suppressed_by="global_rate_limit",
                            future_recovery="Auto-healing will resume once the time window expires"
                        )

                        DecisionRecord(
                            timestamp=datetime.utcnow().isoformat(),
                            namespace=pod.metadata.namespace,
                            pod=pod.metadata.name,
                            container=status.name,
                            failure_type=failure_type,
                            evidence=evidence,
                            action=action,
                            confidence=confidence,
                            cooldown=cooldown_active,
                            observed_only=observed_only,
                            escalation_level=escalation_level,
                            risk_level=risk_level,
                            explanation=explanation.to_dict()
                        ).emit()
                        continue

                    last_action_time[pod_uid] = now
                    
                    print("Action: Reset FAIL_HEALTH + restart deployment")
                    
                    signature = result.get("signature")
                    if signature:
                        record_heal_attempt(signature)

                    GLOBAL_HEAL_HISTORY.append(now)

                    action = "restart_deployment"
                    observed_only = False
                    result["heal_outcome"] = "attempted"

                    v1.patch_namespaced_config_map(
                        name=CONFIGMAP_NAME,
                        namespace=namespace,
                        body={"data": {"FAIL_HEALTH": "false"}},
                    )

                    apps.patch_namespaced_deployment(
                        name=DEPLOYMENT_NAME,
                        namespace=namespace,
                        body={
                            "spec": {
                                "template": {
                                    "metadata": {
                                        "annotations": {
                                            "self-healed-at": str(time.time())
                                        }
                                    }
                                }
                            }
                        },
                    )

                    print("Self-healing action completed.")
                    cooldown_active = True
                    print(f"Cooldown for {cooldown_seconds}s (risk={risk_level})")

                    signature = result.get("signature")

                    print(f"Waiting {HEAL_EVAL_DELAY_SEC}s to evaluate heal outcome...")
                    time.sleep(HEAL_EVAL_DELAY_SEC)

                    heal_success = evaluate_heal(v1=v1, namespace=namespace, pod_name=pod.metadata.name, container_name=status.name, before_restart_count=restart_count)
                    
                    if signature:
                        outcome = evaluate_heal_outcome(pod, status, signature)
                        print(f"Heal evaluation outcome: {outcome}")

                    if heal_success:
                        print("Heal evaluation: SUCCESS")
                    else:
                        print("Heal evaluation: FAILED")
                        
                #heal_intent = {
                #    "signature": result.get("signature"),
                #    "timestamp": time.time(),
                #    "pod_uid": pod_uid,
                #    "deployment": deployment
                #}

            # memory exhaustion intentionally never auto-healed
            elif failure_type == "MEMORY_EXHAUSTION":
                action = "observe_memory_issue"
                print("Memory issue detected — observed only.")

            else:
                action = "ignored_unknown_failure"
                print("Unknown failure type — ignored.")

            # escalation to freeze transition
            if (escalation_level == ESCALATION_NOTIFY and action != "restart_deployment" and not correlated and deployment not in deployment_freeze_state and risk_level != "HIGH"):
                record = freeze_state.get(pod_uid, {"count": 0, "until": None})

                count = record.get("count", 0) + 1
                record["count"] = count

                if count >= FREEZE_AFTER_ESCALATIONS:
                    freeze_until = now + FREEZE_DURATION_SEC
                    freeze_state[pod_uid] = {
                        "count": 0,
                        "until": freeze_until
                    }
                    escalation_level = ESCALATION_FREEZE
                    print(f"Entering FREEZE mode for the pod {pod.metadata.name}.")
                else:
                    freeze_state[pod_uid] = record


            DecisionRecord(
                timestamp=datetime.utcnow().isoformat(),
                namespace=pod.metadata.namespace,
                pod=pod.metadata.name,
                container=status.name,
                failure_type=failure_type,
                evidence=evidence,
                action=action,
                confidence=confidence,
                cooldown=cooldown_active,
                observed_only=observed_only,
                escalation_level=escalation_level,
                risk_level=risk_level,
                explanation=explanation.to_dict()
            ).emit()


if __name__ == "__main__":
    main()
