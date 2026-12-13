# Backend image: API, Celery workers and beat share it (BRD Section 9).
FROM python:3.12-slim-bookworm

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

# Tesseract with English and Urdu for scanned PDFs (TR-03, KB-08); curl for health checks;
# ffmpeg to split call recordings for Whisper (AA-05); LibreOffice Writer for DOCX to PDF (AA-06).
RUN apt-get update \
    && apt-get install -y --no-install-recommends tesseract-ocr tesseract-ocr-eng \
       tesseract-ocr-urd curl ffmpeg libreoffice-writer-nogui fonts-dejavu-core \
    && rm -rf /var/lib/apt/lists/*

RUN useradd --create-home --uid 1000 app && mkdir -p /data/files && chown -R app:app /data
WORKDIR /app

COPY pyproject.toml ./
# Install dependencies first (cached layer), then the code.
RUN python -c "import tomllib; d = tomllib.load(open('pyproject.toml', 'rb')); open('/tmp/requirements.txt', 'w').write(chr(10).join(d['project']['dependencies']))" \
    && pip install -r /tmp/requirements.txt

COPY --chown=app:app . .
USER app

EXPOSE 8000
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--workers", "2", \
     "--proxy-headers", "--forwarded-allow-ips", "*"]
