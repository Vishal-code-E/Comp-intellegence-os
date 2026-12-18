"""Public contact form. Messages are stored in the outbox for the team; email
delivery is not built yet, so the answer says "received", never "sent"."""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, Request
from sqlalchemy.orm import Session

from comi_contracts.workspace import ContactAccepted, ContactIn
from comi_core.models import Outbox
from comi_core.settings import get_settings
from comi_api import ratelimit
from comi_api.deps import Principal, get_session, optional_principal
from comi_api.security import normalize_email

router = APIRouter(prefix="/v1", tags=["support"])


@router.post("/contact", response_model=ContactAccepted, status_code=202)
def contact(body: ContactIn, request: Request, principal: Principal | None = Depends(optional_principal),
            db: Session = Depends(get_session)):
    """Accept a message from the public site (rate limited per client)."""
    s = get_settings()
    ratelimit.hit(s.contact_rate_per_ip, "contact:ip", ratelimit.client_ip(request))
    email = normalize_email(str(body.email))
    ratelimit.hit(s.contact_rate_per_ip, "contact:email", email)
    reference = uuid.uuid4()
    db.add(Outbox(
        topic="support.contact", dedup_key=f"contact:{reference}",
        payload={
            "reference": str(reference), "name": body.name.strip(), "email": email, "topic": body.topic,
            "message": body.message.strip(),
            "user_id": str(principal.user.id) if principal else None,
            "request_id": getattr(request.state, "request_id", None),
        },
    ))
    db.commit()
    return ContactAccepted(reference=reference)
