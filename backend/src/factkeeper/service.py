"""Everything a program can ask for, one transaction each.

REST and MCP are two thin layers over this class, so neither can do something the other cannot, and
the check of what a caller may do has one place. What only a person can do is in people.py.
"""

from collections.abc import Callable, Sequence
from datetime import date

from sqlalchemy import Engine, select

from factkeeper import audit, decisions, programs
from factkeeper.contract import Proposal
from factkeeper.db.engine import transaction
from factkeeper.db.models import Workspace
from factkeeper.embedding import Embedder
from factkeeper.errors import NotAllowed, NotSignedIn, Refused
from factkeeper.extraction import Extractor, Step
from factkeeper.identity import IdentityProvider
from factkeeper.llm import ModelFailed, OpenRouter, ProviderBusy, QuotaUsedUp
from factkeeper.memory import graph, inbox, proposing, reading, recall, sync
from factkeeper.memory.caller import Caller, interface_of
from factkeeper.memory.views import FactView


class Service:
    def __init__(
        self,
        engine: Engine,
        embedder: Embedder,
        open_workspace: str,
        open_scopes: frozenset[str],
        model_for: Callable[[int, str], OpenRouter],
        provider: IdentityProvider | None = None,
    ) -> None:
        self.engine = engine
        self.embedder = embedder
        self.provider = provider
        self._model_for = model_for
        self._open_workspace = open_workspace
        self._open_scopes = open_scopes

    def caller(self, authorization: str | None, user_agent: str | None) -> Caller:
        """Work out who is calling. A wrong token is refused and never treated as no token."""
        interface, client = interface_of(user_agent)
        with transaction(self.engine) as session:
            if authorization is None:
                workspace_id = session.scalar(
                    select(Workspace.id).where(Workspace.slug == self._open_workspace)
                )
                if workspace_id is None or not self._open_scopes:
                    raise NotSignedIn("This service needs a token.", "Set FACTKEEPER_TOKEN.")
                return Caller(workspace_id, self._open_scopes, interface, client)
            kind, _, secret = authorization.partition(" ")
            token = programs.with_token(session, secret.strip())
            if kind.lower() != "bearer" or token is None:
                raise NotSignedIn(
                    "This token is not valid.", "It may be mistyped, expired or revoked."
                )
            return Caller(token.workspace_id, frozenset(token.scopes), interface, client, token.id)

    def agent(self, authorization: str | None, user_agent: str | None) -> Caller:
        """Who is calling over MCP. Tokens from the identity provider are made out to that address,
        so they are good there and nowhere else."""
        secret = (authorization or "").partition(" ")[2].strip()
        # Their tokens have three parts with a dot in between, and ours have no dot.
        if self.provider is None or secret.count(".") != 2:
            return self.caller(authorization, user_agent)
        account = self.provider.check(secret)
        interface, client = interface_of(user_agent)
        with transaction(self.engine) as session:
            workspace = session.scalars(
                select(Workspace.id).where(Workspace.slug == self._open_workspace)
            ).one()
            known = programs.with_account(session, workspace, account)
            if known:
                # What the owner allows, and of that only what the person at the provider agreed to.
                scopes = account.scopes & set(known.scopes)
                return Caller(workspace, scopes, interface, client, known.id)
            code = programs.knock(session, workspace, account)
        raise NotAllowed(
            f"Nobody has let this account in yet. It shows as {code} on the Access page.",
            "An owner of this memory can let it in there.",
        )

    def recall(
        self,
        caller: Caller,
        query: str,
        budget: int = 800,
        scope: str | None = None,
        as_of: date | None = None,
        using: recall.Using = "both",
    ) -> recall.Answer:
        caller.needs("recall")
        with transaction(self.engine) as session:
            return recall.recall(session, self.embedder, caller, query, budget, scope, as_of, using)

    def open_source(
        self, caller: Caller, handle: str, budget: int = 1500
    ) -> reading.Opened | reading.OpenedFact:
        caller.needs("recall")
        kind, number = reading.parse_handle(handle)
        with transaction(self.engine) as session:
            if kind == "P":
                return reading.open_passage(
                    session, self.embedder, caller.workspace_id, number, budget
                )
            return reading.open_fact(session, self.embedder, caller.workspace_id, number, budget)

    def history(self, caller: Caller, about: str, budget: int = 800) -> reading.History:
        caller.needs("recall")
        with transaction(self.engine) as session:
            return reading.history(session, self.embedder, caller.workspace_id, about, budget)

    def propose(self, caller: Caller, proposal: Proposal) -> proposing.Proposed:
        caller.needs("propose")
        with transaction(self.engine) as session:
            return proposing.propose(session, self.embedder, caller, proposal)

    def proposals(self, caller: Caller) -> list[FactView]:
        caller.needs("recall")
        with transaction(self.engine) as session:
            return proposing.waiting(session, caller.workspace_id)

    def inbox(self, caller: Caller, fact: str | None, most: int) -> inbox.Inbox:
        caller.needs("recall")
        with transaction(self.engine) as session:
            return inbox.inbox(session, caller.workspace_id, most, fact)

    def export(self, caller: Caller, scope: str | None = None) -> list[FactView]:
        caller.needs("recall")
        with transaction(self.engine) as session:
            source = sync.find_source(session, caller.workspace_id, scope).id if scope else None
            return reading.trusted_facts(session, caller.workspace_id, source)

    def graph(self, caller: Caller, scope: str | None = None) -> graph.Graph:
        caller.needs("recall")
        with transaction(self.engine) as session:
            source = sync.find_source(session, caller.workspace_id, scope).id if scope else None
            return graph.graph(session, caller.workspace_id, source)

    def signed_documents(
        self, caller: Caller, only: int | None = None
    ) -> list[decisions.SignedDocument]:
        """Everybody who may read the facts may check who approved them."""
        caller.needs("recall")
        with transaction(self.engine) as session:
            return decisions.signed_documents(session, caller.workspace_id, only)

    def extract(self, caller: Caller, scope: str) -> Step:
        """Send one request to the model. The caller repeats it until nothing is left."""
        caller.needs("sync")
        with transaction(self.engine) as session:
            source = sync.find_source(session, caller.workspace_id, scope).id
        try:
            model = self._model_for(caller.workspace_id, scope)
            return Extractor(self.engine, self.embedder, model, caller.workspace_id).step(source)
        except QuotaUsedUp as error:
            raise Refused(str(error), "Run the same command again after that.") from error
        except ProviderBusy as error:
            raise Refused(str(error), "Run the same command again later.") from error
        except ModelFailed as error:
            raise Refused(str(error)) from error

    def scopes(self, caller: Caller) -> list[reading.Scope]:
        caller.needs("recall")
        with transaction(self.engine) as session:
            return reading.scopes(session, caller.workspace_id)

    def plan_sync(
        self, caller: Caller, name: str, uri: str, kind: str, files: Sequence[sync.Listed]
    ) -> sync.Plan:
        caller.needs("sync")
        with transaction(self.engine) as session:
            plan = sync.plan(session, caller.workspace_id, name, uri, kind, files)
            if plan.wanted or plan.retired:
                counts = {"changed": len(plan.wanted), "gone": len(plan.retired)}
                audit.note_caller(session, caller, "sync", name, **counts)
            return plan

    def store_document(
        self, caller: Caller, scope: str, path: str, body: str, written_on: date | None
    ) -> sync.Stored:
        caller.needs("sync")
        with transaction(self.engine) as session:
            return sync.store(
                session, self.embedder, caller.workspace_id, scope, path, body, written_on
            )
