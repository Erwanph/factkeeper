"""The tables behind Factkeeper.

Three rules shape them. docs/adr explains why.

1. Every key starts with workspace_id, and so does every foreign key. A row cannot point
   into another workspace, and code cannot load a row without naming its workspace.
2. The original text is kept, with every past version. Facts point at positions in it.
3. How a fact became trusted is part of the fact, and the database refuses the combinations
   that would let an agent trust its own writing.
"""

from datetime import date, datetime
from decimal import Decimal
from typing import Any

from pgvector.sqlalchemy import Vector
from sqlalchemy import (
    ARRAY,
    BigInteger,
    CheckConstraint,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Identity,
    Index,
    MetaData,
    Numeric,
    Text,
    UniqueConstraint,
    false,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB, TSVECTOR
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

# Every embedding model that was compared gives vectors of this width. See benchmark/embedding.
EMBEDDING_WIDTH = 384
ENTITY_KINDS = ("person", "team", "system", "tool", "decision", "topic")


class Base(DeclarativeBase):
    metadata = MetaData(
        naming_convention={
            "ix": "ix_%(table_name)s_%(column_0_N_name)s",
            "uq": "uq_%(table_name)s_%(column_0_N_name)s",
            "ck": "ck_%(table_name)s_%(constraint_name)s",
            "fk": "fk_%(table_name)s_%(column_0_N_name)s",
            "pk": "pk_%(table_name)s",
        }
    )
    type_annotation_map = {  # noqa: RUF012 (SQLAlchemy reads this as a plain class attribute)
        str: Text,
        int: BigInteger,
        datetime: DateTime(timezone=True),
        dict[str, Any]: JSONB,
        list[str]: ARRAY(Text),
    }


def refers_to(table: str, column: str) -> ForeignKeyConstraint:
    """A foreign key that also has to match on workspace_id. Deleting the target is refused."""
    return ForeignKeyConstraint(["workspace_id", column], [f"{table}.workspace_id", f"{table}.id"])


def part_of(table: str, column: str) -> ForeignKeyConstraint:
    """Like refers_to, for rows that have no meaning without the target and go with it."""
    return ForeignKeyConstraint(
        ["workspace_id", column],
        [f"{table}.workspace_id", f"{table}.id"],
        ondelete="CASCADE",
    )


def one_of(column: str, *values: str) -> CheckConstraint:
    """Text plus a check instead of a Postgres enum, which is awkward to change later."""
    allowed = ", ".join(f"'{value}'" for value in values)
    return CheckConstraint(f"{column} IN ({allowed})", name=column)


class Workspace(Base):
    """One separate memory. Nothing is shared between two workspaces."""

    __tablename__ = "workspaces"
    __table_args__ = (CheckConstraint("slug ~ '^[a-z0-9][a-z0-9-]{0,62}$'", name="slug"),)

    id: Mapped[int] = mapped_column(Identity(always=True), primary_key=True)
    slug: Mapped[str] = mapped_column(unique=True)
    name: Mapped[str]
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())


class InWorkspace:
    """The two columns that identify a row in every table below."""

    workspace_id: Mapped[int] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE"), primary_key=True, sort_order=-2
    )
    # A small number rather than a UUID, because agents pay for it: a citation such as F1234
    # costs about 3 tokens, a UUID about 23.
    id: Mapped[int] = mapped_column(Identity(always=True), primary_key=True, sort_order=-1)


class Searchable:
    """What search needs to find a row by its words and by its meaning. See memory/search.py."""

    tokens: Mapped[int]
    # Stemmed for English and for Indonesian. A passage adds its path and heading.
    search: Mapped[Any] = mapped_column(TSVECTOR, deferred=True)
    # Has no index on purpose. Reading every vector is exact, and fast enough up to the size
    # measured in docs/adr/0005-search.md. Migration 0006 keeps the vector inside its row.
    embedding: Mapped[Any] = mapped_column(Vector(EMBEDDING_WIDTH), deferred=True)


class Member(InWorkspace, Base):
    """A person. Only people can decide about what an agent proposes."""

    __tablename__ = "members"
    __table_args__ = (
        UniqueConstraint("workspace_id", "subject"),
        one_of("role", "owner", "reviewer", "reader"),
    )

    # What identifies them to a passkey, or "issuer|user" for an identity provider.
    subject: Mapped[str]
    display_name: Mapped[str]
    role: Mapped[str]
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())
    removed_at: Mapped[datetime | None]


class Passkey(InWorkspace, Base):
    """What a person signs in and decides with. The secret half never leaves their device.

    A passkey that is not used any more stays here, because it proves what was signed with it.
    """

    __tablename__ = "passkeys"
    __table_args__ = (refers_to("members", "member_id"),)

    member_id: Mapped[int]
    name: Mapped[str]
    credential_id: Mapped[bytes] = mapped_column(unique=True)
    public_key: Mapped[bytes]
    sign_count: Mapped[int]
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())
    last_used_at: Mapped[datetime | None]
    revoked_at: Mapped[datetime | None]


class Invitation(InWorkspace, Base):
    """Lets somebody create a passkey, once."""

    __tablename__ = "invitations"
    __table_args__ = (
        refers_to("signatures", "signature_id"),
        refers_to("members", "member_id"),
        one_of("role", "owner", "reviewer", "reader"),
    )

    # Empty when it was made on the command line, by somebody who can open the database.
    signature_id: Mapped[int | None]
    # Set when a member wants to use one more device.
    member_id: Mapped[int | None]
    name: Mapped[str]
    role: Mapped[str]
    code_sha256: Mapped[bytes] = mapped_column(unique=True)
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())
    expires_at: Mapped[datetime]
    used_at: Mapped[datetime | None]


class SignIn(InWorkspace, Base):
    """One browser in which a person is signed in. It may look. Every change needs the passkey."""

    __tablename__ = "sign_ins"
    __table_args__ = (part_of("members", "member_id"),)

    member_id: Mapped[int]
    token_sha256: Mapped[bytes] = mapped_column(unique=True)
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())
    expires_at: Mapped[datetime]


class Challenge(Base):
    """What a passkey is asked to sign. It goes with the answer, so no answer counts twice."""

    __tablename__ = "challenges"
    __table_args__ = (one_of("purpose", "join", "sign_in", "sign"),)

    value: Mapped[bytes] = mapped_column(primary_key=True)
    purpose: Mapped[str]
    detail: Mapped[dict[str, Any]]
    expires_at: Mapped[datetime]


class Signature(InWorkspace, Base):
    """What a person decided with one touch of their passkey: about facts, folders and access.

    The document is kept word for word. Its hash is what the passkey signed, so anybody can check
    later that the person decided exactly this, without having to trust this database. A trigger
    refuses to change or delete a row.
    """

    __tablename__ = "signatures"
    __table_args__ = (refers_to("members", "member_id"), refers_to("passkeys", "passkey_id"))

    member_id: Mapped[int]
    passkey_id: Mapped[int]
    document: Mapped[str]
    client_data: Mapped[bytes]
    authenticator_data: Mapped[bytes]
    signature: Mapped[bytes]
    signed_at: Mapped[datetime] = mapped_column(server_default=func.now())


class ApiToken(InWorkspace, Base):
    """What an agent or a script signs in with: a secret from this service, or an account at the
    identity provider. There is no scope for approving facts.
    """

    __tablename__ = "api_tokens"
    __table_args__ = (
        refers_to("signatures", "signature_id"),
        CheckConstraint(
            "cardinality(scopes) > 0 AND scopes <@ ARRAY['recall', 'propose', 'sync']",
            name="scopes",
        ),
        CheckConstraint(
            "num_nonnulls(token_sha256, subject) = 1 AND (issuer IS NULL) = (subject IS NULL)",
            name="secret_or_account",
        ),
        Index(
            "uq_api_tokens_account",
            "workspace_id",
            "issuer",
            "subject",
            unique=True,
            postgresql_where=text("revoked_at IS NULL"),
        ),
    )

    signature_id: Mapped[int]
    name: Mapped[str]
    token_sha256: Mapped[bytes | None] = mapped_column(unique=True)
    issuer: Mapped[str | None]
    subject: Mapped[str | None]
    scopes: Mapped[list[str]]
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())
    expires_at: Mapped[datetime | None]
    revoked_at: Mapped[datetime | None]


class AccessRequest(InWorkspace, Base):
    """An account from the identity provider that came to the door. An owner can let it in."""

    __tablename__ = "access_requests"
    __table_args__ = (UniqueConstraint("workspace_id", "issuer", "subject"),)

    issuer: Mapped[str]
    subject: Mapped[str]
    client: Mapped[str]
    last_at: Mapped[datetime] = mapped_column(server_default=func.now())


class Source(InWorkspace, Base):
    """Something Factkeeper reads from: a folder, one note, or one agent session."""

    __tablename__ = "sources"
    __table_args__ = (
        refers_to("signatures", "signature_id"),
        UniqueConstraint("workspace_id", "uri"),
        UniqueConstraint("workspace_id", "name"),
        CheckConstraint("name ~ '^[a-z0-9][a-z0-9._-]{0,62}$'", name="name"),
        one_of("kind", "folder", "note", "session"),
        one_of("origin", "owner", "imported", "agent"),
        # Saying "I wrote this" lets a rule trust the facts in it, so a person has to sign it.
        CheckConstraint("origin <> 'owner' OR signature_id IS NOT NULL", name="owner_signed"),
    )

    kind: Mapped[str]
    name: Mapped[str]
    uri: Mapped[str]
    # Who wrote the text. It decides whether a rule may trust facts found in it.
    origin: Mapped[str]
    signature_id: Mapped[int | None]
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())
    synced_at: Mapped[datetime | None]


class Document(InWorkspace, Base):
    """One version of one file. A changed file adds a row and retires the previous one.

    recorded_at and retired_at say when Factkeeper had this version. written_on and ended_on
    say when it was the text of the file, as far as Git or the file system knows.
    """

    __tablename__ = "documents"
    __table_args__ = (
        part_of("sources", "source_id"),
        Index(
            "uq_documents_current_version",
            "workspace_id",
            "source_id",
            "path",
            unique=True,
            postgresql_where=text("retired_at IS NULL"),
        ),
    )

    source_id: Mapped[int]
    path: Mapped[str]
    body: Mapped[str]
    sha256: Mapped[bytes]
    written_on: Mapped[date | None]
    ended_on: Mapped[date | None]
    recorded_at: Mapped[datetime] = mapped_column(server_default=func.now())
    retired_at: Mapped[datetime | None]


class Passage(InWorkspace, Searchable, Base):
    """An exact slice of a document, the unit that search returns."""

    __tablename__ = "passages"
    __table_args__ = (
        part_of("documents", "document_id"),
        UniqueConstraint("workspace_id", "document_id", "position"),
        CheckConstraint(
            "start_char >= 0 AND end_char - start_char = char_length(body)", name="range"
        ),
        Index(None, "search", postgresql_using="gin"),
    )

    document_id: Mapped[int]
    position: Mapped[int]
    heading: Mapped[str | None]
    body: Mapped[str]
    start_char: Mapped[int]
    end_char: Mapped[int]
    # When a model looked for facts in it. Text that did not change is not read a second time.
    read_at: Mapped[datetime | None]


class Entity(InWorkspace, Base):
    """A person, team, system, tool, decision or topic that facts talk about."""

    __tablename__ = "entities"
    __table_args__ = (one_of("kind", *ENTITY_KINDS),)

    kind: Mapped[str]
    name: Mapped[str]
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())


class EntityAlias(InWorkspace, Base):
    """A name of an entity, its own name included. Two entities may share one."""

    __tablename__ = "entity_aliases"
    __table_args__ = (
        part_of("entities", "entity_id"),
        UniqueConstraint("workspace_id", "entity_id", "alias"),
        Index(None, "workspace_id", "key"),
    )

    entity_id: Mapped[int]
    alias: Mapped[str]
    # The same for every way of writing the name. See text/names.py.
    key: Mapped[str]


class Fact(InWorkspace, Searchable, Base):
    """One statement, when it was true, and how it became trusted.

    Two clocks run side by side. valid_from and valid_to say when the statement was true in
    the world. recorded_at, decided_at and retired_at say what Factkeeper believed, and when.

    A trigger keeps what a person decided: only another signed decision can change it.
    """

    __tablename__ = "facts"
    __table_args__ = (
        refers_to("sources", "source_id"),
        refers_to("entities", "subject_id"),
        refers_to("entities", "object_id"),
        refers_to("members", "proposed_by_member_id"),
        refers_to("api_tokens", "proposed_by_token_id"),
        refers_to("members", "decided_by_member_id"),
        refers_to("signatures", "signature_id"),
        refers_to("facts", "superseded_by_id"),
        refers_to("facts", "replaces_id"),
        one_of("status", "proposed", "active", "superseded", "rejected"),
        one_of("origin", "owner", "imported", "agent"),
        CheckConstraint("num_nonnulls(object_id, object_text) = 1", name="one_object"),
        CheckConstraint("valid_to > valid_from", name="valid_range"),
        CheckConstraint(
            "num_nonnulls(proposed_by_member_id, proposed_by_token_id) <= 1", name="one_author"
        ),
        # A token belongs to an agent, so it cannot claim that the owner wrote something.
        CheckConstraint(
            "proposed_by_token_id IS NULL OR origin = 'agent'", name="token_writes_as_agent"
        ),
        # Nothing leaves 'proposed' without a recorded decision by exactly one person or rule.
        CheckConstraint(
            "CASE WHEN status = 'proposed'"
            " THEN decided_at IS NULL AND num_nonnulls(decided_by_member_id, decided_by_rule) = 0"
            " ELSE decided_at IS NOT NULL"
            " AND num_nonnulls(decided_by_member_id, decided_by_rule) = 1 END",
            name="decision_is_recorded",
        ),
        # A person decides with a signature. `factkeeper verify` checks that it is a real one.
        CheckConstraint(
            "num_nonnulls(decided_by_member_id, signature_id) <> 1", name="person_signed"
        ),
        # A rule may trust what the owner wrote. Anything else needs a person.
        CheckConstraint(
            "decided_by_rule IS NULL OR origin = 'owner' OR status = 'rejected'",
            name="rule_trusts_only_owner",
        ),
        CheckConstraint(
            "CASE WHEN status = 'superseded'"
            " THEN num_nonnulls(superseded_by_id, valid_to, retired_at) = 3"
            " ELSE num_nonnulls(superseded_by_id, retired_at) = 0 END",
            name="superseded_is_closed",
        ),
        Index(None, "workspace_id", "subject_id", "status"),
        Index(None, "workspace_id", "object_id", "status"),
        Index(None, "search", postgresql_using="gin"),
    )

    # The scope it belongs to. Empty when an agent proposed it without naming one.
    source_id: Mapped[int | None]
    subject_id: Mapped[int]
    predicate: Mapped[str]
    # What the subject relates to: another entity, or a plain value such as "PostgreSQL 18".
    object_id: Mapped[int | None]
    object_text: Mapped[str | None]
    # Subject, predicate and object as one line. This is what a person approves, so it stays as it
    # was even when an entity gets another name later.
    statement: Mapped[str]

    # Days, not instants, because documents date decisions by day. NULL means unknown or open.
    valid_from: Mapped[date | None]
    valid_to: Mapped[date | None]
    # The date of the first text that says so. The fact may have been true for longer.
    stated_on: Mapped[date]

    status: Mapped[str]
    # The most trusted origin among the texts that state this fact.
    origin: Mapped[str]
    recorded_at: Mapped[datetime] = mapped_column(server_default=func.now())
    # Both empty means the extraction pipeline found the fact.
    proposed_by_member_id: Mapped[int | None]
    proposed_by_token_id: Mapped[int | None]
    # The program of the agent, such as "claude-code 2.1", as it names itself.
    proposed_with: Mapped[str | None]
    # An active fact with decided_by_rule set is what the interface calls "unreviewed".
    decided_by_member_id: Mapped[int | None]
    decided_by_rule: Mapped[str | None]
    decided_at: Mapped[datetime | None]
    signature_id: Mapped[int | None]
    superseded_by_id: Mapped[int | None]
    retired_at: Mapped[datetime | None]
    # The fact that a proposal wants to replace. Nothing happens to it before a person agrees.
    replaces_id: Mapped[int | None]


class FactPair(Base):
    """Two facts about the same thing that may not both be true."""

    __tablename__ = "fact_pairs"
    __table_args__ = (
        part_of("facts", "older_id"),
        part_of("facts", "newer_id"),
        CheckConstraint("older_id < newer_id", name="order"),
        one_of("verdict", "same", "replaced", "contradiction", "fine"),
    )

    workspace_id: Mapped[int] = mapped_column(primary_key=True)
    # The order in which they were recorded. Which of them is true is another question.
    older_id: Mapped[int] = mapped_column(primary_key=True)
    newer_id: Mapped[int] = mapped_column(primary_key=True)
    # Empty until a model has compared them.
    verdict: Mapped[str | None]


class FactQuote(Base):
    """Where a document supports a fact.

    Only the position is stored. The words are read from the document, so a quote cannot say
    something its source does not.

    An agent may cite a place as well. Such a quote is there for a reviewer, and never makes a fact
    count as something that the owner wrote.
    """

    __tablename__ = "fact_quotes"
    __table_args__ = (
        part_of("facts", "fact_id"),
        refers_to("documents", "document_id"),
        Index(None, "workspace_id", "document_id"),
        CheckConstraint("start_char >= 0 AND end_char > start_char", name="range"),
    )

    workspace_id: Mapped[int] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE"), primary_key=True
    )
    fact_id: Mapped[int] = mapped_column(primary_key=True)
    document_id: Mapped[int] = mapped_column(primary_key=True)
    start_char: Mapped[int] = mapped_column(primary_key=True)
    end_char: Mapped[int]
    by_agent: Mapped[bool] = mapped_column(server_default=false())


class Recall(InWorkspace, Base):
    """One question asked of the memory. Shows how often agents use it and what it costs them."""

    __tablename__ = "recalls"
    __table_args__ = (
        refers_to("api_tokens", "token_id"),
        one_of("interface", "mcp", "cli", "rest", "web"),
    )

    token_id: Mapped[int | None]
    interface: Mapped[str]
    # What called: "claude-code 2.1", as the program names itself.
    client: Mapped[str | None]
    query: Mapped[str]
    scope: Mapped[str | None]
    as_of: Mapped[date | None]
    budget_tokens: Mapped[int]
    returned_tokens: Mapped[int]
    # Zero when nothing relevant was found.
    item_count: Mapped[int]
    latency_ms: Mapped[int]
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())


class ModelCall(Base):
    """One call to a language model. Every cost shown anywhere is computed from these rows."""

    __tablename__ = "model_calls"
    __table_args__ = (one_of("outcome", "ok", "truncated", "refused", "error"),)

    id: Mapped[int] = mapped_column(Identity(always=True), primary_key=True)
    # Empty for benchmark runs, which belong to no workspace.
    workspace_id: Mapped[int | None] = mapped_column(
        ForeignKey("workspaces.id", ondelete="SET NULL")
    )
    run_id: Mapped[str] = mapped_column(index=True)
    role: Mapped[str]
    provider: Mapped[str]
    model: Mapped[str]
    input_tokens: Mapped[int]
    cached_tokens: Mapped[int]
    output_tokens: Mapped[int]
    # What was charged, and what the same tokens cost at the paid model's list price.
    # With a free model the first is zero, and only the second makes a comparison possible.
    billed_usd: Mapped[Decimal] = mapped_column(Numeric(12, 6))
    list_price_usd: Mapped[Decimal] = mapped_column(Numeric(12, 6))
    latency_ms: Mapped[int]
    outcome: Mapped[str]
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())


class AuditEvent(InWorkspace, Base):
    """Who did what. A trigger refuses to change or delete a row, unless its workspace goes."""

    __tablename__ = "audit_events"
    __table_args__ = (
        one_of("actor_kind", "member", "agent", "rule", "system"),
        Index(None, "workspace_id", "happened_at"),
    )

    happened_at: Mapped[datetime] = mapped_column(server_default=func.now())
    actor_kind: Mapped[str]
    actor: Mapped[str]
    action: Mapped[str]
    subject: Mapped[str]
    detail: Mapped[dict[str, Any]] = mapped_column(server_default=text("'{}'::jsonb"))
