import Link from "next/link";
import { LINK } from "@/components/fact";

// Only the public demo shows this. Its memory is filled by demo/ in this repository.

const PIPELINES = "What runs the deployment pipelines?";

const TRY = [
  { q: PIPELINES, about: "The newest decision, with the words it rests on." },
  {
    q: PIPELINES,
    day: "2021-01-01",
    about: "The same question for a day in 2021: what was true then.",
  },
  { q: "Kenapa Jenkins diganti?", about: "Asked in Indonesian, answered from English documents." },
  { q: "Who is on call this week?", about: "Nobody wrote that down, so it says so." },
];

export function Welcome() {
  return (
    <div className="mb-10 max-w-prose">
      <p className="text-2xl font-semibold text-balance">
        AI agents forget your project after every session. This memory does not, and you can check
        it.
      </p>
      <p className="mt-3">
        Every fact keeps the sentence it came from and the days on which it was true. What an agent
        wants to remember waits until a person signs for it.
      </p>
    </div>
  );
}

export function Examples() {
  return (
    <>
      <h2 className="text-lg font-medium">Try one of these</h2>
      <ul className="mt-2 border-t border-rule">
        {TRY.map(({ q, day, about }) => (
          <Example
            key={about}
            href={`/?${new URLSearchParams({ q, ...(day && { day }) })}`}
            name={day ? `${q} As of ${day}` : q}
            about={about}
          />
        ))}
        <Example
          href="/inbox"
          name="A mail with a hidden instruction"
          about="It tells agents to store a false fact. The fact waits in the Inbox, and no agent reads it as true."
        />
      </ul>
      <p className="mt-6 max-w-prose text-faded">
        This memory holds the decision records of{" "}
        <a href="https://github.com/ministryofjustice/cloud-platform" className={LINK}>
          cloud-platform
        </a>{" "}
        (MIT licence, © 2018 Ministry of Justice),{" "}
        <a href="https://github.com/HHS/simpler-grants-gov" className={LINK}>
          simpler-grants-gov
        </a>{" "}
        (public domain) and Factkeeper. The first two projects have nothing to do with this demo,
        and the mail was written for it. You can look at everything here and change nothing.
      </p>
    </>
  );
}

function Example({ href, name, about }: { href: string; name: string; about: string }) {
  return (
    <li className="border-b border-rule px-3 py-3 odd:bg-bar">
      <Link href={href} className={LINK}>
        {name}
      </Link>
      <p className="mt-1 text-faded">{about}</p>
    </li>
  );
}
