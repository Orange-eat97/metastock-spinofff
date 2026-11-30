FROM python:3.12.11-slim-bookworm
WORKDIR /app
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=/app/src EVALUATION_LOCKFILE=/app/requirements.lock
ARG BUILD_ID=local-unversioned
ENV EVALUATION_BUILD_ID=$BUILD_ID
COPY requirements.lock .
RUN pip install --no-cache-dir -r requirements.lock && pip check
COPY src ./src
COPY migrations ./migrations
RUN useradd --create-home --uid 10001 evaluation
USER evaluation
EXPOSE 8000
HEALTHCHECK --interval=15s --timeout=5s --start-period=15s CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/health/ready',timeout=3)"
CMD ["uvicorn", "evaluation.api.routes:app", "--host", "0.0.0.0", "--port", "8000", "--workers", "1", "--no-access-log"]
