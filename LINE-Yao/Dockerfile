# LINE-Yao bot for Render (Docker runtime). Build from this folder: docker build -t line-yao .
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PORT=8080 \
    STORE=postgres \
    SCHEDULER=cloud \
    LOCAL_DB=/tmp/line-yao

# Tesseract is the local fallback when Gemini cannot read a label.
RUN apt-get update \
    && apt-get install -y --no-install-recommends tesseract-ocr tesseract-ocr-eng tesseract-ocr-chi-tra \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY requirements.txt .
RUN pip install -r requirements.txt

COPY . .
RUN useradd --system --uid 10001 app
USER app

CMD exec uvicorn line_bot:app --host 0.0.0.0 --port "${PORT}" --no-access-log --proxy-headers
