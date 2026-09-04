import logging

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.database.database import Base, engine
from app.routers.auth import router as auth_router
from app.routers.cases import router as cases_router
from app.routers.settings import router as settings_router
import app.models.user  # noqa: F401 - registers User/AuthSession tables with Base
import app.models.vendor_alias  # noqa: F401 - registers VendorAlias table with Base

logger = logging.getLogger("finance_ai")

# Ensure tables are created in SQLite database
Base.metadata.create_all(bind=engine)


def _add_missing_columns() -> None:
    """create_all() only creates tables that don't exist yet - it never
    alters an EXISTING table to add a newly-declared column, so a real
    database from before request_number existed would otherwise 500 on
    every query that touches it. No migration framework in this project
    yet, so this is a minimal, idempotent ALTER TABLE ... ADD COLUMN,
    safe to run on every startup (skipped once the column is already
    there)."""
    with engine.connect() as conn:
        existing = {row[1] for row in conn.exec_driver_sql("PRAGMA table_info(payment_cases)").fetchall()}
        if "request_number" not in existing:
            conn.exec_driver_sql("ALTER TABLE payment_cases ADD COLUMN request_number VARCHAR")
            conn.commit()


_add_missing_columns()

app = FastAPI(
    title="VeriPay AI API",
    description="Accounts Payable Payment Verification and Approval Backend",
    version="2.0.0"
)

# CORS for the local Vite dev server / local builds, and for any other
# machine on the same private LAN reaching the frontend via this host's
# own IP (e.g. http://192.168.18.85:5173) - the regex covers the three
# private IPv4 ranges (RFC 1918: 10.x, 172.16-31.x, 192.168.x) on Vite's
# dev port, never a public/internet origin.
app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "http://localhost:5173",
        "http://127.0.0.1:5173",
        "http://localhost:3000",
        "http://127.0.0.1:3000",
    ],
    allow_origin_regex=r"http://(10(\.\d{1,3}){3}|172\.(1[6-9]|2\d|3[01])(\.\d{1,3}){2}|192\.168(\.\d{1,3}){2}):5173",
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(auth_router)
app.include_router(cases_router)
app.include_router(settings_router)


@app.exception_handler(Exception)
async def unhandled_exception_handler(request: Request, exc: Exception):
    """Never leak a raw Python traceback to the browser - log it server-side
    and return a clean, user-facing message instead."""
    logger.exception("Unhandled error on %s %s", request.method, request.url.path)
    return JSONResponse(
        status_code=500,
        content={"detail": "Something went wrong processing that request. Please try again, and contact support if the problem continues."},
    )


@app.get("/")
def home():
    return {
        "status": "online",
        "service": "VeriPay AI Backend",
        "version": "2.0.0"
    }


@app.get("/health")
def health():
    return {
        "status": "healthy"
    }