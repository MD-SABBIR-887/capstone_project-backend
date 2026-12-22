"""Celery app: background jobs (emails, payouts, expiries).

Run a worker (needs Redis):  celery -A core worker -l info      (on Windows add:  -P solo)
In development, CELERY_TASK_ALWAYS_EAGER=True in .env runs tasks right away, without Redis or a worker.
"""
import os

from celery import Celery

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "core.settings")

app = Celery("core")
app.config_from_object("django.conf:settings", namespace="CELERY")
app.autodiscover_tasks()
