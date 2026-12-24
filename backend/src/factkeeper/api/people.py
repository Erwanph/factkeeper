"""REST routes for people in the web app: signing in, deciding, and looking at who did what.

They want the session of a person in a header of its own. A token in the Authorization header does
not count here, whatever it may do elsewhere.
"""

from datetime import datetime
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Header, Request, status
from pydantic import BaseModel, Field

from factkeeper import accounts, decisions
from factkeeper.accounts import Person
from factkeeper.activity import Activity, Kind
from factkeeper.errors import NotSignedIn
from factkeeper.memory.inbox import Inbox
from factkeeper.people import Access, Me, People, Welcome

router = APIRouter(prefix="/v1")

Session = Annotated[str | None, Header(alias="Factkeeper-Session")]


def get_people(request: Request) -> People:
    people: People = request.app.state.people
    return people


ThePeople = Annotated[People, Depends(get_people)]


def get_person(people: ThePeople, session: Session = None) -> Person:
    if session is None:
        raise NotSignedIn("This is for people.", "Sign in with a passkey in the web app.")
    return people.who(session)


ThePerson = Annotated[Person, Depends(get_person)]
Name = Annotated[str, Field(min_length=1, max_length=100)]


class JoinRequest(BaseModel):
    name: Annotated[str, Field(max_length=100)] = ""
    code: Annotated[str, Field(max_length=200)] | None = None


class NewPasskey(BaseModel):
    credential: dict[str, Any]
    device: Name


class PasskeyAnswer(BaseModel):
    """What the passkey said, as the browser hands it over."""

    credential: dict[str, Any]


class Wanted(BaseModel):
    decisions: Annotated[list[decisions.Decision], Field(min_length=1)]


@router.get("/welcome")
def get_welcome(people: ThePeople) -> Welcome:
    return people.welcome()


@router.post("/join/ask")
def post_join_ask(people: ThePeople, asked: JoinRequest) -> dict[str, Any]:
    return people.ask_to_join(asked.name.strip(), asked.code)


@router.post("/join")
def post_join(people: ThePeople, sent: NewPasskey) -> accounts.SignedIn:
    return people.join(sent.credential, sent.device)


@router.post("/sign-in/ask")
def post_sign_in_ask(people: ThePeople) -> dict[str, Any]:
    return people.ask_to_sign_in()


@router.post("/sign-in")
def post_sign_in(people: ThePeople, sent: PasskeyAnswer) -> accounts.SignedIn:
    return people.sign_in(sent.credential)


@router.post("/sign-out", status_code=status.HTTP_204_NO_CONTENT)
def post_sign_out(people: ThePeople, session: Session = None) -> None:
    if session:
        people.sign_out(session)


@router.get("/me")
def get_me(people: ThePeople, person: ThePerson) -> Me:
    return people.me(person)


@router.get("/inbox")
def get_inbox(
    people: ThePeople,
    person: ThePerson,
    fact: str | None = None,
    most: Annotated[int, Field(ge=1, le=200)] = 100,
) -> Inbox:
    """What waits, or one fact that the person wants to decide on again."""
    return people.inbox(person, fact, most)


@router.post("/decisions/ask")
def post_decisions_ask(people: ThePeople, person: ThePerson, wanted: Wanted) -> decisions.Asked:
    """The document that these decisions come to. Nothing happens before a passkey signs it."""
    return people.ask_to_decide(person, wanted.decisions)


@router.post("/decisions")
def post_decisions(
    people: ThePeople, person: ThePerson, sent: PasskeyAnswer
) -> list[decisions.Done]:
    return people.decide(person, sent.credential)


@router.get("/access")
def get_access(people: ThePeople, person: ThePerson) -> Access:
    return people.access(person)


@router.get("/activity")
def get_activity(
    people: ThePeople,
    person: ThePerson,
    kind: Kind | None = None,
    before: datetime | None = None,
    most: Annotated[int, Field(ge=1, le=200)] = 50,
) -> Activity:
    return people.activity(person, kind, before, most)
