FROM python:3.12-slim
WORKDIR /app
# backend/, data/ and requirements.txt are staged next to this Dockerfile by run_harbor.sh.
COPY requirements.txt /app/requirements.txt
RUN pip install --no-cache-dir -r requirements.txt
COPY backend /app/backend
COPY data /app/data
RUN python data/generate_fixtures.py > /dev/null
ENV MOCK_LLM=true PYTHONPATH=/app PITWALL_DATA_DIR=/app/data/fixtures
