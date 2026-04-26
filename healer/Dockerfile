FROM python:3.11-slim

WORKDIR /app

RUN pip install --no-cache-dir kubernetes

COPY healer/self_heal.py /app/self_heal.py
COPY healer/reasoning.py /app/reasoning.py
COPY healer/decision_journal.py /app/decision_journal.py
COPY healer/explanation.py /app/explanation.py
COPY healer/heal_evaluator.py /app/heal_evaluator.py 

CMD ["python", "-u", "/app/self_heal.py"]