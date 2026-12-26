"""What BotDesk asks of Vercel, on a server whose worker sleeps (ADR 0061): switch the worker on and off, and set an
alarm for the next thing that's due. The only file in the API that knows `VERCEL_WORKER_TOKEN`. That token can put new
code on the server, so it's in no log, no error and no answer.

- Instances of a daemon: https://vercel.com/docs/rest-api/daemons/override-a-project-daemon-s-instance-counts
- Messages with a delay: https://vercel.com/docs/queues/api#sendmessage
"""

import asyncio
import math
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

import httpx

from src.core.config import Settings
from src.core.database import utcnow

API = "https://api.vercel.com"
QUEUES = "https://{region}.vercel-queue.com/api/v3/topic/{topic}"
WORKER = "worker"  # the daemon's name in vercel.json
ALARMS = "wake-worker"  # the topic in vercel.json; apps/web/src/app/queues/wake-worker hears it
PATIENCE_SECONDS = 5.0  # for each request
KEPT_AFTER = timedelta(hours=1)  # how long Vercel goes on trying to deliver an alarm that is due


class VercelTrouble(Exception):
    """Vercel said no, or nothing. The message never holds the token."""


class Vercel:
    def __init__(self, settings: Settings, transport: httpx.AsyncBaseTransport | None = None) -> None:
        self.settings = settings
        self.transport = transport  # tests put a fake server here

    async def run_workers(self, count: int) -> None:
        """How many workers there should be, from now on. Asking for the same number twice changes nothing."""
        settings = self.settings
        url = f"{API}/v1/projects/{settings.vercel_project_id}/daemons/{WORKER}/instances"
        params = {"teamId": settings.vercel_team_id} if settings.vercel_team_id else {}
        token = settings.vercel_worker_token.get_secret_value()
        await self._send("PUT", url, token, params=params, json={settings.vercel_region: count})

    async def set_alarm(self, at: datetime, *, mark: str | None = None) -> None:
        """Have the worker switched on at `at`, seven days ahead at most. Two alarms for the same minute are one. It
        can't be taken back. A message belongs to the deployment that sent it, and is heard by that one. `mark`: this
        one is a rehearsal, and whoever hears it hands the mark back (`jobs.sleep`)."""
        settings, version = self.settings, self.settings.vercel_deployment_id
        what = f"rehearse-{version}" if mark else "wake"
        # Vercel puts a fresh token in this file every few minutes.
        token = (await asyncio.to_thread(Path(settings.vercel_oidc_token_file).read_text, "utf-8")).strip()
        delay = max(0, math.ceil((at - utcnow()).total_seconds()))
        headers = {
            "Content-Type": "application/json",
            "Vqs-Deployment-Id": version,
            "Vqs-Delay-Seconds": str(delay),
            "Vqs-Retention-Seconds": str(delay + round(KEPT_AFTER.total_seconds())),
            "Vqs-Idempotency-Key": f"{what}-{at:%Y%m%d%H%M}",
        }
        alarm = {"due": at.isoformat()} | ({"mark": mark} if mark else {})
        url = QUEUES.format(region=settings.vercel_region, topic=ALARMS)
        await self._send("POST", url, token, headers=headers, json=alarm)

    async def _send(
        self, method: str, url: str, token: str, *, headers: dict[str, str] | None = None, **request: Any
    ) -> None:
        headers = {**(headers or {}), "Authorization": f"Bearer {token}"}
        try:
            async with httpx.AsyncClient(timeout=PATIENCE_SECONDS, transport=self.transport) as http:
                answer = await http.request(method, url, headers=headers, **request)
        except Exception as error:  # some of these quote the header they didn't like
            raise VercelTrouble(f"Vercel couldn't be reached ({type(error).__name__}).") from None
        if not answer.is_success:
            raise VercelTrouble(f"Vercel answered {answer.status_code}.")


def missing_to_wake(settings: Settings) -> list[str]:
    """The settings a server needs to switch its worker on and off, and doesn't have. An API asks this."""
    has = {
        "VERCEL_WORKER_TOKEN": settings.vercel_worker_token.get_secret_value(),
        "VERCEL_PROJECT_ID": settings.vercel_project_id,
        "VERCEL_REGION": settings.vercel_region,
        "WORKER_MODE=separate": settings.worker_mode == "separate",
        "DATABASE_URL (Postgres)": settings.uses_postgres,
    }
    return [name for name, value in has.items() if not value]


def missing_to_sleep(settings: Settings) -> list[str]:
    """And what the worker needs besides, to set an alarm."""
    has = {
        "VERCEL_DEPLOYMENT_ID": settings.vercel_deployment_id,
        "VERCEL_OIDC_TOKEN_FILE": settings.vercel_oidc_token_file,
    }
    return missing_to_wake(settings) + [name for name, value in has.items() if not value]
