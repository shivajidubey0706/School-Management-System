FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt && useradd --create-home school
COPY . .
RUN DATA_DIR=/tmp/build-school python manage.py collectstatic --noinput && rm -rf /tmp/build-school && mkdir -p /var/lib/school && chown school:school /var/lib/school
USER school
ENV DATA_DIR=/var/lib/school SCHOOL_PRODUCTION=1
EXPOSE 8000
CMD ["sh","-c","python manage.py migrate --noinput && exec gunicorn --workers 2 --threads 4 --timeout 60 --bind 0.0.0.0:8000 config.wsgi:application"]
