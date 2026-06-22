# The search-typeahead app image. The SQLite DB is baked in from the bundled
# dataset, so the container is self-contained (no host DB or volume needed).
FROM python:3.12-slim

WORKDIR /app

RUN pip install --no-cache-dir fastapi "uvicorn[standard]" redis

COPY backend ./backend
COPY frontend ./frontend

# Build the 1.2M-row SQLite DB from the AOL dataset, then drop the dataset to
# keep the image lean -- only the built DB is needed at runtime.
RUN python -m backend.db.ingest --dataset aol-full --rebuild \
    && rm -rf backend/analysis

EXPOSE 8000

CMD ["uvicorn", "backend.app:app", "--host", "0.0.0.0", "--port", "8000"]
