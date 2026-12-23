"""Rate limits on the routes people could abuse: guessing passwords and link codes, mass sign-ups, flooding
someone's inbox with reset emails, and creating organizations by the hundred.

Keyed by the client's address, and for sign-in and forgot-password also by the email (lowercased),
so neither spreading guesses over many addresses nor over many emails gets around them. Unknown
emails are counted exactly like known ones: a 429 never tells you whether an account exists.
"""

import math
import uuid

from src.core.errors import TooManyRequests
from src.core.rate_limit import Limit, RateLimiter

MINUTE = 60
HOUR = 60 * MINUTE

SIGN_IN_PER_IP = Limit(hits=10, seconds=MINUTE)
SIGN_IN_PER_EMAIL = Limit(hits=5, seconds=MINUTE)
SIGN_UP_PER_IP = Limit(hits=20, seconds=HOUR)
FORGOT_PASSWORD_PER_IP = Limit(hits=20, seconds=HOUR)
FORGOT_PASSWORD_PER_EMAIL = Limit(hits=5, seconds=HOUR)
RESET_PASSWORD_PER_IP = Limit(hits=20, seconds=HOUR)
# The only thing a computer without a token can do (ADR 0052).
USE_LINK_CODE_PER_IP = Limit(hits=10, seconds=MINUTE)
# The link that confirms a daily email goes to an address nobody has proved is theirs.
CONFIRM_EMAIL_PER_ADDRESS = Limit(hits=3, seconds=24 * HOUR)
# Each makes the server call an address a browser gave (ADR 0048).
SWITCH_ON_PUSH_PER_USER = Limit(hits=30, seconds=HOUR)
TRY_PUSH_PER_USER = Limit(hits=6, seconds=10 * MINUTE)
# Signed in, so per person: plenty for setting up a few teams, not for filling the database.
CREATE_ORG_PER_USER = Limit(hits=5, seconds=HOUR)


def _wait_text(seconds: int) -> str:
    minutes = math.ceil(seconds / MINUTE)
    if minutes < 60:
        return "1 minute" if minutes == 1 else f"{minutes} minutes"
    hours = math.ceil(minutes / 60)
    return "1 hour" if hours == 1 else f"{hours} hours"


def _check(limiter: RateLimiter, *checks: tuple[str, Limit], what: str = "Too many attempts.") -> None:
    wait = limiter.hit(*checks)
    if wait is not None:
        raise TooManyRequests(f"{what} Try again in {_wait_text(wait)}.", retry_after_seconds=wait)


def sign_in(limiter: RateLimiter, *, ip: str, email: str) -> None:
    _check(limiter, (f"sign-in:ip:{ip}", SIGN_IN_PER_IP), (f"sign-in:email:{email.lower()}", SIGN_IN_PER_EMAIL))


def sign_up(limiter: RateLimiter, *, ip: str) -> None:
    _check(limiter, (f"sign-up:ip:{ip}", SIGN_UP_PER_IP))


def forgot_password(limiter: RateLimiter, *, ip: str, email: str) -> None:
    _check(
        limiter,
        (f"forgot:ip:{ip}", FORGOT_PASSWORD_PER_IP),
        (f"forgot:email:{email.lower()}", FORGOT_PASSWORD_PER_EMAIL),
    )


def reset_password(limiter: RateLimiter, *, ip: str) -> None:
    _check(limiter, (f"reset:ip:{ip}", RESET_PASSWORD_PER_IP))


def use_link_code(limiter: RateLimiter, *, ip: str) -> None:
    _check(limiter, (f"link-code:ip:{ip}", USE_LINK_CODE_PER_IP))


def create_org(limiter: RateLimiter, *, user_id: uuid.UUID) -> None:
    what = "You've created a lot of organizations just now."
    _check(limiter, (f"create-org:user:{user_id}", CREATE_ORG_PER_USER), what=what)


def confirm_daily_email(limiter: RateLimiter, *, email: str) -> None:
    what = "We already sent you a few links to confirm your address: look in your inbox, and in spam."
    _check(limiter, (f"confirm-daily:email:{email.lower()}", CONFIRM_EMAIL_PER_ADDRESS), what=what)


def switch_on_push(limiter: RateLimiter, *, user_id: uuid.UUID) -> None:
    _check(limiter, (f"push-on:user:{user_id}", SWITCH_ON_PUSH_PER_USER))


def try_push(limiter: RateLimiter, *, user_id: uuid.UUID) -> None:
    what = "You've sent yourself a few already."
    _check(limiter, (f"push-try:user:{user_id}", TRY_PUSH_PER_USER), what=what)
