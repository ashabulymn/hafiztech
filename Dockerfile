FROM python:3.11-slim
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY . .
ENV HAFIZTECH_DB=/app/data/hafiztech.db
ENV HAFIZTECH_HOST=0.0.0.0
ENV HAFIZTECH_PORT=8000
RUN mkdir -p /app/data
EXPOSE 8000
CMD ["sh", "-c", "uvicorn app.main:app --host ${HAFIZTECH_HOST:-0.0.0.0} --port ${HAFIZTECH_PORT:-8000}"]
