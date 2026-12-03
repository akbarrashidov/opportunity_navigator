#!/bin/sh
# Web container: migrate, collect static, run the idempotent bootstrap, then serve.
set -e
python manage.py migrate --noinput
python manage.py collectstatic --noinput >/dev/null
if [ "${AUTO_BOOTSTRAP:-0}" = "1" ]; then
  python manage.py bootstrap
fi
exec gunicorn config.wsgi:application --bind 0.0.0.0:8000 --workers ${WEB_WORKERS:-3} --timeout 120 --access-logfile -
