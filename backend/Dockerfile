# Same image locally (docker compose --profile app) and on ECS. Build context: repo root.
FROM python:3.13-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /app
COPY backend/requirements.txt backend/requirements.txt
RUN pip install --no-cache-dir -r backend/requirements.txt
COPY core core
RUN pip install --no-cache-dir --no-deps -e core
COPY backend backend
WORKDIR /app/backend
RUN SECRET_KEY=build DATABASE_URL=sqlite:///tmp/x python manage.py collectstatic --noinput
EXPOSE 8000
# gthread workers: the /api/stream/ server-sent-events endpoint holds a thread per open browser tab
CMD ["sh", "-c", "python manage.py migrate --noinput && gunicorn dolly_backend.wsgi -b 0.0.0.0:8000 -k gthread -w 2 --threads 16 --timeout 0"]
