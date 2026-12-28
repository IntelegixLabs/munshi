FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

# Run as a normal user. /data/uploads holds private bill files and is a named volume in Compose.
RUN useradd --create-home --uid 1000 app \
    && mkdir -p /app /data/uploads \
    && chown -R app:app /app /data

WORKDIR /app

COPY requirements.txt .
RUN pip install -r requirements.txt \
    && pip uninstall -y opencv-python \
    && pip install --no-deps --force-reinstall opencv-python-headless

COPY --chown=app:app . .

USER app

EXPOSE 8000

# No migrations or seeds run here. Run them from this folder (backend/) with
# `docker compose exec backend ...`.
# Build context is this folder, as set in docker-compose.yml (context: ., dockerfile: Dockerfile).
# Settings come from backend/.env, which Compose passes as environment variables; the file itself
# is kept out of the image by .dockerignore.
# Auto-reload only in development; Compose mounts this folder (backend/) over /app.
CMD ["sh", "-c", "if [ \"$APP_ENV\" = \"development\" ]; then exec uvicorn app.main:app --host 0.0.0.0 --port 8000 --reload; else exec uvicorn app.main:app --host 0.0.0.0 --port 8000; fi"]
