import logging
from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.openapi.docs import get_swagger_ui_html
from fastapi.responses import JSONResponse

from config import settings
from database import init_db, check_db_health
from auth import models, schemas, router as auth_router
from auth.dependencies import get_current_user

# Configure logging
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

@asynccontextmanager
async def lifespan(app: FastAPI):
    # Startup: Initialize database (graceful failure - app can start without DB)
    logger.info("Initializing database connection...")
    success, error_msg = init_db(raise_on_error=False)
    
    if success:
        logger.info("✓ Database initialization complete - connection validated and tables ready")
    else:
        logger.error("✗ Database initialization failed - application will start but database features will be unavailable")
        logger.error(f"  Error details: {error_msg}")
        logger.error("  Please check your DATABASE_URL configuration and ensure Supabase credentials are correct.")
        logger.error("  The application will continue to run, but database-dependent endpoints will return errors.")
    
    yield  # App runs here
    
    # Shutdown: Clean up resources
    logger.info("Shutting down application...")

app = FastAPI(
    title=settings.PROJECT_NAME,
    version=settings.VERSION,
    openapi_url=f"{settings.API_V1_STR}/openapi.json" if settings.DEBUG else None,
    docs_url=None,  # Disable default docs
    redoc_url=None,  # Disable default redoc
    lifespan=lifespan,
)

# CORS Configuration
origins = settings.CORS_ORIGINS or [
    "http://localhost:3000",
    "http://localhost:5173",
    "http://127.0.0.1:5173",
]

app.add_middleware(
    CORSMiddleware,
    allow_origins=origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Global exception handler
@app.exception_handler(Exception)
async def global_exception_handler(request, exc):
    logger.error(f"Unhandled exception: {exc}", exc_info=True)
    return JSONResponse(
        status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
        content={"detail": "Internal server error"},
    )

# Include Routers
app.include_router(auth_router.router, prefix=f"{settings.API_V1_STR}/auth", tags=["Authentication"])

# Custom docs endpoint for better security in production
@app.get(f"{settings.API_V1_STR}/docs", include_in_schema=False)
async def custom_swagger_ui_html():
    return get_swagger_ui_html(
        openapi_url=f"{settings.API_V1_STR}/openapi.json",
        title=f"{settings.PROJECT_NAME} API",
        swagger_favicon_url="https://fastapi.tiangolo.com/img/favicon.png",
    )

@app.get("/", include_in_schema=False)
async def root():
    return {
        "message": f"Welcome to {settings.PROJECT_NAME} API",
        "docs": f"{settings.API_V1_STR}/docs",
        "version": settings.VERSION,
        "environment": "development" if settings.DEBUG else "production",
    }

@app.get("/health", tags=["Health"])
async def health_check():
    """Health check endpoint for load balancers and monitoring"""
    # Use engine-level check (lightweight, no session overhead)
    db_healthy = check_db_health()
    
    if db_healthy:
        return {
            "status": "healthy",
            "version": settings.VERSION,
            "database": "connected",
        }
    else:
        return {
            "status": "degraded",
            "version": settings.VERSION,
            "database": "disconnected",
            "message": "Application is running but database is unavailable"
        }

# Protected endpoint example
@app.get(f"{settings.API_V1_STR}/me", response_model=schemas.UserResponse, tags=["Users"])
async def read_users_me(current_user: models.User = Depends(get_current_user)):
    """
    Get current user information
    """
    return current_user
