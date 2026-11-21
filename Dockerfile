FROM python:3.12-slim
WORKDIR /app
ENV PYTHONUNBUFFERED=1 PYTHONPATH=/app PITWALL_DATA_DIR=/app/data/fixtures PORT=8000
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY backend ./backend
COPY data/generate_fixtures.py ./data/generate_fixtures.py
COPY harbor_eval ./harbor_eval
# Deterministic fixtures are baked into the image (instant offline start).
RUN python data/generate_fixtures.py > /dev/null
CMD ["sh", "-c", "uvicorn backend.api:app --host 0.0.0.0 --port ${PORT}"]
