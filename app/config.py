from pydantic_settings import BaseSettings


class Settings(BaseSettings):
    DB_NAME: str
    DB_USER: str
    DB_PASSWORD: str
    DB_HOST: str
    DB_PORT: int = 5432

    # Neon Auth base URL – from Neon Console → Auth → Setup
    # e.g. https://<endpoint>.neonauth...aws.neon.tech/<db>/auth
    NEON_AUTH_BASE_URL: str

    UPLOAD_DIR: str = "uploads"

    # Comma-separated list of allowed CORS origins, e.g.:
    # CORS_ORIGINS=http://localhost:3000,https://app.example.com
    # Use * to allow all origins (not recommended in production)
    CORS_ORIGINS: str = "*"

    class Config:
        env_file = ".env"


settings = Settings()
