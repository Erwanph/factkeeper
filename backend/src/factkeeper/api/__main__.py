"""Start the API server: python -m factkeeper.api"""

import uvicorn

from factkeeper import logs
from factkeeper.api.app import create_app
from factkeeper.config import Settings


def main() -> None:
    settings = Settings()
    logs.configure(settings.log_level, as_json=True)
    # log_config=None keeps Uvicorn on our log format, and app.py already logs each request.
    uvicorn.run(
        create_app(settings),
        host=settings.host,
        port=settings.port,
        log_config=None,
        access_log=False,
    )


if __name__ == "__main__":
    main()
