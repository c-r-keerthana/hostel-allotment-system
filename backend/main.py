import logging
import os
from dotenv import load_dotenv
load_dotenv()  # Load variables before any local imports

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.routers import (
    auth,
    admin,
    advisor,
    student,
    application,
    allotment,
    hostel,
    document,
)

logging.basicConfig(
    level=os.getenv("LOG_LEVEL", "INFO"),
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger("rit.main")

is_prod = os.getenv("ENV", "development").lower() == "production"

app = FastAPI(
    title="RIT Hostel Allotment API",
    description=(
        "Backend for the Hostel Admission and Allotment System, "
        "Rajiv Gandhi Institute of Technology, Kottayam."
    ),
    version="1.0.0",
    docs_url=None if is_prod else "/docs",
    redoc_url=None if is_prod else "/redoc",
)


# ── Global Exception Handler (runs inside CORSMiddleware) ────────────────────
@app.exception_handler(Exception)
async def unhandled_exception_handler(request: Request, exc: Exception):
    logger.exception("Unhandled error on %s %s", request.method, request.url.path)
    return JSONResponse(
        status_code=500,
        content={
            "success": False,
            "message": "Service temporarily unavailable. Please try again shortly.",
            "detail": "Service temporarily unavailable. Please try again shortly.",
        },
    )


# ── Security Headers Middleware ──────────────────────────────────────────────
@app.middleware("http")
async def add_security_headers(request: Request, call_next):
    try:
        response = await call_next(request)
    except Exception:
        logger.exception("Unhandled error on %s %s", request.method, request.url.path)
        response = JSONResponse(
            status_code=500,
            content={
                "success": False,
                "message": "Service temporarily unavailable. Please try again shortly.",
                "detail": "Service temporarily unavailable. Please try again shortly.",
            },
        )
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
    response.headers["Permissions-Policy"] = "camera=(), microphone=(), geolocation=()"
    if request.url.path.startswith("/api/"):
        response.headers["Cache-Control"] = "no-store"
    return response


# ── CORS (added last so it wraps all responses including error handlers) ─────
FRONTEND_URL = os.getenv("FRONTEND_URL")
origins = [
    "http://localhost:5173",
    "http://127.0.0.1:5173",
    "http://localhost:3000",
    "http://127.0.0.1:3000",
]
if FRONTEND_URL:
    origins.append(FRONTEND_URL.rstrip("/"))

app.add_middleware(
    CORSMiddleware,
    allow_origins=origins,
    allow_credentials=True,
    allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
    allow_headers=["Authorization", "Content-Type", "Accept"],
    expose_headers=["Content-Disposition"],
)

# ── Routers ───────────────────────────────────────────────────────────────────
app.include_router(auth.router)
app.include_router(admin.router)
app.include_router(advisor.router)
app.include_router(student.router)
app.include_router(application.router)
app.include_router(allotment.router)
app.include_router(hostel.router)
app.include_router(document.router)


# ── Health check ─────────────────────────────────────────────────────────────
@app.get("/health", tags=["Health"])
async def health_check():
    return {"status": "ok"}


# ── Root ─────────────────────────────────────────────────────────────────────
@app.get("/", tags=["Health"])
async def root():
    return {
        "project": "RIT Hostel Allotment API",
        "health": "/health",
    }
