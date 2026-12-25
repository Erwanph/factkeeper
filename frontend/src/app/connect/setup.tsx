"use client";

import Link from "next/link";
import { type ReactNode, type SubmitEvent, useState } from "react";
import { BUTTON, FIELD } from "@/components/button";
import { Copyable } from "@/components/copyable";
import { LINK } from "@/components/fact";
import { useSigning } from "@/components/sign";

const MAY = [
  ["recall", "Search and read"],
  ["propose", "Propose facts"],
  ["sync", "Add documents"],
] as const;

type Scope = (typeof MAY)[number][0];

/** The commands for each agent. A new token stands in them until the page is left. */
export function Setup({
  url,
  api,
  open,
  issuer,
  role,
}: {
  url: string;
  api: string;
  open: string[];
  issuer: string | null;
  role?: string;
}) {
  const [token, setToken] = useState<string | null>(null);
  const needed = open.length === 0;
  // An agent that can sign in by itself opens a page in the browser, and no token passes through
  // anybody's hands.
  const signsIn = needed && issuer !== null && !token;
  const missing = needed && !signsIn && !token ? "PASTE_YOUR_TOKEN_HERE" : token;
  const allowed = MAY.filter(([scope]) => open.includes(scope)).map(([, name]) => name);
  return (
    <>
      <section aria-labelledby="token" className="mt-8">
        <h2 id="token" className="text-xl font-semibold">
          Token
        </h2>
        <p className="mt-2 max-w-prose text-faded">
          {issuer &&
            `Agents can sign in at ${issuer}, and an owner lets each new account in on the Access page. That needs no token. `}
          {needed
            ? issuer
              ? "A token is for the command line, and for agents that cannot open a browser."
              : "An agent needs a token to get in."
            : `Without a token, a program that reaches this service may: ${inWords(allowed)}. With a token of its own you see which agent asked, and you can take its access away.`}
        </p>
        {token ? (
          <div className="mt-4">
            <p className="mb-2 font-medium" role="status">
              Here is the token. Nobody can show it again, so keep it now. The commands below hold
              it already.
            </p>
            <Copyable text={token} />
          </div>
        ) : role === "owner" ? (
          <details open={needed && !issuer} className="mt-4">
            <summary className="cursor-pointer font-medium text-stamp">Create a token</summary>
            <NewToken onCreated={setToken} />
          </details>
        ) : (
          <p className="mt-4">
            {role ? (
              "Ask an owner for a token."
            ) : (
              <>
                <Link href="/sign-in?next=/connect" className={LINK}>
                  Sign in
                </Link>{" "}
                as an owner to create one.
              </>
            )}
          </p>
        )}
      </section>

      <Way name="Claude Code">
        <p>Run this once. It then works in every project.</p>
        <Copyable
          text={[
            `claude mcp add --scope user --transport http factkeeper ${url}`,
            missing && `--header "Authorization: Bearer ${missing}"`,
          ]
            .filter(Boolean)
            .join(" ")}
        />
        {signsIn && (
          <>
            <p>Then sign in. Your browser opens for it.</p>
            <Copyable text="claude mcp login factkeeper" />
          </>
        )}
      </Way>

      <Way name="Hermes Agent">
        {signsIn ? (
          <>
            <p>
              Add this to its <code className="font-mono text-sm">config.yaml</code>. The browser
              opens when it connects for the first time.
            </p>
            <Copyable
              text={["mcp_servers:", "  factkeeper:", `    url: "${url}"`, "    auth: oauth"].join(
                "\n",
              )}
            />
          </>
        ) : (
          <>
            <p>
              Run this, then <code className="font-mono text-sm">/reload mcp</code> in a chat that
              is open already.
              {missing
                ? " Say yes when it asks whether the server needs authentication, and paste the token."
                : " Say no when it asks whether the server needs authentication."}
            </p>
            <Copyable text={`hermes mcp add factkeeper --url ${url}`} />
          </>
        )}
      </Way>

      <Way name="Another agent">
        <p>Most take this form in their settings for MCP servers.</p>
        <Copyable
          text={servers({
            type: "http",
            url,
            ...(missing && { headers: { Authorization: `Bearer ${missing}` } }),
          })}
        />
        <p className="max-w-prose">
          One that can only start programs runs the command line tool instead. Install that first,
          from the top folder of the repository. It needs{" "}
          <a href="https://docs.astral.sh/uv/" className={LINK}>
            uv
          </a>
          .
        </p>
        <Copyable text="uv tool install --python 3.12 ./backend" />
        <Copyable
          text={servers({
            command: "factkeeper",
            args: ["mcp"],
            env: { FACTKEEPER_URL: api, ...(missing && { FACTKEEPER_TOKEN: missing }) },
          })}
        />
      </Way>

      <Way name="Teach it when to ask">
        <p className="max-w-prose">
          A skill tells the agent when to ask the memory first, how to cite what comes back, and
          what it must never propose. It explains the MCP tools and the commands, and an agent needs
          only one of the two. Copy the folder{" "}
          <code className="font-mono text-sm">skills/factkeeper-memory</code> from the repository
          into the place where your agent keeps its skills:{" "}
          <code className="font-mono text-sm">~/.claude/skills</code> for Claude Code and{" "}
          <code className="font-mono text-sm">~/.hermes/skills</code> for Hermes Agent.
        </p>
      </Way>
    </>
  );
}

const servers = (factkeeper: object) => JSON.stringify({ mcpServers: { factkeeper } }, null, 2);

const inWords = (names: string[]) =>
  new Intl.ListFormat("en").format(names.map((name) => name.toLowerCase()));

const Way = ({ name, children }: { name: string; children: ReactNode }) => (
  <section aria-label={name} className="mt-10 grid grid-cols-[minmax(0,1fr)] gap-3">
    <h2 className="text-xl font-semibold">{name}</h2>
    {children}
  </section>
);

function NewToken({ onCreated }: { onCreated: (token: string) => void }) {
  const { sign, window } = useSigning(([done]) => done?.secret && onCreated(done.secret));
  const [scopes, setScopes] = useState<Scope[]>(["recall", "propose"]);
  const submit = (event: SubmitEvent<HTMLFormElement>) => {
    event.preventDefault();
    const given = new FormData(event.currentTarget);
    const days = Number(given.get("days"));
    const name = String(given.get("name")).trim();
    sign([{ decision: "create_token", name, scopes, ...(days && { days }) }]);
  };
  return (
    <>
      <form onSubmit={submit} className="mt-4 grid justify-items-start gap-4 bg-bar p-4">
        <label className="grid gap-1">
          Name, such as the agent and the machine
          <input
            name="name"
            required
            pattern=".*\S.*"
            maxLength={100}
            placeholder="Claude Code on my laptop"
            className={`${FIELD} w-full max-w-sm`}
          />
        </label>
        <fieldset className="flex flex-wrap gap-x-6">
          <legend>It may</legend>
          {MAY.map(([scope, name]) => (
            <label key={scope} className="flex min-h-11 items-center gap-2">
              <input
                type="checkbox"
                checked={scopes.includes(scope)}
                onChange={({ target }) =>
                  setScopes((now) =>
                    target.checked ? [...now, scope] : now.filter((one) => one !== scope),
                  )
                }
                className="size-5 accent-stamp"
              />
              {name}
            </label>
          ))}
        </fieldset>
        <label className="grid gap-1">
          It works for
          <select name="days" defaultValue="90" className={FIELD}>
            <option value="30">30 days</option>
            <option value="90">90 days</option>
            <option value="365">A year</option>
            <option value="0">Until I revoke it</option>
          </select>
        </label>
        <button type="submit" disabled={scopes.length === 0} className={BUTTON.main}>
          Create the token
        </button>
      </form>
      {window}
    </>
  );
}
