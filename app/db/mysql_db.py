import os
from datetime import datetime

import dotenv
from sqlalchemy import Boolean, Column, DateTime, Integer, String, Text, create_engine
from sqlalchemy.ext.declarative import declarative_base
from sqlalchemy.orm import sessionmaker

dotenv.load_dotenv()

MYSQL_URI = os.getenv("MYSQL_URI")

if not MYSQL_URI:
    raise ValueError("MYSQL_URI environment variable not set")

# Create engine with SSL parameters required by Aiven
engine = create_engine(
    MYSQL_URI,
    connect_args={'ssl': {'ssl_mode': 'REQUIRED'}}
)

SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)

Base = declarative_base()


class FacultyMember(Base):
    __tablename__ = "faculty_members"

    id = Column(Integer, primary_key=True, index=True)
    name = Column(String(255), nullable=False, index=True)
    department = Column(String(255), nullable=False, index=True)
    email = Column(String(255), nullable=True)
    office_room = Column(String(255), nullable=True)
    office_hours = Column(String(255), nullable=True)


class StudentActivity(Base):
    """
    Student club / activity listing managed by admins or professors.
    Pydantic mirror: app.db.models.StudentActivityModel
    Request schemas: app.db.schemas.CreateStudentActivitySchema / UpdateStudentActivitySchema
    """

    __tablename__ = "student_activities"

    id = Column(Integer, primary_key=True, index=True)
    name = Column(String(255), nullable=False)
    description = Column(Text, nullable=True)
    schedule = Column(String(255), nullable=True)
    category = Column(String(50), nullable=False, index=True)
    location = Column(String(255), nullable=True)
    contact_info = Column(String(255), nullable=True)
    is_active = Column(Boolean, default=True, nullable=False)
    created_by = Column(String(100), nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=True)
    updated_at = Column(
        DateTime,
        default=datetime.utcnow,
        onupdate=datetime.utcnow,
        nullable=True,
    )


def init_db():
    """Create tables if they don't exist."""
    Base.metadata.create_all(bind=engine)
