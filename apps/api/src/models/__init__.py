"""All database tables. Importing this package registers every model with `Base.metadata`
(Alembic relies on that to see the tables)."""

from src.models.approval import Approval
from src.models.approval_picture import ApprovalPicture
from src.models.approval_rule import ApprovalRule
from src.models.bot import Bot
from src.models.bot_computer import BotComputer
from src.models.bot_tool import BotTool
from src.models.browser_profile import BrowserProfile
from src.models.channel import (
    ChannelAccount,
    ChannelApp,
    ChannelChat,
    ChannelDelivery,
    ChannelLinkCode,
    ChannelUpdate,
)
from src.models.computer_provider import ComputerProvider
from src.models.connection import AuditEntry, Connection
from src.models.desktop import Desktop, DesktopLinkCode, LocalTurn
from src.models.file import File
from src.models.file_blob import FileBlob
from src.models.file_version import FileVersion
from src.models.follow_up import FollowUp
from src.models.invitation import Invitation
from src.models.lesson import Lesson
from src.models.mcp_server import McpServer
from src.models.memory_key import MemoryKey
from src.models.oauth_flow import OAuthFlow
from src.models.offer import Offer
from src.models.organization import Membership, Organization
from src.models.own_api import OwnApi
from src.models.promotion import Promotion
from src.models.provider_credential import ProviderCredential
from src.models.push import PushKey, PushNotice, PushSettings, PushSubscription
from src.models.routine import Routine, RoutineRun
from src.models.run import Run, RunEvent, ToolExecution
from src.models.skill import BotSkill, Skill
from src.models.task import Task
from src.models.thread import Message, Thread, ThreadParticipant
from src.models.tracing_setting import TracingSetting
from src.models.trigger_subscription import TriggerSubscription
from src.models.usage import UsageRecord
from src.models.user import PasswordResetToken, Session, User
from src.models.webhook import Webhook
from src.models.worker_state import WorkerState

__all__ = [
    "Approval",
    "ApprovalPicture",
    "ApprovalRule",
    "AuditEntry",
    "Bot",
    "BotComputer",
    "BotSkill",
    "BotTool",
    "BrowserProfile",
    "ChannelAccount",
    "ChannelApp",
    "ChannelChat",
    "ChannelDelivery",
    "ChannelLinkCode",
    "ChannelUpdate",
    "ComputerProvider",
    "Connection",
    "Desktop",
    "DesktopLinkCode",
    "File",
    "FileBlob",
    "FileVersion",
    "FollowUp",
    "Invitation",
    "Lesson",
    "LocalTurn",
    "McpServer",
    "Membership",
    "MemoryKey",
    "Message",
    "OAuthFlow",
    "Offer",
    "Organization",
    "OwnApi",
    "PasswordResetToken",
    "Promotion",
    "ProviderCredential",
    "PushKey",
    "PushNotice",
    "PushSettings",
    "PushSubscription",
    "Routine",
    "RoutineRun",
    "Run",
    "RunEvent",
    "Session",
    "Skill",
    "Task",
    "Thread",
    "ThreadParticipant",
    "ToolExecution",
    "TracingSetting",
    "TriggerSubscription",
    "UsageRecord",
    "User",
    "Webhook",
    "WorkerState",
]
