"""The model of the benchmark. It keeps every reply, so that nothing is ever asked twice.

The quota of a day ends in the middle of a conversation. On the next day the same command asks the
same things again, gets the replies it had from here, and goes on at the step where it stopped.
"""

import json
from collections.abc import Sequence
from hashlib import sha256
from pathlib import Path
from typing import Any

from pydantic import BaseModel, TypeAdapter
from sqlalchemy import Engine

from benchmark.projects import ROOT
from factkeeper.config import Settings
from factkeeper.llm import Message, OpenRouter, Reply

# Its weights are open, so others can repeat a run with the same model. The free endpoint may keep
# what it is shown, so it only gets public text.
MODEL = "nvidia/nemotron-3.5-super-vl:free"
_REPLY = TypeAdapter(Reply)


class Remembering(OpenRouter):
    """Two answers that have to be independent of each other need different run IDs."""

    folder: Path = ROOT / ".cache" / "replies"

    def __init__(self, settings: Settings, engine: Engine, run_id: str, **more: Any) -> None:
        chosen = settings.model_copy(update={"model": MODEL})
        super().__init__(chosen, engine, run_id, public=True, **more)

    def ask[T: BaseModel](
        self,
        role: str,
        messages: Sequence[Message],
        *,
        schema: type[T] | None = None,
        **options: Any,
    ) -> Reply:
        form = schema.model_json_schema() if schema else None
        shown = {name: value for name, value in options.items() if name != "wrong"}
        asked = json.dumps([self.model, self.run_id, role, messages, form, shown], sort_keys=True)
        file = self.folder / f"{sha256(asked.encode()).hexdigest()[:24]}.json"
        if file.exists():
            return _REPLY.validate_json(file.read_bytes())
        reply = super().ask(role, messages, schema=schema, **options)
        if not reply.truncated:
            file.parent.mkdir(parents=True, exist_ok=True)
            file.write_bytes(_REPLY.dump_json(reply, indent=1))
        return reply
