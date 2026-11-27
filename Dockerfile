FROM python:3.12-slim

WORKDIR /app
RUN apt-get update && apt-get install -y --no-install-recommends libglib2.0-0 libgl1 && rm -rf /var/lib/apt/lists/*

COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt

COPY . .
RUN mkdir -p /var/data /app/.tile_cache

ENV PORT=8089
ENV HOST=0.0.0.0
ENV HVAC_PERSISTENT_DIR=/var/data

EXPOSE 8089
CMD ["python", "server.py"]
