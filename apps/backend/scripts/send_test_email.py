"""Send one email through the configured provider, to check the settings
before anybody depends on them. Touches no database.

  python scripts/send_test_email.py you@example.com
"""

from __future__ import annotations

import argparse
import sys
import uuid

from comi_core.settings import get_settings
from comi_worker import mail
from comi_worker.outbox import LogSender, get_sender


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("to")
    to = parser.parse_args().to
    settings = get_settings()
    try:
        sender = get_sender(settings)
    except ValueError as exc:
        sys.exit(str(exc))
    if sender is None or isinstance(sender, LogSender):
        sys.exit("no email provider is configured: set COMI_OUTBOX_SENDER to smtp or resend (docs/operations.md)")
    try:
        sender.send("test", {"to": to, "message_id": str(uuid.uuid4()), **mail.test_message()})
    except Exception as exc:  # noqa: BLE001 - shown to the operator
        sys.exit(f"not sent: {type(exc).__name__}: {exc}")
    print(f"accepted by {settings.outbox_sender}; check the inbox (and the spam folder) of {to}")


if __name__ == "__main__":
    main()
