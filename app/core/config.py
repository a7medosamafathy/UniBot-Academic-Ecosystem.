from pydantic_settings import BaseSettings
from pydantic import Field


class Settings(BaseSettings):
    PROJECT_NAME: str = "College Assistant Chatbot"
    API_V1_STR: str = "/api/v1"
    # SECRET_KEY must be provided via .env — no insecure default
    SECRET_KEY: str = Field(..., description="JWT signing secret – must be set in .env")
    ALGORITHM: str = "HS256"
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 30

    # Bot Settings — token is strictly required; no placeholder fallback
    TELEGRAM_BOT_TOKEN: str = Field(..., description="Telegram Bot API token – must be set in .env")
    TELEGRAM_BOT_USERNAME: str = "anu2026_bot"
    API_BASE_URL: str = "http://127.0.0.1:8000/api"
    OPENAI_API_KEY: str | None = None
    GOOGLE_API_KEY: str | None = None
    GEMINI_API_KEY: str | None = None

    # MongoDB — fall back to localhost for local development
    MONGO_URI: str = "mongodb://localhost:27017"
    GRADEBOOK_DIR: str = "data/gradebooks"

    # Telegram Mini App quiz frontend (served by FastAPI at /quiz.html)
    QUIZ_WEBAPP_BASE_URL: str = "https://caretaker-sedate-flinch.ngrok-free.dev"
    CORS_ORIGINS: str = "*"

    # SMTP Settings for Real Email OTP Delivery
    SMTP_HOST: str | None = None
    SMTP_PORT: int = 587
    SMTP_USER: str | None = None
    SMTP_PASSWORD: str | None = None
    SMTP_FROM: str | None = None

    class Config:
        case_sensitive = True
        env_file = ".env"
        extra = "ignore"

settings = Settings()
