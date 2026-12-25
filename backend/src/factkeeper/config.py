"""Settings, read from FACTKEEPER_* environment variables."""

from pathlib import Path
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

    # Where the command line and `factkeeper mcp` find the service, and what they sign in with.
    url: str = "http://127.0.0.1:8100"
    token: SecretStr | None = None

    # The rest is for the service itself.
    database_url: SecretStr = SecretStr(LOCAL_DATABASE_URL)
    # With a password here, `factkeeper init` makes a database role that owns nothing. Let the
    # service sign in with that one, and keep the owner's password away from it.
    service_role: str = "factkeeper_service"
    service_password: SecretStr | None = None
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR"] = "INFO"
    # The container listens on every interface. Outside one, only this machine can connect.
    host: str = "127.0.0.1"
    port: int = 8100
    model_dir: Path = Path.home() / ".cache" / "factkeeper" / "model"
    # What a request without a token may do, separated by commas. The default suits a service that
    # only this machine can reach. A public one allows "recall" or nothing.
    open_scopes: str = "recall,propose,sync"
    open_workspace: str = "default"
    # What everybody without a token may ask in a minute, all of them together. 0 means no limit,
    # which suits a service that only this machine can reach.
    open_per_minute: int = 0
    # The identity provider where agents sign in, exactly as it names itself in its tokens. An agent
    # can always use a token from the web app, so this is only for clients that want OAuth.
    oauth_issuer: str | None = None
    # Reading facts out of documents needs a model. Everything else works without one.
    openrouter_api_key: SecretStr | None = None
    model: str = "z-ai/glm-5.3:free"
    # Where people open the web app. A passkey belongs to one address, so this has to match it. The
    # name localhost works without HTTPS, and 127.0.0.1 cannot have a passkey at all.
    web_origin: str = "http://localhost:3100"
    # Where programs reach this service. The web app shows it to people who connect an agent.
    public_url: str = "http://localhost:8100"
    # A web page can make a browser send requests to this machine, but it cannot choose these names.
    allowed_hosts: str = "localhost,127.0.0.1,api"
