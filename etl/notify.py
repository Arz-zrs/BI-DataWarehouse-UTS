import smtplib
from datetime import timedelta
from email.message import EmailMessage
from .config import (DW_DB, SMTP_HOST, SMTP_PORT, SMTP_USER, SMTP_PASS,
                     ALERT_EMAIL_TO, ALERT_EMAIL_FROM, ALERT_THROTTLE_MIN)
from .db import connect
from .util import now_local

ALERT_KEY = "system:last_alert"


def send_alert(subject, body):
    """Throttled to one email per ALERT_THROTTLE_MIN. Returns True if sent."""
    with connect(DW_DB) as c, c.cursor() as cur:
        cur.execute("SELECT last_watermark FROM etl.etl_watermark WHERE source_name = %s",
                    (ALERT_KEY,))
        row = cur.fetchone()
    last = row[0] if row else None
    now = now_local()
    if last and now - last < timedelta(minutes=ALERT_THROTTLE_MIN):
        print("alert throttled (already sent within window)")
        return False

    msg = EmailMessage()
    msg["Subject"] = subject
    msg["From"] = ALERT_EMAIL_FROM
    msg["To"] = ALERT_EMAIL_TO
    msg.set_content(body)
    with smtplib.SMTP(SMTP_HOST, SMTP_PORT, timeout=20) as s:
        if SMTP_USER:
            s.starttls()
            s.login(SMTP_USER, SMTP_PASS)
        s.send_message(msg)

    # Written directly, NOT via propose_watermark: alerts fire on failed runs,
    # and pending watermarks are only promoted on success.
    with connect(DW_DB, autocommit=True) as c, c.cursor() as cur:
        cur.execute("""INSERT INTO etl.etl_watermark (source_name, last_watermark)
                       VALUES (%s, %s)
                       ON CONFLICT (source_name) DO UPDATE
                         SET last_watermark = EXCLUDED.last_watermark, updated_at = now()""",
                    (ALERT_KEY, now))
    print(f"alert sent to {ALERT_EMAIL_TO}")
    return True