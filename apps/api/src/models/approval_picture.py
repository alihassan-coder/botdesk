import uuid

from sqlalchemy import ForeignKey, LargeBinary
from sqlalchemy.orm import Mapped, mapped_column

from src.core.database import Base


class ApprovalPicture(Base):
    """The bot's browser window as it was when it pressed something and the page wanted to send (ADR 0064): a PNG of
    the person's own sites. Only whoever may decide the approval gets it. It goes with the approval."""

    __tablename__ = "approval_pictures"

    approval_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("approvals.id", ondelete="CASCADE"), primary_key=True)
    data: Mapped[bytes] = mapped_column(LargeBinary)
