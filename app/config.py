from pydantic_settings import BaseSettings


class Settings(BaseSettings):
    DB_NAME: str
    DB_USER: str
    DB_PASSWORD: str
    DB_HOST: str
    DB_PORT: int = 5432

    # Neon Auth JWKS URL – found in Neon Console → Auth → Setup
    # e.g. https://<endpoint>.neonauth...aws.neon.tech/<db>/auth/.well-known/jwks.json
    NEON_AUTH_JWKS_URL: str

    UPLOAD_DIR: str = "uploads"

    class Config:
        env_file = ".env"


settings = Settings()
