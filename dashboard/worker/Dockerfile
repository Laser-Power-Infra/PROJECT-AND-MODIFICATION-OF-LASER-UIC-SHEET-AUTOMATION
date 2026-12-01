# build context = project root (needs db/ for migrations)
FROM python:3.12-slim
WORKDIR /app
ENV PYTHONUNBUFFERED=1 TZ=Asia/Kolkata MIGRATIONS_DIR=/app/db/migrations SECRETS_DIR=/app/secrets
RUN apt-get update && apt-get install -y --no-install-recommends tzdata && rm -rf /var/lib/apt/lists/*
COPY worker/requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY worker/pmd ./pmd
COPY db ./db
CMD ["python", "-m", "pmd.main"]
