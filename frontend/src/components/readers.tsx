import type { Reader } from "@/lib/schema";
import { When } from "./when";

/** The programs that asked the memory in the last 30 days. */
export function Readers({ readers }: { readers: Reader[] }) {
  if (readers.length === 0) {
    return <p className="mt-4 bg-bar px-4 py-3">Nothing has asked in the last 30 days.</p>;
  }
  return (
    <div
      className="mt-4 overflow-x-auto"
      tabIndex={0}
      role="region"
      aria-label="Programs that asked"
    >
      <table className="w-full min-w-[36rem] text-left">
        <thead className="border-b border-rule text-faded">
          <tr>
            <th className="px-3 py-2 font-normal">Who</th>
            <th className="px-3 py-2 font-normal">Last asked</th>
            <th className="px-3 py-2 text-right font-normal">Questions</th>
            <th className="px-3 py-2 text-right font-normal">Tokens for each</th>
            <th className="px-3 py-2 text-right font-normal">Nothing found</th>
          </tr>
        </thead>
        <tbody>
          {readers.map(({ who, interface: way, recalls, tokens, empty, last }) => (
            <tr key={`${who} ${way}`} className="border-b border-rule odd:bg-bar">
              <td className="px-3 py-2">
                <span className="font-medium">{who}</span>{" "}
                <span className="text-faded">{WAYS[way] ?? way}</span>
              </td>
              <td className="px-3 py-2 font-mono text-sm">
                <When at={last} />
              </td>
              <Number value={recalls} />
              <Number value={Math.round(tokens / recalls)} />
              <Number value={empty} />
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

const WAYS: Record<string, string> = {
  mcp: "over MCP",
  rest: "over REST",
  cli: "on the command line",
  web: "in the web app",
};

const Number = ({ value }: { value: number }) => (
  <td className="px-3 py-2 text-right font-mono text-sm">{value.toLocaleString("en")}</td>
);
