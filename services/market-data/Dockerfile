FROM python:3.12-slim
WORKDIR /app
COPY pyproject.toml .
COPY src ./src
RUN pip install --no-cache-dir .
RUN useradd -r -u 10001 market
USER market
EXPOSE 8000
CMD ["uvicorn","market_data.api:app","--host","0.0.0.0","--port","8000","--workers","1"]
