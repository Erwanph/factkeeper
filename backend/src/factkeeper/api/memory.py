"""REST routes for recall and for taking in documents."""

from datetime import date
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Header, Request
from pydantic import BaseModel, Field

from factkeeper.memory import reading, recall, sync
from factkeeper.memory.caller import Caller
from factkeeper.service import Service

router = APIRouter(prefix="/v1")


def get_service(request: Request) -> Service:
    service: Service = request.app.state.service
    return service


def get_caller(
    service: Annotated[Service, Depends(get_service)],
    authorization: Annotated[str | None, Header()] = None,
    user_agent: Annotated[str | None, Header()] = None,
) -> Caller:
    return service.caller(authorization, user_agent)


TheService = Annotated[Service, Depends(get_service)]
TheCaller = Annotated[Caller, Depends(get_caller)]

Name = Annotated[str, Field(pattern=r"^[a-z0-9][a-z0-9._-]{0,62}$")]
Path = Annotated[str, Field(min_length=1, max_length=1000)]
Budget = Annotated[int, Field(ge=100, le=8000)]


class RecallRequest(BaseModel):
    query: Annotated[str, Field(min_length=1, max_length=2000)]
    budget: Budget = 800
    scope: str | None = None
    as_of: date | None = None


class ListedFile(BaseModel):
    path: Path
    sha256: Annotated[str, Field(pattern="^[0-9a-f]{64}$")]


class SyncRequest(BaseModel):
    name: Name
    uri: Annotated[str, Field(min_length=1, max_length=2000)]
    kind: Literal["folder", "note", "session"] = "folder"
    files: Annotated[list[ListedFile], Field(max_length=20_000)]


class DocumentUpload(BaseModel):
    scope: Name
    path: Path
    body: Annotated[str, Field(max_length=1_000_000)]
    written_on: date | None = None


@router.post("/recall")
def post_recall(service: TheService, caller: TheCaller, asked: RecallRequest) -> recall.Answer:
    return service.recall(caller, asked.query, asked.budget, asked.scope, asked.as_of)


@router.get("/open/{handle}")
def get_open(
    service: TheService, caller: TheCaller, handle: str, budget: Budget = 1500
) -> reading.Opened:
    return service.open_source(caller, handle, budget)


@router.get("/scopes")
def get_scopes(service: TheService, caller: TheCaller) -> list[reading.Scope]:
    return service.scopes(caller)


@router.post("/sync")
def post_sync(service: TheService, caller: TheCaller, folder: SyncRequest) -> sync.Plan:
    """Say what is in a folder, and hear which documents to send."""
    files = [sync.Listed(file.path, file.sha256) for file in folder.files]
    return service.plan_sync(caller, folder.name, folder.uri, folder.kind, files)


@router.put("/documents")
def put_document(service: TheService, caller: TheCaller, sent: DocumentUpload) -> sync.Stored:
    return service.store_document(caller, sent.scope, sent.path, sent.body, sent.written_on)
