import type { Metadata } from "next";
import { WithCode } from "./with-code";

export const metadata: Metadata = { title: "Join" };

export default function Page() {
  return (
    <div className="max-w-prose">
      <h1 className="text-2xl font-semibold">You are invited</h1>
      <p className="mt-3">
        Create a passkey on this device. It shows who you are, and it signs what you approve. There
        is no password.
      </p>
      <WithCode />
    </div>
  );
}
