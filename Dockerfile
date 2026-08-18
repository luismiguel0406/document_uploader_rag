FROM python:3.14.6-slim

ENV PYTHONDONTWRITEBYTECODE=1
ENV PYTHONUNBUFFERED=1

WORKDIR /app

RUN apt-get update && apt-get install --no-install-recommends -y \
   build-essential \
    libpq-dev \
    gcc \
    && rm -rf /var/lib/apt/lists/*


COPY requirements.txt /app/

RUN pip install --no-cache-dir -r requirements.txt

# Copy code to directory "app"
COPY . /app/

RUN python manage.py collectstatic --noinput

# creating a non-root user to run the application
RUN groupadd -r django && useradd -r -m -g django django

WORKDIR /app

RUN chown -R django:django /app /home/django

ENV HOME=/home/django

USER django

# Set the entrypoint script as executable
RUN chmod +x entrypoint.sh

ENTRYPOINT ["/app/entrypoint.sh"]