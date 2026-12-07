/**
 * Agent Voice for Pi: speaks Pi's final reply and stops speech when you send a prompt.
 *
 * Install: copy or symlink into ~/.pi/agent/extensions/tokenvoice.ts (or run `tokenvoice install`).
 * Only acts inside a `tokenvoice run pi` session (TOKENVOICE_SESSION set). Posts are
 * fire-and-forget with a 500 ms timeout and never throw, so tokenvoiced being down is harmless.
 */
import { readFileSync } from "node:fs";
import { homedir } from "node:os";
import { join } from "node:path";

const TIMEOUT_MS = 500;
const VERSION = "pi/2"; // bump when a payload changes; tokenvoiced flags older copies (D5, D6)

export function dataDir(platform: string = process.platform, home: string = homedir()): string {
  if (process.env.TOKENVOICE_HOME) return process.env.TOKENVOICE_HOME;
  if (platform === "darwin") return join(home, "Library", "Application Support", "TokenVoice");
  return join(home, ".local", "share", "tokenvoice"); // a remote host set up by `tokenvoice remote setup`
}

async function post(path: string, body: object = {}): Promise<void> {
  try {
    const token = readFileSync(join(dataDir(), "token"), "utf8").trim();
    const port = Number(process.env.TOKENVOICE_PORT || 8765);
    await fetch(`http://127.0.0.1:${port}${path}`, {
      method: "POST",
      headers: { Authorization: `Bearer ${token}`, "Content-Type": "application/json", "X-TokenVoice-Adapter": VERSION },
      body: JSON.stringify(body),
      signal: AbortSignal.timeout(TIMEOUT_MS),
    });
  } catch {
    // tokenvoiced not running, no token, or timed out: stay silent
  }
}

/** Text of the last assistant message that has any text. */
export function lastAssistantText(messages: any[] | undefined): string | undefined {
  for (const m of [...(messages ?? [])].reverse()) {
    if (m?.role !== "assistant") continue;
    const content = typeof m.content === "string" ? [{ type: "text", text: m.content }] : m.content ?? [];
    const text = content
      .filter((c: any) => c?.type === "text" && typeof c.text === "string" && c.text.trim())
      .map((c: any) => c.text)
      .join("\n\n");
    if (text) return text;
  }
  return undefined;
}

export default function (pi: any) {
  const sid = process.env.TOKENVOICE_SESSION;
  if (!sid) return;
  let pending: string | undefined;

  pi.on("input", async (event: any) => {
    if (event?.source === "extension") return;
    pending = undefined;
    void post(`/session/${sid}/prompt`);
  });

  // agent_end can be followed by a retry or a queued follow-up; speak once Pi has settled.
  pi.on("agent_end", async (event: any) => {
    pending = lastAssistantText(event?.messages) ?? pending;
  });

  pi.on("agent_settled", async () => {
    const text = pending;
    pending = undefined;
    if (!text) return;
    // On a remote host the Mac can't see the project, so the reply says where it came from.
    const meta = process.env.TOKENVOICE_HOST ? { meta: { cwd: process.cwd(), harness: "pi" } } : {};
    void post(`/session/${sid}/reply`, { text, ...meta });
  });
}
