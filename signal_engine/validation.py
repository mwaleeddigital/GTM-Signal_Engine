"""Email validation: cheap local checks first, then the paid verifier.

Statuses:
  valid    safe to send
  risky    catch-all / accept-all domain or role address: call, don't email
  invalid  will bounce; never send
"""

from __future__ import annotations

import re
from functools import lru_cache

SYNTAX = re.compile(r"^[a-z0-9._%+'-]+@[a-z0-9.-]+\.[a-z]{2,}$", re.I)
ROLE = {"info", "sales", "admin", "hello", "contact", "office", "accounts", "support", "team", "enquiries"}
FREE = {"gmail.com", "yahoo.com", "hotmail.com", "outlook.com", "icloud.com", "proton.me"}
DISPOSABLE = {"mailinator.com", "10minutemail.com", "guerrillamail.com", "tempmail.com"}


@lru_cache(maxsize=4096)
def has_mx(domain: str, live: bool = False) -> bool:
    """MX lookup with dnspython when LIVE_DNS=1; otherwise trust reserved demo domains."""
    if not live:
        return domain.endswith(".example") or "." in domain
    try:
        import dns.resolver  # type: ignore

        return bool(dns.resolver.resolve(domain, "MX", lifetime=3))
    except Exception:
        return False


def validate(email: str, verifier=None, live_dns: bool = False) -> tuple[str, str]:
    email = (email or "").strip().lower()
    if not SYNTAX.match(email):
        return "invalid", "bad syntax"
    local, domain = email.split("@")
    if domain in DISPOSABLE:
        return "invalid", "disposable domain"
    if domain in FREE:
        return "risky", "free-mail address"
    if local in ROLE:
        return "risky", "role address"
    if not has_mx(domain, live_dns):
        return "invalid", "domain has no MX record"
    if verifier is None:
        return "risky", "not verified"
    result = verifier.verify(email)
    return {
        "deliverable": ("valid", "verifier: deliverable"),
        "accept_all": ("risky", "verifier: catch-all domain"),
        "undeliverable": ("invalid", "verifier: mailbox does not exist"),
    }.get(result, ("risky", f"verifier: {result}"))
