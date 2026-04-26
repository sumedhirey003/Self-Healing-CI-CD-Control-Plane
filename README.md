# 🚀 AI-Driven Self-Healing Kubernetes Platform

An intelligent, event-driven self-healing system built on Kubernetes that detects application failures, reasons about them, and takes **safe, risk-aware automated recovery actions** with a feedback-based learning loop.

---

## 📌 Overview

This project simulates a real-world **platform engineering problem**:

> “How can systems automatically recover from failures without causing more damage?”

Instead of blindly restarting services, this system:

- Observes failures in real time
- Classifies root causes
- Evaluates risk before acting
- Applies controlled remediation
- Learns from past outcomes

---

## 🧠 Key Features

- 🔍 **Real-time Kubernetes Event Monitoring**
- 🧩 **Failure Classification Engine**
- ⚖ **Confidence-based Decision Making**
- 🚦 **Risk-aware Action System (LOW / MEDIUM / HIGH)**
- ❄ **Multi-layer Safety Controls**
  - Per-pod cooldown
  - Global rate limiting
  - Freeze mode

- 🔁 **Self-learning via Heal Evaluator**
- 📖 **Structured Decision Logging (Decision Journal)**
- 🧾 **Explainable Reasoning for each action**

---

## 🏗 Architecture

![architecture](img/architecture.png)

### Flow:

1. **Event Watcher**
   - Watches pod lifecycle events using Kubernetes Watch API

2. **Reasoning Engine**
   - Classifies failure types:
     - `APPLICATION_CRASHED`
     - `MEMORY_EXHAUSTION`
     - `UNKNOWN_FAILURE`

   - Assigns confidence score

3. **Decision Engine**
   - Evaluates:
     - Confidence
     - Repeat failures
     - Correlation across pods
     - Risk level

4. **Safety Layer**
   - Prevents harmful automation:
     - Cooldowns
     - Freeze mode
     - Global rate limiting

5. **Action Executor**
   - Performs controlled remediation:
     - Reset config
     - Restart deployment

6. **Heal Evaluator**
   - Verifies if healing worked
   - Tracks success/failure
   - Feeds back into reasoning

---

## ⚙ Tech Stack

- **Kubernetes** (Kind for local, EKS-ready)
- **Python**
  - Kubernetes Python Client

- **Docker**
- **YAML (K8s manifests)**
- Event-driven architecture

---

## 📂 Project Structure

```
.
├── app/
│   └── main.py                  # Flask app with health endpoint
│
├── healer/
│   ├── self_heal.py            # Core control loop (watch + act)
│   ├── reasoning.py            # Failure classification logic
│   ├── heal_evaluator.py       # Learning system (success/failure tracking)
│   ├── decision_journal.py     # Structured logging
│   ├── explanation.py          # Explainable decisions
│
├── k8s/
│   ├── deployment.yaml
│   ├── configmap.yaml
│   ├── self-healer-deployment.yaml
│   ├── healer-rbac.yaml
│   ├── kind-config.yaml
│
├── docker/
│   └── Dockerfile
│
├── docs/
│   ├── architecture.png
│   ├── system-running.png
│   ├── failure-detection.png
│   └── self-healing.png
```

---

## 🔁 How It Works

### Step 1: Observe

- Watches pod events continuously

### Step 2: Analyze

- Builds failure signature
- Calculates confidence score

### Step 3: Decide

- Uses dynamic threshold
- Evaluates risk level
- Checks:
  - Repeat failures
  - Correlation
  - Historical outcomes

### Step 4: Act

- Only triggers if:
  - Confidence ≥ threshold
  - Risk is acceptable

### Step 5: Learn

- Tracks:
  - Successful heals
  - Failed heals

- Penalizes bad patterns over time

---

## 🛡 Safety Mechanisms

| Mechanism              | Purpose                        |
| ---------------------- | ------------------------------ |
| Cooldown               | Prevent rapid repeated actions |
| Global Rate Limit      | Avoid restart storms           |
| Freeze Mode            | Stop repeated failures         |
| Risk-based suppression | Avoid dangerous recovery       |
| Namespace opt-in       | Safe control boundary          |

---

## 🧠 Learning System

- Tracks heal outcomes per failure signature
- Automatically:
  - Reduces confidence for failing patterns
  - Increases trust for successful ones

- Prevents repeated bad recovery actions

---

## 📸 Demo & Outputs

### ✅ System Running Normally

![system-running](img/system-running.png)

---

### ⚠ Failure Detection (CrashLoopBackOff)

![failure-detection](img/failure-detection.png)

---

### 🔁 Self-Healing Decision & Evaluation

![self-healing](img/self-healing.png)

---

## 🧪 Running Locally (Kind)

### 1. Create Cluster

```bash
kind create cluster --name self-heal --config k8s/kind-config.yaml
```

### 2. Load Images

```bash
kind load docker-image flask-app:latest --name self-heal
kind load docker-image self-healer:latest --name self-heal
```

### 3. Deploy

```bash
kubectl create namespace dev
kubectl label namespace dev self-heal=enabled

kubectl apply -n dev -f k8s/
```

---

### 4. Trigger Failure

```bash
kubectl apply -f k8s/configmap.yaml
kubectl rollout restart deployment flask-app -n dev
```

---

### 5. Observe System Behavior

```bash
kubectl logs -n dev deploy/self-healer -f
```

---

## 📊 Example Output

```
Failure detected | type=APPLICATION_CRASHED | confidence=0.80
Decision_context | threshold met
Action: restart_deployment

Heal evaluation: SUCCESS
```

---

## 🚀 What This Project Demonstrates

- Real-world **platform engineering thinking**
- Kubernetes **operator-style design**
- **Safe automation under uncertainty**
- **Feedback-driven systems (learning loop)**
- Observability + explainability

---

## 📈 Future Improvements

- Prometheus + Grafana dashboards
- Alerting (Slack / Email)
- ML-based failure prediction
- Multi-cluster support
- OpenTelemetry tracing

---

## 👨💻 Author

**Sumedh Hirey**

DevOps | Cloud | Kubernetes | Platform Engineering

---
