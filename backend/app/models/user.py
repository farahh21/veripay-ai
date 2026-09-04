import secrets
from datetime import datetime, timedelta, timezone
from sqlalchemy import Column, DateTime, ForeignKey, String
from sqlalchemy.orm import relationship

from app.database.database import Base


def utcnow():
    return datetime.now(timezone.utc)


def new_token() -> str:
    return secrets.token_urlsafe(32)


SESSION_LIFETIME = timedelta(days=30)


class User(Base):
    __tablename__ = "users"

    id = Column(String, primary_key=True, index=True)  # e.g. "USER-..."
    name = Column(String, nullable=False)
    email = Column(String, unique=True, index=True, nullable=False)
    password_hash = Column(String, nullable=False)
    created_at = Column(DateTime, default=utcnow, nullable=False)

    sessions = relationship("AuthSession", back_populates="user", cascade="all, delete-orphan")


class AuthSession(Base):
    __tablename__ = "sessions"

    token = Column(String, primary_key=True, default=new_token)
    user_id = Column(String, ForeignKey("users.id"), nullable=False, index=True)
    created_at = Column(DateTime, default=utcnow, nullable=False)
    expires_at = Column(DateTime, default=lambda: utcnow() + SESSION_LIFETIME, nullable=False)

    user = relationship("User", back_populates="sessions")
