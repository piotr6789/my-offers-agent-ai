FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

WORKDIR /app
COPY pyproject.toml ./
COPY src ./src
RUN pip install --no-cache-dir .

# SQLite database lives on a mounted volume, not inside the image.
ENV DB_PATH=/app/data/offers.db
VOLUME ["/app/data"]

ENTRYPOINT ["offers-agent"]
CMD ["--help"]
