"""Render and send one email from templates in notifications/templates/notifications/email/.

Each email has two templates:  <name>_subject.txt (one line)  and  <name>.txt (body).
The HTML version is the text body with line breaks, so one template covers both.
"""
from django.conf import settings
from django.core.mail import EmailMultiAlternatives
from django.template.loader import render_to_string
from django.utils.html import linebreaks

TEMPLATE_DIR = "notifications/email"


def send_email(to, name, context):
    """Send the `name` email to one address. Returns the number of emails sent (0 or 1)."""
    if not to:
        return 0
    context = {"site_name": "Marketplace", "frontend_url": settings.FRONTEND_URL, **context}
    subject = render_to_string(f"{TEMPLATE_DIR}/{name}_subject.txt", context).strip().replace("\n", " ")
    body = render_to_string(f"{TEMPLATE_DIR}/{name}.txt", context).strip()
    message = EmailMultiAlternatives(subject=subject, body=body, from_email=settings.DEFAULT_FROM_EMAIL, to=[to])
    message.attach_alternative(linebreaks(body), "text/html")
    return message.send()
