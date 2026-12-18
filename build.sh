#!/usr/bin/env bash
# Render build. Every step is safe to repeat and none deletes records.
set -o errexit -o pipefail

python -m pip install -r requirements.txt
python manage.py collectstatic --noinput
python manage.py migrate --noinput
python manage.py ensure_admin
case "${DEMO_DATA:-}" in
  website|full) python manage.py seed_school_demo ;;
  school) python manage.py seed_demo_school ;;
  *) echo "Demo data is off." ;;
esac
