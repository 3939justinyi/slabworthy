FROM python:3.13-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

WORKDIR /app

# Installed before the code is copied so this layer is cached between builds.
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
# OpenCV loads system libraries only when imported. If the slim image lacks
# one, fail the build here rather than on the live site.
RUN python -c "import cv2, numpy, PIL.Image; print('OpenCV', cv2.__version__)"

COPY . .

# Settings require these two to import. The placeholders exist only for this
# command and are not stored in the image's environment.
RUN SECRET_KEY=build-only DATABASE_URL=sqlite:///:memory: \
    python manage.py collectstatic --noinput

RUN useradd --create-home app
USER app

# Railway sets PORT; 8000 is the local default. Threads let a slow photo upload
# run without blocking other requests or hitting gunicorn's 30 second timeout.
CMD ["sh", "-c", "exec gunicorn config.wsgi:application --bind 0.0.0.0:${PORT:-8000} --threads 4"]
