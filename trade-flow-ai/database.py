import logging
from contextlib import contextmanager
from typing import Generator, Optional
from urllib.parse import urlparse, urlunparse, parse_qs, urlencode

from sqlalchemy import create_engine, event, text
from sqlalchemy.engine import Engine
from sqlalchemy.exc import SQLAlchemyError, OperationalError
from sqlalchemy.orm import sessionmaker, declarative_base, Session

from config import settings, validate_database_url

# Configure logging
logger = logging.getLogger(__name__)

# Base class for all models (must be defined before engine creation)
Base = declarative_base()

# Engine and session factory - initialized lazily
_engine: Optional[Engine] = None
_SessionLocal: Optional[sessionmaker] = None
_db_initialized: bool = False
_db_available: bool = False

def _ensure_ssl_in_url(database_url: str) -> str:
    """
    Ensure SSL parameters are added to the database URL for Supabase connections.
    Supabase requires SSL for secure connections.
    """
    try:
        parsed = urlparse(database_url)
        query_params = parse_qs(parsed.query)
        
        # Add SSL parameters if not present
        if 'sslmode' not in query_params:
            query_params['sslmode'] = ['require']
        
        # Build new query string
        new_query = urlencode(query_params, doseq=True)
        
        # Reconstruct URL
        new_parsed = parsed._replace(query=new_query)
        return urlunparse(new_parsed)
    except Exception as e:
        logger.warning(f"Failed to add SSL parameters to database URL: {e}. Using original URL.")
        return database_url


def _create_engine() -> Engine:
    """
    Create SQLAlchemy engine with proper Supabase configuration.
    This function is called lazily during initialization.
    """
    global _engine
    
    if _engine is not None:
        return _engine
    
    # Validate DATABASE_URL is set
    database_url = settings.DATABASE_URL
    if not database_url:
        error_msg = (
            "DATABASE_URL environment variable is required.\n"
            "Set it to your Supabase pooler connection string:\n"
            "Format: postgresql+psycopg2://postgres.<project_ref>:<PASSWORD>@<host>.pooler.supabase.com:6543/postgres\n"
            "Example: postgresql+psycopg2://postgres.ftmfspwxrqfftgokwwxg:<PASSWORD>@aws-0-ap-south-1.pooler.supabase.com:6543/postgres\n"
            "Get your connection string from: Supabase Dashboard > Settings > Database > Connection string > Transaction pooler"
        )
        logger.error(error_msg)
        raise ValueError(error_msg)
    
    # Validate URL format
    is_valid, error_msg = validate_database_url(database_url)
    if not is_valid:
        logger.error(f"DATABASE_URL validation failed: {error_msg}")
        raise ValueError(f"Invalid DATABASE_URL: {error_msg}")
    
    # Ensure SSL is enabled for Supabase
    database_url_with_ssl = _ensure_ssl_in_url(database_url)
    
    logger.info("Creating database engine with SSL enabled for Supabase...")
    
    # Configure SQLAlchemy engine with connection pooling and SSL
    # Supabase best practices:
    # - Use pool_pre_ping to verify connections before using
    # - Use reasonable pool sizes for pooler connections
    # - SSL is required (added via URL parameters)
    _engine = create_engine(
        database_url_with_ssl,
        pool_pre_ping=True,  # Verify connections before using (important for pooler)
        pool_size=5,  # Small pool size for pooler connections
        max_overflow=10,  # Allow overflow connections
        pool_recycle=3600,  # Recycle connections after 1 hour
        echo=settings.DEBUG,  # Log SQL queries in debug mode
    )
    
    # Set up connection logging for debugging
    @event.listens_for(_engine, "before_cursor_execute")
    def before_cursor_execute(conn, cursor, statement, params, context, executemany):
        if settings.DEBUG:
            logger.debug("Executing query: %s", statement)

    @event.listens_for(_engine, "handle_error")
    def handle_error(context):
        logger.error("Database error: %s", context.original_exception, exc_info=True)
    
    return _engine


def _get_session_local() -> sessionmaker:
    """
    Get or create session factory.
    """
    global _SessionLocal
    
    if _SessionLocal is not None:
        return _SessionLocal
    
    engine = _create_engine()
    
    # Create session factory with explicit configuration
    _SessionLocal = sessionmaker(
        autocommit=False,
        autoflush=False,
        bind=engine,
        expire_on_commit=False,  # Prevent detached instance errors
    )
    
    return _SessionLocal


def get_engine() -> Engine:
    """
    Get the database engine, creating it if necessary.
    """
    return _create_engine()


# Backward compatibility: Create a lazy-loading engine wrapper
class _LazyEngine:
    """
    Wrapper class that provides lazy access to the engine.
    This allows 'from database import engine' to work while deferring engine creation.
    The wrapper delegates all operations to the actual Engine instance.
    """
    def __getattr__(self, name):
        """Delegate all attribute access to the actual engine."""
        return getattr(get_engine(), name)
    
    def __call__(self, *args, **kwargs):
        """Allow engine to be called like a function (for backward compatibility)."""
        return get_engine()
    
    def __getstate__(self):
        """Support pickling by returning the actual engine."""
        return get_engine()
    
    def __setstate__(self, state):
        """Support unpickling."""
        pass


# Expose engine as a lazy-loading wrapper for backward compatibility
# This allows existing code like "from database import engine" and "bind=engine" to work
# When SQLAlchemy uses it (e.g., bind=engine), __getattr__ will delegate to the actual Engine
engine = _LazyEngine()


def check_db_health() -> bool:
    """
    Lightweight health check for database connection (engine-level, no session).
    Returns True if database is available, False otherwise.
    Use this for health check endpoints to avoid session overhead.
    """
    if not _db_available:
        return False
    
    try:
        engine = get_engine()
        # Use pool_pre_ping to check connection without creating a session
        with engine.connect() as conn:
            conn.execute(text("SELECT 1"))
        return True
    except Exception:
        return False


def validate_connection() -> tuple[bool, Optional[str]]:
    """
    Validate database connection by attempting a simple query.
    Returns (is_connected, error_message)
    """
    try:
        engine = _create_engine()
        with engine.connect() as conn:
            result = conn.execute(text("SELECT 1"))
            result.fetchone()
        return True, None
    except OperationalError as e:
        error_msg = str(e)
        # Provide user-friendly error messages
        if "Tenant or user not found" in error_msg or "password authentication failed" in error_msg:
            return False, (
                f"Database authentication failed. Please verify:\n"
                f"1. Username format is correct: 'postgres.<project_ref>' (e.g., 'postgres.ftmfspwxrqfftgokwwxg')\n"
                f"2. Password is correct (get it from Supabase Dashboard > Settings > Database)\n"
                f"3. Project reference in username matches your Supabase project\n"
                f"Original error: {error_msg}"
            )
        elif "could not connect" in error_msg.lower() or "connection refused" in error_msg.lower():
            return False, (
                f"Could not connect to database. Please verify:\n"
                f"1. Host and port are correct (pooler uses port 6543)\n"
                f"2. Network connectivity to Supabase\n"
                f"3. Supabase project is active\n"
                f"Original error: {error_msg}"
            )
        else:
            return False, f"Database connection error: {error_msg}"
    except Exception as e:
        return False, f"Unexpected error validating database connection: {str(e)}"

@contextmanager
def get_db() -> Generator[Session, None, None]:
    """
    Dependency for getting database session.
    Handles session lifecycle and ensures proper cleanup.
    """
    if not _db_available:
        raise RuntimeError(
            "Database is not available. Please check your DATABASE_URL configuration and ensure "
            "the database connection was successfully initialized during application startup."
        )
    
    SessionLocal = _get_session_local()
    session = SessionLocal()
    try:
        yield session
        session.commit()
    except SQLAlchemyError as e:
        logger.error("Database error: %s", str(e))
        session.rollback()
        raise
    finally:
        session.close()

def init_db(raise_on_error: bool = False) -> tuple[bool, Optional[str]]:
    """
    Initialize database connection and create tables.
    Should be called during application startup.
    
    Args:
        raise_on_error: If True, raises exception on failure. If False, returns (success, error_message).
    
    Returns:
        Tuple of (success: bool, error_message: Optional[str])
    """
    global _db_initialized, _db_available
    
    if _db_initialized:
        return _db_available, None if _db_available else "Database was previously initialized but is not available."
    
    _db_initialized = True
    
    try:
        # Validate connection first
        logger.info("Validating database connection...")
        is_connected, error_msg = validate_connection()
        
        if not is_connected:
            _db_available = False
            error_message = f"Database connection validation failed: {error_msg}"
            logger.error(error_message)
            if raise_on_error:
                raise RuntimeError(error_message)
            return False, error_message
        
        _db_available = True
        logger.info("Database connection validated successfully")
        
        # Create tables
        logger.info("Creating database tables...")
        engine = get_engine()
        Base.metadata.create_all(bind=engine)
        logger.info("Database tables created successfully")
        
        return True, None
        
    except Exception as e:
        _db_available = False
        error_message = f"Failed to initialize database: {str(e)}"
        logger.error(error_message, exc_info=True)
        if raise_on_error:
            raise
        return False, error_message
