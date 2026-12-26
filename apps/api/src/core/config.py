"""App settings, read from environment variables and `apps/api/.env`.

Every setting has a safe local default, so `pnpm dev:api` starts before you fill in `.env`.
`.env.example` explains each one.
"""

from functools import lru_cache
from typing import Literal

from pydantic import Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

# Who may create an account (SIGNUP_MODE); see `Settings.signup_mode`.
SignUpMode = Literal["open", "invite-only", "closed"]

# The largest voice note (voice_service.MAX_AUDIO_BYTES, the providers' own limit) and the room a
# request needs around its largest upload; together they set the default REQUEST_MAX_MB.
VOICE_NOTE_MAX_MB = 25
REQUEST_HEADROOM_MB = 5


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    # Only an explicit ENVIRONMENT=development or test relaxes production's rules (see
    # `relaxed_secrets` and `is_production`); left unset it reads as development but is treated
    # like production.
    environment: Literal["development", "test", "production"] = "development"

    # Postgres (Neon) in real use. The SQLite default lets the API start with no setup.
    database_url: str = "sqlite+aiosqlite:///./botdesk.db"

    # The direct (unpooled) Postgres address, for run checkpoints and memory, which keep their own
    # connections. Empty = use DATABASE_URL. On Neon: the same URL without `-pooler` in the host.
    database_url_direct: str = ""

    # Where background jobs (bot runs, approval expiry, timers) run (ADR 0013). embedded: a worker
    # inside the API process (development, small installs). separate: the API only adds jobs;
    # run `python -m src.worker` as its own process (and as many copies as you like). Postgres only:
    # on SQLite jobs always run inside the API process.
    worker_mode: Literal["embedded", "separate"] = "embedded"
    # Jobs one worker runs at once (bot runs mostly wait on the model, so this can be generous).
    worker_concurrency: int = 10

    # Only on Vercel (ADR 0061): the worker is switched on when there's work, and off again when there's none, so
    # that neither it nor the database uses up its free hours. Needs WORKER_MODE=separate and VERCEL_WORKER_TOKEN.
    # Off, the worker is always on. Slack needs one that is (ADR 0063).
    worker_sleeps: bool = False
    # A Vercel access token for this one project, to switch the worker on and off.
    vercel_worker_token: SecretStr = SecretStr("")
    # The project's team ("team_…"), where the token isn't limited to one.
    vercel_team_id: str = ""
    # How often apps are asked for new email while the worker sleeps (every minute while it's awake).
    mail_check_minutes_asleep: int = Field(default=60, ge=15)
    # Set by Vercel itself, for the worker (a Vercel daemon) and the API.
    vercel_project_id: str = ""
    vercel_region: str = ""
    vercel_deployment_id: str = ""
    vercel_oidc_token_file: str = ""

    # A separate, throwaway Postgres database for the Postgres tests. Never your dev database:
    # the tests wipe it. Empty = those tests are skipped.
    test_database_url: str = ""

    # Bots (ADR 0046). The model for bots that name none, in organizations that chose none either
    # ("provider:model"), used where its provider is connected. Empty = BotDesk picks the best model
    # of what each organization has connected.
    default_model_id: str = ""
    # Whether a person can undo what a bot did to a file (ADR 0051). Off, nothing is kept and no Undo is shown for
    # files.
    undo_files: bool = True
    # Whether bots that work on a member's computer may get a browser window there (ADR 0058), each once someone
    # switches it on for that bot. Off until it holds what a page wants to send: a third review ordered for
    # $512.50 after a card that said $51.25.
    browser_on_own_computers: bool = False
    # Whether every organization on this server may use the provider keys below when it has none of
    # its own. Off by default: on a server open to others, their bots would spend your money.
    lend_server_keys: bool = False
    # A pretend model for bots with no key: it answers with a canned reply and obeys "/tool …", to try
    # BotDesk offline. Off, such a run fails at once and says to add a key. On in the tests.
    stand_in_model: bool = False
    # SecretStr, so a key never shows up in a repr, a log line or an error page by accident.
    anthropic_api_key: SecretStr = SecretStr("")
    openai_api_key: SecretStr = SecretStr("")
    gemini_api_key: SecretStr = SecretStr("")
    openrouter_api_key: SecretStr = SecretStr("")
    groq_api_key: SecretStr = SecretStr("")

    # Encrypts organizations' provider keys at rest: at least 32 characters, and required unless
    # ENVIRONMENT is explicitly development or test (those fall back to a public development key).
    secret_key: SecretStr | None = None
    # Earlier SECRET_KEYs, comma-separated, while rotating: keys saved under them still decrypt,
    # and are encrypted with SECRET_KEY the next time they're saved.
    secret_key_old: SecretStr | None = None
    # Custom model servers on private, loopback or link-local addresses (the SSRF guard). Refused
    # by default everywhere; set to true on a machine whose model server is on its own network
    # (Ollama on localhost in development, a self-hosted vLLM next to the API).
    allow_private_model_urls: bool = False
    # MCP servers (ADR 0012) on private, loopback or link-local addresses: its own switch, refused
    # by default. Set to true in development to try an MCP server running on your own machine.
    allow_private_mcp_urls: bool = False

    # Bots' files (ADR 0017). An organization that hasn't chosen a storage provider keeps its
    # files on this server in FILES_DIR/<organization id>/botdesk/, each organization up to
    # LOCAL_FILES_QUOTA_MB. With LOCAL_FILES=false (a host whose disk is wiped on every deploy)
    # they go into the database instead (ADR 0039), within the DATABASE_FILE* limits below.
    files_dir: str = "data/files"
    local_files: bool = True
    local_files_quota_mb: int = 5120
    file_max_mb: int = 25
    database_file_max_mb: int = 4  # Vercel takes 4.5 MB a request
    database_files_quota_mb: int = 100  # each organization
    database_files_total_mb: int = 300  # the whole server: the database holds everything else too
    database_writes_mb_per_hour: int = 200  # each organization, replaced files included
    database_files_table_max_mb: int = 600  # the table on disk, replaced and deleted bytes included
    # The largest request body the API reads, in MB; bigger ones get 413 before they're read. Empty =
    # the largest upload (FILE_MAX_MB, or a voice note) plus room for the form around it.
    request_max_mb: int | None = None
    # S3-compatible storage on a private address (MinIO on your own network): refused by default.
    allow_private_storage_urls: bool = False

    # Bots' browsers (ADR 0017). Local: Chromium on this server, one per bot, its sign-ins kept in
    # BROWSER_PROFILES_DIR/<organization id>/<bot id>/. LOCAL_BROWSER_CHANNEL="" uses Playwright's
    # Chromium (`uv run playwright install chromium`); "chrome" or "msedge" use the installed browser.
    local_browser: bool = True
    local_browser_channel: str = ""
    browser_profiles_dir: str = "data/browser-profiles"
    browser_idle_minutes: int = 10
    browser_max_sessions: int = 3
    # Pages on private addresses (the server's own network): refused by default.
    allow_private_browser_urls: bool = False

    # Bots' cloud computers (ADR 0020): Orgo, with each organization's own key (Settings →
    # Computers). A running computer stops after COMPUTER_IDLE_MINUTES without a tool call, a
    # take-over or someone watching; its time is recorded as usage at ORGO_PRICE_PER_HOUR (USD).
    computer_idle_minutes: int = Field(default=20, ge=10)  # at least 10: one command may take 5
    orgo_price_per_hour: float = 0.055
    # Development and tests only (ignored unless ENVIRONMENT is development or test): a fake Orgo.
    orgo_base_url: str = ""

    # Run limits (agents-and-plugins.md §4.2) and how many runs one bot may have going at once.
    # A step is one model call and the tools it asks for. Research, forms in a browser or a fix on a computer
    # pass 25 easily; at the usual 5 to 15 seconds a step, 50 still fit in the 15 minutes. What holds a run
    # that goes nowhere is the loop guard, the budget and Stop.
    run_max_steps: int = 50
    run_max_seconds: int = 900
    bot_max_running_runs: int = 2
    # Bots @mentioning bots (ADR 0009): how many hops a chain of bot replies may go from a
    # person's message before it stops (and the chat says so).
    bot_hop_limit: int = 3
    # Handoffs (ADR 0014): tasks one run may hand off over its whole life, open tasks per
    # organization (a soft cap), and how long a task may take before it fails as timed out.
    handoff_max_tasks_per_run: int = 5
    handoff_max_open_tasks_per_org: int = 20
    handoff_timeout_minutes: int = 60
    # Local agents (ADR 0033): a local turn nobody's desktop takes in this time expires; a desktop
    # that stops calling in about a turn it's working on for this long has lost it; the app stops its
    # agent after `local_turn_max_seconds`.
    local_turn_wait_seconds: int = 300
    local_turn_lost_seconds: int = 120
    local_turn_max_seconds: int = 3600
    # Waiting instead of failing (ADR 0040): how long a turn waits for its desktop when the bot has no backup
    # model, and how long an agent may stand waiting for a person or a teammate before its process is ended.
    local_turn_offline_hours: int = 24
    local_turn_park_seconds: int = 300

    # Tools. PLUGINS is the allowlist of built-in plugins to load (ADR 0006); "demo" adds fake
    # tools (notes, a fake outbox) so approvals can be tried with no outside account; "gmail"
    # connects Google accounts once the Google client below is set (`.env.example` lists both).
    plugins: str = "demo"
    # Whether new bots get the demo's pretend tools switched on (its send_email sends nothing, so a
    # real bot that had it could say it emailed someone). Off: they're there to switch on by hand.
    demo_tools_by_default: bool = False
    tool_timeout_seconds: int = 30
    # An approval nobody answers in this time counts as "no" (approvals fail closed).
    approval_expiry_hours: int = 72
    # An approval still waiting this long is emailed once to the person it waits for. 0: no reminders.
    approval_reminder_hours: int = 4
    # Earned trust (ADR 0041 §3): approvals in a row without a change, on this many different days, before
    # a bot asks to do that kind of action by itself. Half of each for changes that are easy to put right
    # (a label, a draft). 0 approvals: bots never ask.
    promotion_approvals: int = Field(default=10, ge=0)
    promotion_days: int = Field(default=3, ge=1)

    # Memory (mem0 on pgvector, needs Postgres). Each organization can add its own memory key in
    # Settings → Memory (OpenAI or Gemini); MEMORY_ENABLED=true with OPENAI_API_KEY lends the
    # server's key to organizations without one.
    memory_enabled: bool = False

    # Comma-separated origins allowed to call the API with cookies (the web app). Never "*". A
    # browser's POST, PUT, PATCH or DELETE from any other site is refused (CSRF).
    web_origins: str = "http://localhost:3000"

    # Where the web app lives; invite links point here.
    web_app_url: str = "http://localhost:3000"

    # The API's own public address. OAuth providers send people back to
    # {API_PUBLIC_URL}/api/v1/oauth/callback (ADR 0010 §5), so it must be reachable from their browser.
    api_public_url: str = "http://localhost:8000"

    # The server's own Google OAuth client (ADR 0011 §6, docs/self-hosting/google-oauth.md). Both
    # are needed before anyone can connect a Google account (Gmail).
    google_oauth_client_id: str = ""
    google_oauth_client_secret: SecretStr = SecretStr("")
    # Tests only (ignored unless ENVIRONMENT=test): send Google's sign-in, token and revoke calls,
    # and Gmail API calls, to a fake server instead ("http://127.0.0.1:9100").
    google_oauth_base_url: str = ""
    gmail_api_base_url: str = ""

    # Slack's own address (ADR 0063). Organizations bring their Slack app's keys in Settings, so there is nothing to
    # set here; a test server can point it at a pretend Slack.
    slack_api_url: str = "https://slack.com/api"

    session_cookie_name: str = "botdesk_session"
    session_days: int = 30
    invitation_days: int = 7

    # Who may create an account: open (anyone who reaches the server), invite-only (only with an
    # unused invite link for that email; they join the inviting organization) or closed (nobody
    # new; existing accounts still sign in and accept invites).
    signup_mode: SignUpMode = "open"

    # Proxies whose X-Forwarded-For / X-Forwarded-Proto are believed (comma-separated IPs or
    # CIDRs, "*" = any). The same variable uvicorn reads. Rate limits key on the client address,
    # so behind a reverse proxy this must include it; anyone else's header is ignored.
    forwarded_allow_ips: str = "127.0.0.1,::1"

    # Email through Brevo's transactional API. Without a key, emails are only logged (dev, tests).
    brevo_api_key: SecretStr | None = None
    email_from_address: str = ""  # a sender verified in Brevo
    email_from_name: str = "BotDesk"
    password_reset_minutes: int = 60

    @field_validator("request_max_mb", mode="before")
    @classmethod
    def _empty_request_limit_is_the_default(cls, value: object) -> object:
        """`REQUEST_MAX_MB=` (empty, as .env.example shows it) means the default, not an error."""
        return None if value == "" else value

    @field_validator("request_max_mb")
    @classmethod
    def _request_limit_is_positive(cls, value: int | None) -> int | None:
        if value is not None and value < 1:
            raise ValueError(
                "REQUEST_MAX_MB must be at least 1 (or empty, for the default): 0 would refuse every upload."
            )
        return value

    @field_validator("web_origins")
    @classmethod
    def _no_wildcard_origin(cls, value: str) -> str:
        if "*" in (origin.strip() for origin in value.split(",")):
            raise ValueError(
                'WEB_ORIGINS can\'t be "*": the API accepts the session cookie, so every site could act '
                "as whoever is signed in. List the web app's origins, comma-separated."
            )
        return value

    @property
    def is_production(self) -> bool:
        """Production's behaviour (HTTPS-only cookies, no public API docs, no reset links in the
        log) unless ENVIRONMENT was set to development or test on purpose: it fails closed."""
        return not self.relaxed_secrets

    @property
    def relaxed_secrets(self) -> bool:
        """True only when ENVIRONMENT was set to development or test on purpose. An unset
        ENVIRONMENT defaults to development for everything else, but a server someone forgot to
        configure must not run with the public development SECRET_KEY: it fails closed."""
        return "environment" in self.model_fields_set and self.environment in ("development", "test")

    @property
    def max_request_bytes(self) -> int:
        """REQUEST_MAX_MB, else the largest upload plus room for the multipart form around it."""
        largest_upload_mb = max(self.file_max_mb, VOICE_NOTE_MAX_MB)
        limit_mb = self.request_max_mb if self.request_max_mb is not None else largest_upload_mb + REQUEST_HEADROOM_MB
        return limit_mb * 1024 * 1024

    @property
    def sends_real_email(self) -> bool:
        return bool(self.brevo_api_key and self.brevo_api_key.get_secret_value() and self.email_from_address)

    @property
    def sqlalchemy_url(self) -> str:
        """Plain Postgres URLs (what Neon gives you) get the async psycopg driver."""
        for prefix in ("postgres://", "postgresql://"):
            if self.database_url.startswith(prefix):
                return "postgresql+psycopg://" + self.database_url.removeprefix(prefix)
        return self.database_url

    @property
    def uses_postgres(self) -> bool:
        return self.database_url.startswith(("postgres://", "postgresql://", "postgresql+psycopg://"))

    @property
    def direct_url(self) -> str:
        """A plain `postgresql://` address for psycopg itself (checkpoints, memory)."""
        url = self.database_url_direct or self.database_url
        return url.replace("postgresql+psycopg://", "postgresql://", 1)

    @property
    def orgo_api_url(self) -> str:
        """Orgo's API. ORGO_BASE_URL (a fake Orgo) counts only in development and tests."""
        fake = self.orgo_base_url.strip().rstrip("/")
        return fake if fake and self.environment in ("development", "test") else "https://www.orgo.ai/api"

    @property
    def plugin_ids(self) -> list[str]:
        return [plugin.strip() for plugin in self.plugins.split(",") if plugin.strip()]

    @property
    def allowed_origins(self) -> list[str]:
        return [origin.strip() for origin in self.web_origins.split(",") if origin.strip()]


@lru_cache
def get_settings() -> Settings:
    return Settings()
