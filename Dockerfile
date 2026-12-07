FROM python:3.13-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

WORKDIR /app

# Installed before the code is copied so this layer is cached between builds.
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY . .

# Settings require these two to import. The placeholders exist only for this
# command and are not stored in the image's environment.
RUN SECRET_KEY=build-only DATABASE_URL=sqlite:///:memory: \
    python manage.py collectstatic --noinput

RUN useradd --create-home app
USER app

# Railway sets PORT; 8000 is the local default.
CMD ["sh", "-c", "exec gunicorn config.wsgi:application --bind 0.0.0.0:${PORT:-8000}"]
