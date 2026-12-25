"use client";

import Link from "next/link";
import { type ReactNode, type SubmitEvent, useState } from "react";
import { BUTTON, FIELD } from "@/components/button";
import { Copyable } from "@/components/copyable";
import { LINK } from "@/components/fact";
import { type Decision, useSigning } from "@/components/sign";
import { When } from "@/components/when";
import type { Access, Me, Scope } from "@/lib/schema";

const MAY = [
  ["recall", "search and read"],
  ["propose", "propose facts"],
  ["sync", "add documents"],
] as const;
/** Adding documents is for the command line, which has a token. */
const AN_AGENT_MAY = MAY.slice(0, 2);

const inWords = (scopes: string[]) =>
  new Intl.ListFormat("en").format(
    MAY.filter(([scope]) => scopes.includes(scope)).map(([, name]) => name),
  );

const ROLES = [
  ["reviewer", "Reviewer, who decides on facts"],
  ["reader", "Reader, who looks and searches"],
  ["owner", "Owner, who also lets people and programs in"],
] as const;

/** Everything that can get in or say what is true. Each change asks for a signature. */
export function Lists({ access, folders, me }: { access: Access; folders: Scope[]; me: Me }) {
  const [link, setLink] = useState<{ to: string; url: string } | null>(null);
  const { sign, window: signing } = useSigning(([done]) => {
    // What follows the "#" stays in the browser, so the code is in no log on the way.
    if (done?.secret) setLink({ to: done.subject, url: `${location.origin}/join#${done.secret}` });
  });
  const owner = me.role === "owner";
  const { people, tokens, requests, invitations } = access;
  return (
    <>
      {signing}
      <List title="People">
        {people.map(({ id, name, role, passkeys }) => (
          <Row
            key={id}
            action={
              owner &&
              people.length > 1 && (
                <Button wrong onClick={() => sign([{ decision: "revoke", what: "member", id }])}>
                  Remove
                </Button>
              )
            }
          >
            <p>
              <span className="font-medium">{name}</span>, {role}
            </p>
            <ul className="mt-2 grid gap-2">
              {passkeys.map((key) => (
                <li key={key.id} className="flex flex-wrap items-center gap-x-4 gap-y-1">
                  <div className="min-w-0 flex-1 basis-64">
                    <p>
                      Passkey {key.name}, created <When at={key.created_at} day />
                      {key.last_used_at && (
                        <>
                          , last used <When at={key.last_used_at} />
                        </>
                      )}
                    </p>
                    <p className="font-mono text-sm break-all text-faded">{key.fingerprint}</p>
                  </div>
                  {passkeys.length > 1 && (owner || name === me.name) && (
                    <Button
                      wrong
                      onClick={() => sign([{ decision: "revoke", what: "passkey", id: key.id }])}
                    >
                      Revoke
                    </Button>
                  )}
                </li>
              ))}
            </ul>
          </Row>
        ))}
        {invitations.map(({ name, role, expires_at: until }) => (
          <Row key={`${name} ${until}`}>
            <p>
              <span className="font-medium">{name}</span>, {role}
            </p>
            <p className="text-faded">
              Invited. The link works until <When at={until} />.
            </p>
          </Row>
        ))}
      </List>
      {link && (
        <div className="mt-4" role="status">
          <p className="mb-2 font-medium">
            Send this link to {link.to}. It works once, and nobody can show it again.
          </p>
          <Copyable text={link.url} />
        </div>
      )}
      <div className="mt-4 flex flex-wrap items-end gap-3">
        {owner && <Invite sign={sign} />}
        <Button onClick={() => sign([{ decision: "add_device" }])}>
          Add another device of mine
        </Button>
      </div>

      {requests.length > 0 && (
        <List title="Accounts that want in">
          {requests.map(({ id, account, client, issuer, last_at: last }) => (
            <Row key={id}>
              <p>
                <span className="font-mono font-medium">{account}</span>, with {client}
              </p>
              <p className="text-faded">
                Signed in at <span className="break-all">{issuer}</span>, last tried{" "}
                <When at={last} />. Whoever it is sees the same code in their agent. Compare the two
                before you let them in.
              </p>
              {owner && (
                <LetIn
                  onSubmit={(name, scopes) =>
                    sign([{ decision: "let_in", request: id, name, scopes }])
                  }
                />
              )}
            </Row>
          ))}
        </List>
      )}

      <List title="Programs">
        {tokens.map(({ id, name, scopes, created_at: created, expires_at: until, account }) => (
          <Row
            key={id}
            action={
              owner && (
                <Button wrong onClick={() => sign([{ decision: "revoke", what: "token", id }])}>
                  Revoke
                </Button>
              )
            }
          >
            <p className="font-medium">{name}</p>
            <p className="text-faded">
              May {inWords(scopes)}. {account ? `Account ${account}, let in` : "Token, created"}{" "}
              <When at={created} day />
              {until ? (
                <>
                  , works until <When at={until} day />.
                </>
              ) : (
                ", works until it is revoked."
              )}
            </p>
          </Row>
        ))}
        {tokens.length === 0 && <Row>No program has a token or an account.</Row>}
      </List>
      <p className="mt-4">
        <Link href="/connect" className={LINK}>
          Connect an agent
        </Link>
      </p>

      <List title="Folders">
        {folders.map(({ name, uri, origin, documents, signature }) => (
          <Row
            key={name}
            action={
              owner && (
                <Button
                  onClick={() =>
                    sign([{ decision: origin === "owner" ? "disown" : "vouch", scope: name }])
                  }
                >
                  {origin === "owner" ? "I did not write it" : "I wrote it"}
                </Button>
              )
            }
          >
            <p>
              <span className="font-medium">{name}</span>, {documents}{" "}
              {documents === 1 ? "document" : "documents"}
            </p>
            <p className="text-faded">
              {origin === "owner"
                ? "An owner wrote it. What a model reads in it counts, marked as unreviewed."
                : "Nobody has said who wrote it. What a model reads in it waits in the inbox."}
              {signature && <> Signature {signature}.</>}
            </p>
            <p className="font-mono text-sm break-all text-faded">{uri}</p>
          </Row>
        ))}
        {folders.length === 0 && <Row>The memory holds no folder yet.</Row>}
      </List>
    </>
  );
}

const List = ({ title, children }: { title: string; children: ReactNode }) => (
  <section aria-label={title} className="mt-10">
    <h2 className="text-xl font-semibold">{title}</h2>
    <ul className="mt-3 border-t border-rule">{children}</ul>
  </section>
);

const Row = ({ action, children }: { action?: ReactNode; children: ReactNode }) => (
  <li className="flex flex-wrap items-start gap-x-6 gap-y-3 border-b border-rule px-3 py-3 odd:bg-bar">
    <div className="min-w-0 flex-1 basis-72">{children}</div>
    {action}
  </li>
);

const Button = ({
  wrong,
  onClick,
  children,
}: {
  wrong?: boolean;
  onClick: () => void;
  children: ReactNode;
}) => (
  <button type="button" onClick={onClick} className={wrong ? BUTTON.wrong : BUTTON.plain}>
    {children}
  </button>
);

type AgentScope = (typeof MAY)[0 | 1][0];

function LetIn({ onSubmit }: { onSubmit: (name: string, scopes: AgentScope[]) => void }) {
  const submit = (event: SubmitEvent<HTMLFormElement>) => {
    event.preventDefault();
    const given = new FormData(event.currentTarget);
    const scopes = AN_AGENT_MAY.map(([scope]) => scope).filter((scope) => given.has(scope));
    onSubmit(String(given.get("name")).trim(), scopes as AgentScope[]);
  };
  return (
    <form onSubmit={submit} className="mt-3 flex flex-wrap items-end gap-x-6 gap-y-3">
      <label className="grid gap-1">
        Name it, such as the person and the agent
        <input name="name" required pattern=".*\S.*" maxLength={100} className={`${FIELD} w-64`} />
      </label>
      {AN_AGENT_MAY.map(([scope, name]) => (
        <label key={scope} className="flex min-h-11 items-center gap-2">
          {/* An agent that may not search has no use for the memory. */}
          <input
            type="checkbox"
            name={scope}
            defaultChecked
            required={scope === "recall"}
            className="size-5 accent-stamp"
          />
          It may {name}
        </label>
      ))}
      <button type="submit" className={BUTTON.plain}>
        Let it in
      </button>
    </form>
  );
}

function Invite({ sign }: { sign: (decisions: Decision[]) => void }) {
  const submit = (event: SubmitEvent<HTMLFormElement>) => {
    event.preventDefault();
    const given = new FormData(event.currentTarget);
    const role = ROLES.find(([one]) => one === given.get("role"))?.[0] ?? "reader";
    sign([{ decision: "invite", name: String(given.get("name")).trim(), role }]);
  };
  return (
    <form onSubmit={submit} className="flex flex-wrap items-end gap-3">
      <label className="grid gap-1">
        Name
        <input name="name" required pattern=".*\S.*" maxLength={100} className={`${FIELD} w-48`} />
      </label>
      <label className="grid min-w-0 gap-1">
        Role
        <select name="role" className={`${FIELD} w-full min-w-0`}>
          {ROLES.map(([role, about]) => (
            <option key={role} value={role}>
              {about}
            </option>
          ))}
        </select>
      </label>
      <button type="submit" className={BUTTON.plain}>
        Invite
      </button>
    </form>
  );
}
