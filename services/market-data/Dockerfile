FROM python:3.12-slim
WORKDIR /app
ARG MARKET_INSTALL_YAHOO=false
COPY pyproject.toml .
COPY src ./src
RUN if [ "$MARKET_INSTALL_YAHOO" = "true" ]; then \
      pip install --no-cache-dir '.[yahoo]'; \
    else \
      pip install --no-cache-dir .; \
    fi
RUN useradd -r -u 10001 market
USER market
EXPOSE 8000
CMD ["uvicorn","market_data.api:app","--host","0.0.0.0","--port","8000","--workers","1"]
