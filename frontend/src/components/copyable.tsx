"use client";

import { useRef, useState } from "react";

/** Something to paste elsewhere. */
export function Copyable({ text }: { text: string }) {
  const pre = useRef<HTMLPreElement>(null);
  const [copied, setCopied] = useState("");
  const copy = async () => {
    try {
      await navigator.clipboard.writeText(text);
      setCopied(text);
    } catch {
      // The browser said no, or the page has no HTTPS. Then the keyboard has to do it.
      if (pre.current) getSelection()?.selectAllChildren(pre.current);
    }
  };
  return (
    <div className="flex border-y border-rule bg-bar">
      <pre
        ref={pre}
        tabIndex={0}
        className="min-w-0 flex-1 overflow-x-auto px-4 py-3 font-mono text-sm leading-6"
      >
        {text}
      </pre>
      <button
        type="button"
        onClick={copy}
        className="min-h-11 w-24 shrink-0 cursor-pointer border-l border-rule font-medium hover:text-stamp"
      >
        <span aria-live="polite">{copied === text ? "Copied" : "Copy"}</span>
      </button>
    </div>
  );
}
