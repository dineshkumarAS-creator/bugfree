import logging
from pathlib import Path
from urllib.parse import urlparse
from pydantic_settings import BaseSettings, SettingsConfigDict
from typing import Optional

BASE_DIR = Path(__file__).resolve().parent
logger = logging.getLogger(__name__)

# Note: pydantic-settings will automatically load .env file via model_config
# No need to call load_dotenv explicitly to avoid duplicate loading

class Settings(BaseSettings):
    # Core
    PROJECT_NAME: str = "TradeFlow AI"
    VERSION: str = "1.0.0"
    API_V1_STR: str = "/api"
    APP_NAME: str = "TradeFlow AI"
    DEBUG: bool = True
    
    # Security
    SECRET_KEY: str = "your-super-secret-key-change-in-production"
    ALGORITHM: str = "HS256"
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 30
    
    # Specific keys found in .env
    JWT_SECRET_KEY: Optional[str] = None
    JWT_ALGORITHM: Optional[str] = "HS256"
    
    # Database - Supabase PostgreSQL via pooler
    # Format: postgresql+psycopg2://postgres.<project_ref>:<PASSWORD>@<host>.pooler.supabase.com:6543/postgres
    # IMPORTANT: Username must be in format 'postgres.<project_ref>' for Supabase pooler
    # Example: postgresql+psycopg2://postgres.ftmfspwxrqfftgokwwxg:<PASSWORD>@aws-0-ap-south-1.pooler.supabase.com:6543/postgres
    DATABASE_URL: Optional[str] = None
    
    # Supabase
    SUPABASE_URL: Optional[str] = None
    SUPABASE_KEY: Optional[str] = None
    SUPABASE_SERVICE_ROLE_KEY: Optional[str] = None
    STORAGE_BUCKET: Optional[str] = None
    STORAGE_REGION: Optional[str] = None
    
    # AI
    GEMINI_API_KEY: Optional[str] = None
    ENABLE_AI_EXTRACTION: bool = True
    
    # Infrastructure
    REDIS_URL: Optional[str] = None
    
    # Email
    SMTP_HOST: Optional[str] = None
    SMTP_PORT: int = 587
    SMTP_USER: Optional[str] = None
    SMTP_PASSWORD: Optional[str] = None
    EMAIL_FROM: Optional[str] = None
    ENABLE_EMAIL_NOTIFICATIONS: bool = False
    ENABLE_SMS_NOTIFICATIONS: bool = False
    
    # Logging & Operations
    LOG_LEVEL: str = "INFO"
    LOG_FILE: Optional[str] = None
    ENCRYPTION_KEY: Optional[str] = None
    RATE_LIMIT_PER_MINUTE: int = 100
    
    # CORS
    CORS_ORIGINS: list[str] = []

    model_config = SettingsConfigDict(
        env_file=".env",
        extra="ignore",
        case_sensitive=False
    )

settings = Settings(_env_file=str(BASE_DIR / ".env"), _env_file_encoding="utf-8")

# Set JWT secret key if not provided explicitly
settings.JWT_SECRET_KEY = settings.JWT_SECRET_KEY or settings.SECRET_KEY


def validate_database_url(db_url: Optional[str]) -> tuple[bool, Optional[str]]:
    """
    Validate DATABASE_URL format for Supabase pooler connection.
    Returns (is_valid, error_message)
    """
    if not db_url:
        return False, "DATABASE_URL is not set. Please provide a valid Supabase connection string."
    
    try:
        # Parse the URL
        parsed = urlparse(db_url)
        
        # Check if it's a postgresql URL
        if not parsed.scheme.startswith('postgresql'):
            return False, f"Invalid database URL scheme: {parsed.scheme}. Must be 'postgresql' or 'postgresql+psycopg2'."
        
        # Check if username is in correct format for Supabase pooler
        username = parsed.username
        if not username:
            return False, "Database URL missing username."
        
        # For Supabase pooler, username should be 'postgres.<project_ref>'
        if not username.startswith('postgres.'):
            return False, (
                f"Invalid username format for Supabase pooler: '{username}'. "
                f"Username must be in format 'postgres.<project_ref>' (e.g., 'postgres.ftmfspwxrqfftgokwwxg'). "
                f"Get your project reference from Supabase dashboard: Settings > Database > Connection string."
            )
        
        # Check if password is present
        if not parsed.password:
            return False, "Database URL missing password. Please provide your Supabase database password."
        
        # Check if host contains 'pooler.supabase.com' or 'supabase.co'
        host = parsed.hostname or ""
        if 'supabase' not in host.lower():
            logger.warning(
                f"Database host '{host}' does not appear to be a Supabase host. "
                f"Expected format: '<region>.pooler.supabase.com' or '<project_ref>.supabase.co'"
            )
        
        # Check if port is 6543 (transaction pooler) or 5432 (direct connection)
        if parsed.port and parsed.port not in [5432, 6543]:
            logger.warning(
                f"Database port '{parsed.port}' is unusual. "
                f"Supabase pooler typically uses port 6543, direct connection uses 5432."
            )
        
        return True, None
        
    except Exception as e:
        return False, f"Failed to parse DATABASE_URL: {str(e)}"


# Validate DATABASE_URL if provided
if settings.DATABASE_URL:
    is_valid, error_msg = validate_database_url(settings.DATABASE_URL)
    if not is_valid:
        logger.error(f"DATABASE_URL validation failed: {error_msg}")
        # Don't raise here - let database.py handle it gracefully
    else:
        logger.info("DATABASE_URL format validated successfully")
