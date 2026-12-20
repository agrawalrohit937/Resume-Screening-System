FROM python:3.12-slim

# सिस्टम पैकेजेस - सिर्फ जरूरी टूल्स
RUN apt-get update && apt-get install -y \
    build-essential \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

COPY requirements.txt .

# 1. Python पैकेजेस इंस्टॉल करें
RUN pip install --no-cache-dir -r requirements.txt

# 2. Playwright Chromium ब्राउज़र और उसकी जरूरी Linux Dependencies इंस्टॉल करें
RUN playwright install --with-deps chromium

COPY . .

# Run migrations and start FastAPI on Azure's dynamic $PORT (default 10000)
CMD ["sh", "-c", "alembic upgrade head && uvicorn main:app --host 0.0.0.0 --port ${PORT:-10000}"]