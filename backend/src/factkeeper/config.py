"""Settings, read from FACTKEEPER_* environment variables."""

from typing import Literal

from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

# Matches compose.yaml, so a fresh clone works without any configuration.
# The port avoids 5432, which a Postgres installed on the machine usually holds.
LOCAL_DATABASE_URL = "postgresql+psycopg://factkeeper:factkeeper@127.0.0.1:5543/factkeeper"


class Settings(BaseSettings):
    """A .env file is deliberately not read here.

    The CLI runs inside other people's project folders. A .env found there must not be able
    to point Factkeeper at another database. Docker Compose reads this repo's .env instead.
    """

    model_config = SettingsConfigDict(env_prefix="FACTKEEPER_")

    database_url: SecretStr = SecretStr(LOCAL_DATABASE_URL)
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR"] = "INFO"
    # The container listens on every interface. Outside one, only this machine can connect.
    host: str = "127.0.0.1"
    port: int = 8100
