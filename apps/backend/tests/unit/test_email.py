"""Email senders: SMTP against a real local socket, Resend against a stub
transport, and what production requires of the settings."""

from __future__ import annotations

import json
import socketserver
import threading
from email import message_from_bytes, policy

import httpx
import pytest

from comi_core.production import problems
from comi_core.settings import Settings
from comi_worker.outbox import ResendSender, SendError, SmtpSender, get_sender

from .test_hardening import _prod

MAIL = {"to": "owner@acme.test", "subject": "Weekly\r\nBcc: victim@x.test", "text": "Prix: 29 €", "html": "<p>29 €</p>",
        "message_id": "0b7c"}


class SmtpStub(socketserver.ThreadingTCPServer):
    allow_reuse_address = daemon_threads = True

    def __init__(self, refuse: bool = False) -> None:
        self.refuse, self.received, self.commands = refuse, [], []
        super().__init__(("127.0.0.1", 0), SmtpHandler)


class SmtpHandler(socketserver.StreamRequestHandler):
    def handle(self) -> None:
        def say(line: str) -> None:
            self.wfile.write(line.encode() + b"\r\n")

        say("220 stub")
        while line := self.rfile.readline():
            command = line.decode().strip()
            self.server.commands.append(command)
            verb = command.split(" ")[0].upper()
            if verb == "EHLO":
                say("250-stub")
                say("250 AUTH PLAIN")
            elif verb == "AUTH":
                say("235 ok")
            elif verb == "RCPT" and self.server.refuse:
                say("550 no such user owner@acme.test")
            elif verb == "DATA":
                say("354 go")
                data = b""
                while (part := self.rfile.readline()) != b".\r\n":
                    data += part
                self.server.received.append(data)
                say("250 ok")
            elif verb == "QUIT":
                say("221 bye")
                return
            else:
                say("250 ok")


@pytest.fixture
def smtp():
    servers = []

    def start(**kw):
        server = SmtpStub(**kw)
        threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True).start()
        servers.append(server)
        s = Settings(outbox_sender="smtp", email_from="compeior <hello@compeior.test>", email_reply_to="help@compeior.test",
                     smtp_host="127.0.0.1", smtp_port=server.server_address[1], smtp_security="none",
                     smtp_username="user", smtp_password="secret")
        return server, get_sender(s)

    yield start
    for server in servers:
        server.shutdown()
        server.server_close()


def test_smtp_delivers_text_and_html(smtp):
    server, sender = smtp()
    sender.send("brief.weekly", MAIL)
    [raw] = server.received
    m = message_from_bytes(raw, policy=policy.default)
    assert m["From"] == "compeior <hello@compeior.test>" and m["To"] == "owner@acme.test"
    assert m["Subject"] == "Weekly Bcc: victim@x.test" and m["Bcc"] is None  # no header injection
    assert m["Reply-To"] == "help@compeior.test" and m["Message-ID"] == "<0b7c@compeior.test>"
    assert "29 €" in m.get_body(("plain",)).get_content() and "<p>29 €</p>" in m.get_body(("html",)).get_content()
    assert any(c.startswith("AUTH") for c in server.commands)
    sender.send("support.contact", {**MAIL, "reply_to": "ann@x.test"})
    assert message_from_bytes(server.received[1])["Reply-To"] == "ann@x.test"


def test_smtp_refusal_does_not_leak_the_address(smtp):
    _server, sender = smtp(refuse=True)
    with pytest.raises(SendError, match="refused") as exc:
        sender.send("invite.created", MAIL)
    assert "acme.test" not in str(exc.value) and "550" in str(exc.value)


def test_smtp_never_falls_back_to_plain_text(smtp):
    server, _ = smtp()
    sender = SmtpSender(Settings(email_from="a@b.test", smtp_host="127.0.0.1", smtp_port=server.server_address[1]))
    with pytest.raises(Exception, match="STARTTLS"):
        sender.send("t", MAIL)
    assert server.received == []


def test_resend_request_and_errors():
    seen = []

    def answer(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        if len(seen) > 1:
            return httpx.Response(403, json={"name": "validation_error", "message": "owner@acme.test is not allowed"})
        return httpx.Response(200, json={"id": "1"})

    s = Settings(outbox_sender="resend", email_from="compeior <hello@compeior.test>", resend_api_key="re_test")
    sender = ResendSender(s, transport=httpx.MockTransport(answer))
    sender.send("t", MAIL)
    body = json.loads(seen[0].content)
    assert str(seen[0].url) == "https://api.resend.com/emails" and seen[0].headers["authorization"] == "Bearer re_test"
    assert seen[0].headers["idempotency-key"] == "0b7c"
    assert body["to"] == ["owner@acme.test"] and "\n" not in body["subject"] and "reply_to" not in body
    with pytest.raises(SendError, match="403 validation_error") as exc:
        sender.send("t", MAIL)
    assert "acme" not in str(exc.value)


def test_incomplete_email_settings_are_named():
    with pytest.raises(ValueError, match="COMI_EMAIL_FROM.*COMI_SMTP_HOST"):
        get_sender(Settings(outbox_sender="smtp"))
    smtp = {"outbox_sender": "smtp", "email_from": "compeior <hello@compeior.test>", "smtp_host": "smtp.x.test",
            "team_email": "team@compeior.test"}
    assert problems(_prod(**smtp)) == []
    for change, name in (({"team_email": ""}, "TEAM_EMAIL"), ({"smtp_security": "none"}, "SMTP_SECURITY"),
                         ({"outbox_sender": "resend"}, "RESEND_API_KEY"), ({"outbox_sender": "pigeon"}, "OUTBOX_SENDER"),
                         ({"email_from": "compeior"}, "EMAIL_FROM")):
        found = problems(_prod(**{**smtp, **change}))
        assert len(found) == 1 and name in found[0], (change, found)
