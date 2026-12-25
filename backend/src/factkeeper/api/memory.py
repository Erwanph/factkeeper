"""REST routes for recall and for taking in documents."""

from datetime import date
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Header, Request
from pydantic import BaseModel, Field

from factkeeper import decisions
from factkeeper.api.people import Session, get_people
from factkeeper.contract import Proposal
from factkeeper.extraction import Step
from factkeeper.memory import graph, inbox, proposing, reading, recall, sync
from factkeeper.memory.caller import Caller
from factkeeper.memory.views import FactView
from factkeeper.people import People
from factkeeper.service import Service

router = APIRouter(prefix="/v1")


def get_service(request: Request) -> Service:
    service: Service = request.app.state.service
    return service


def get_caller(
    service: Annotated[Service, Depends(get_service)],
    people: Annotated[People, Depends(get_people)],
    authorization: Annotated[str | None, Header()] = None,
    user_agent: Annotated[str | None, Header()] = None,
    session: Session = None,
) -> Caller:
    """A program with its token, or a signed-in person who looks at their own workspace."""
    if session and not authorization:
        person = people.who(session)
        return Caller(person.workspace_id, frozenset({"recall"}), "web", person.name)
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
    using: recall.Using = "both"


Short = Annotated[str, Field(min_length=1, max_length=100)]


class ProposalRequest(BaseModel):
    subject: Short
    relation: Short
    object: Annotated[str, Field(min_length=1, max_length=300)]
    evidence: Annotated[str, Field(min_length=1, max_length=1400)]
    scope: str | None = None
    since: date | None = None
    replaces: str | None = None


class ExtractRequest(BaseModel):
    scope: Name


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
    return service.recall(caller, asked.query, asked.budget, asked.scope, asked.as_of, asked.using)


@router.get("/open/{handle}")
def get_open(
    service: TheService, caller: TheCaller, handle: str, budget: Budget = 1500
) -> reading.Opened | reading.OpenedFact:
    return service.open_source(caller, handle, budget)


@router.get("/history")
def get_history(
    service: TheService, caller: TheCaller, about: str, budget: Budget = 800
) -> reading.History:
    return service.history(caller, about, budget)


@router.post("/facts")
def post_fact(
    service: TheService, caller: TheCaller, proposal: ProposalRequest
) -> proposing.Proposed:
    """Propose a fact. There is no request that approves one with a token."""
    return service.propose(caller, Proposal(**proposal.model_dump()))


@router.get("/proposals")
def get_proposals(service: TheService, caller: TheCaller) -> list[FactView]:
    return service.proposals(caller)


@router.get("/inbox")
def get_inbox(
    service: TheService,
    caller: TheCaller,
    fact: str | None = None,
    most: Annotated[int, Field(ge=1, le=200)] = 100,
) -> inbox.Inbox:
    """What waits for a person, or one fact to decide on again. Whoever may search may look."""
    return service.inbox(caller, fact, most)


@router.get("/export")
def get_export(service: TheService, caller: TheCaller, scope: str | None = None) -> list[FactView]:
    return service.export(caller, scope)


@router.get("/graph")
def get_graph(service: TheService, caller: TheCaller, scope: str | None = None) -> graph.Graph:
    return service.graph(caller, scope)


@router.get("/signatures")
def get_signatures(
    service: TheService, caller: TheCaller, only: int | None = None
) -> list[decisions.SignedDocument]:
    """What `factkeeper verify` checks, on a computer that does not have to trust this one."""
    return service.signed_documents(caller, only)


@router.post("/extract")
def post_extract(service: TheService, caller: TheCaller, asked: ExtractRequest) -> Step:
    """Let the model read the next documents of a scope for facts. Takes up to a few minutes."""
    return service.extract(caller, asked.scope)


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
