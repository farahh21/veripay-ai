from datetime import datetime, timezone

from sqlalchemy import Column, DateTime, Integer, String

from app.database.database import Base


def utcnow():
    return datetime.now(timezone.utc)


class VendorAlias(Base):
    """A user-registered "these are the same vendor" rule - lets
    verification treat two differently-spelled vendor names (e.g. Oracle's
    "SEA HAWK SHIPPING LINE" vs a supporting document's "SEA HAWK SHIPPING
    LINE PAKISTAN") as a match, without ever silently guessing at
    real-world business knowledge the system has no way to infer on its
    own."""

    __tablename__ = "vendor_aliases"

    id = Column(Integer, primary_key=True, autoincrement=True)
    alias_name = Column(String, nullable=False)
    canonical_name = Column(String, nullable=False)
    created_at = Column(DateTime, default=utcnow, nullable=False)
