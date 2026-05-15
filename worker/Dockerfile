FROM python:3.12-slim
WORKDIR /app
RUN apt-get update && apt-get install -y gcc libpq-dev && rm -rf /var/lib/apt/lists/*
COPY backend/requirements.txt /tmp/backend-req.txt
COPY worker/requirements.txt /tmp/worker-req.txt
RUN pip install --no-cache-dir -r /tmp/backend-req.txt -r /tmp/worker-req.txt
COPY backend/app app/
COPY worker/ worker/
COPY shared/ shared/
CMD ["python", "-m", "worker.main"]
