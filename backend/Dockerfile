
FROM python:3.12-slim

RUN apt-get update \
 && apt-get install -y --no-install-recommends \
    ffmpeg \
    fonts-noto-core \
    fonts-noto-cjk \
    curl \
    ca-certificates \
 && rm -rf /var/lib/apt/lists/*

WORKDIR /srv

COPY requirements.txt .

RUN pip install --no-cache-dir -r requirements.txt

COPY . .

RUN useradd -m hoang \
 && mkdir -p /data /models/hf \
 && chown -R hoang /data /models/hf

USER hoang

ENV DATA_DIR=/data \
    HF_HOME=/models/hf

EXPOSE 10000

HEALTHCHECK CMD curl -fsS http://localhost:${PORT:-10000}/api/status || exit 1

CMD ["sh", "-c", "uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-10000}"]
