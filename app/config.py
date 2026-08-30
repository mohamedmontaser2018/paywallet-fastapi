import os

from dotenv import load_dotenv

load_dotenv()


class Settings:
    DATABASE_URL: str = os.getenv(
        "DATABASE_URL",
        "postgresql+psycopg2://paywallet:paywallet_pw@localhost:5432/paywallet",
    )
    SECRET_KEY: str = os.getenv("SECRET_KEY", "dev-secret-key-change-me-in-production")
    ACCESS_TOKEN_EXPIRE_MINUTES: int = int(os.getenv("ACCESS_TOKEN_EXPIRE_MINUTES", "60"))
    ADMIN_API_KEY: str = os.getenv("ADMIN_API_KEY", "admin-secret-dev-key")
    SIGNUP_BONUS_CENTS: int = int(os.getenv("SIGNUP_BONUS_CENTS", "10000"))
    SYSTEM_ACCOUNT_EMAIL: str = "system@paywallet.internal"


settings = Settings()
