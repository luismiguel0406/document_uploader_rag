#!/bin/sh

set -e

if [ "$1" = "gunicorn" ]; then

    echo "Recieved command: $1"

    echo "1/2 Applying migrations..."
    python manage.py migrate --noinput

    echo "2/2 Verifying/Creating Super user..."
    python manage.py shell -c "
import os
from django.contrib.auth import get_user_model

username = os.environ.get('DJANGO_SUPERUSER_USERNAME')
email = os.environ.get('DJANGO_SUPERUSER_EMAIL')
password = os.environ.get('DJANGO_SUPERUSER_PASSWORD')

User = get_user_model()

if not password:
    print('⚠️ Warning: DJANGO_SUPERUSER_PASSWORD not defined.')
elif not User.objects.filter(username=username).exists():
    User.objects.create_superuser(username, email, password)
    print(f'Superuser \"{username}\" created succesfully.')
else:
    print(f'user \"{username}\" already exists, skipping step.')
"
    echo "🚀 Initialization completed. Launching Gunicorn..."
fi
echo "Executing command: $@"
exec "$@"