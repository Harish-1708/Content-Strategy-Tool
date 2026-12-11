# The write API on Google Cloud Run (free tier, scale to zero). Build from the REPOSITORY ROOT:  docker build -f cloudrun/write-api/Dockerfile .
FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1
WORKDIR /app
COPY requirements.txt .
RUN pip install -r requirements.txt
COPY contentintel ./contentintel
COPY cloudrun/write-api/server.py ./server.py
COPY sheets.yaml* ./
CMD ["python", "server.py"]
