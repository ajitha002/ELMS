from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker, declarative_base, scoped_session
import os
import logging

logger = logging.getLogger(__name__)


DATABASE_URL = os.getenv(
    "DATABASE_URL",
    # Example: "postgresql+psycopg2://user:password@localhost:5432/elmss"
    "postgresql+psycopg2://postgres:postgres@localhost:5432/elmss",
)

engine = create_engine(DATABASE_URL, echo=False, future=True)
logger.info("Database engine configured")

SessionLocal = scoped_session(
    sessionmaker(autocommit=False, autoflush=False, bind=engine, future=True)
)

Base = declarative_base()


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()

