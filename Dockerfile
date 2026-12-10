FROM python:3.11-slim
WORKDIR /app
COPY . .
ENV PYTHONPATH=/app/src PYTHONDONTWRITEBYTECODE=1
CMD ["python3", "-m", "gainbench", "serve", "--host", "0.0.0.0"]
