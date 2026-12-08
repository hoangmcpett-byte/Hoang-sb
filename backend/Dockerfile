FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    DATA_DIR=/data \
    HOME=/home/hoangsub

RUN apt-get update && apt-get install -y --no-install-recommends ffmpeg \
    && rm -rf /var/lib/apt/lists/* \
    && groupadd --system hoangsub \
    && useradd --system --gid hoangsub --create-home --home-dir /home/hoangsub hoangsub

WORKDIR /srv
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY app ./app
RUN mkdir -p /data /home/hoangsub/.cache && chown -R hoangsub:hoangsub /data /srv /home/hoangsub

USER hoangsub
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s --start-period=60s --retries=3 \
  CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/health', timeout=3)"
CMD ["uvicorn","app.main:APP","--host","0.0.0.0","--port","8000","--proxy-headers"]
