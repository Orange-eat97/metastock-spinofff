FROM python:3.12-slim
WORKDIR /app
COPY pyproject.toml requirements.lock ./
COPY src ./src
COPY examples ./examples
RUN pip install --no-cache-dir -r requirements.lock && pip install --no-cache-dir --no-deps . && pip check
ENV PYTHONPATH=/app/src PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1
RUN useradd --create-home --uid 10001 coordinator
USER coordinator
ENTRYPOINT ["python", "-m", "coordinator"]

