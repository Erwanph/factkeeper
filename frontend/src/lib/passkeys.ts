import type { Failure } from "./api";

type Json = Record<string, unknown>;
type Answer = { ok: true; value: Json } | Failure;

/** Create a passkey on this device. The browser asks for a PIN, a finger or a face. */
export const createPasskey = (options: Json) =>
  answer(() => {
    const publicKey = PublicKeyCredential.parseCreationOptionsFromJSON(
      options as unknown as PublicKeyCredentialCreationOptionsJSON,
    );
    return navigator.credentials.create({ publicKey });
  });

/**
 * Let a passkey answer. With a document, it signs exactly that document: what it gets is the hash
 * of the text that this page shows, and not one that a server sent along.
 */
export const askPasskey = (options: Json, document?: string) =>
  answer(async () => {
    const publicKey = PublicKeyCredential.parseRequestOptionsFromJSON(
      options as unknown as PublicKeyCredentialRequestOptionsJSON,
    );
    if (document !== undefined) {
      const text = new TextEncoder().encode(document);
      publicKey.challenge = await crypto.subtle.digest("SHA-256", text);
    }
    return navigator.credentials.get({ publicKey });
  });

async function answer(ask: () => Promise<Credential | null>): Promise<Answer> {
  if (!("PublicKeyCredential" in window)) {
    return failed("This browser cannot use passkeys.", "Open this page in a current browser.");
  }
  try {
    const credential = (await ask()) as PublicKeyCredential;
    return { ok: true, value: { ...credential.toJSON() } };
  } catch (error) {
    const name = error instanceof DOMException ? error.name : "";
    if (name === "NotAllowedError") {
      return failed(
        "No passkey answered.",
        "You closed the window, or it took too long. Try again.",
      );
    }
    if (name === "InvalidStateError") {
      return failed("This device has a passkey here already.", "Sign in with it.");
    }
    if (name === "SecurityError") {
      return failed("Passkeys do not work at this address.", "Open the address of the web app.");
    }
    throw error;
  }
}

const failed = (reason: string, hint: string): Failure => ({ ok: false, status: 0, reason, hint });

/** What to call the passkey of this device in a list, such as "Chrome on Windows". */
export function thisDevice(): string {
  const agent = navigator.userAgent;
  const first = (names: [RegExp, string][], otherwise: string) =>
    names.find(([pattern]) => pattern.test(agent))?.[1] ?? otherwise;
  // Edge also says that it is Chrome, and Chrome also says that it is Safari.
  const browser = first(
    [
      [/Edg\//, "Edge"],
      [/Firefox\//, "Firefox"],
      [/Chrome\//, "Chrome"],
      [/Safari\//, "Safari"],
    ],
    "A browser",
  );
  const system = first(
    [
      [/iPhone|iPad/, "iOS"],
      [/Android/, "Android"],
      [/Windows/, "Windows"],
      [/Mac OS/, "macOS"],
      [/Linux/, "Linux"],
    ],
    "an unknown system",
  );
  return `${browser} on ${system}`;
}
