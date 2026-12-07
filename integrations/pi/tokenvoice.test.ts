import { afterAll, beforeEach, expect, test } from "bun:test";
import { mkdtempSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import register, { dataDir, lastAssistantText } from "./tokenvoice";

const seen: { path: string; auth: string | null; body: any }[] = [];
const adapters: (string | null)[] = [];
const server = Bun.serve({
  port: 0,
  async fetch(req) {
    const path = new URL(req.url).pathname;
    if (req.method !== "POST" || !path.startsWith("/session/")) return new Response(null, { status: 404 });
    adapters.push(req.headers.get("x-tokenvoice-adapter"));
    seen.push({ path, auth: req.headers.get("authorization"), body: await req.json() });
    return Response.json({ ok: true });
  },
});
afterAll(() => server.stop(true));

const home = mkdtempSync(join(tmpdir(), "av-"));
writeFileSync(join(home, "token"), "tok");

function fakePi() {
  const handlers: Record<string, (e?: any) => Promise<void>> = {};
  return { on: (name: string, fn: any) => (handlers[name] = fn), handlers };
}

const settle = () => new Promise((r) => setTimeout(r, 100));

beforeEach(() => {
  seen.length = 0;
  adapters.length = 0;
  process.env.TOKENVOICE_HOME = home;
  process.env.TOKENVOICE_PORT = String(server.port);
  process.env.TOKENVOICE_SESSION = "s1";
  delete process.env.TOKENVOICE_HOST;
});

test("last assistant text skips tool-only messages", () => {
  const msgs = [
    { role: "user", content: "hi" },
    { role: "assistant", content: [{ type: "text", text: "Answer." }, { type: "thinking", thinking: "x" }] },
    { role: "assistant", content: [{ type: "toolCall", id: "1" }] },
  ];
  expect(lastAssistantText(msgs)).toBe("Answer.");
  expect(lastAssistantText([])).toBeUndefined();
});

test("speaks once settled, not on agent_end", async () => {
  const pi = fakePi();
  register(pi);
  await pi.handlers.agent_end({ messages: [{ role: "assistant", content: [{ type: "text", text: "Done." }] }] });
  await settle();
  expect(seen).toEqual([]);
  await pi.handlers.agent_settled();
  await settle();
  expect(seen).toEqual([{ path: "/session/s1/reply", auth: "Bearer tok", body: { text: "Done." } }]);
});

test("typed input stops speech, extension input does not", async () => {
  const pi = fakePi();
  register(pi);
  await pi.handlers.input({ text: "x", source: "extension" });
  await pi.handlers.input({ text: "go", source: "interactive" });
  await settle();
  expect(seen.map((s) => s.path)).toEqual(["/session/s1/prompt"]);
});

test("every request says it comes from pi/2", async () => {
  const pi = fakePi();
  register(pi);
  await pi.handlers.input({ text: "go", source: "interactive" });
  await pi.handlers.agent_end({ messages: [{ role: "assistant", content: [{ type: "text", text: "Done." }] }] });
  await pi.handlers.agent_settled();
  await settle();
  expect(seen.map((s) => s.path)).toEqual(["/session/s1/prompt", "/session/s1/reply"]);
  expect(adapters).toEqual(["pi/2", "pi/2"]);
});

test("does nothing outside tokenvoice run", () => {
  delete process.env.TOKENVOICE_SESSION;
  const pi = fakePi();
  register(pi);
  expect(Object.keys(pi.handlers)).toEqual([]);
});

test("tokenvoiced down never throws", async () => {
  process.env.TOKENVOICE_PORT = "1";
  const pi = fakePi();
  register(pi);
  await pi.handlers.agent_end({ messages: [{ role: "assistant", content: "x" }] });
  await pi.handlers.agent_settled();
  await settle();
});

test("on a remote host the reply carries cwd and harness", async () => {
  process.env.TOKENVOICE_HOST = "switela";
  const pi = fakePi();
  register(pi);
  await pi.handlers.agent_end({ messages: [{ role: "assistant", content: "Done." }] });
  await pi.handlers.agent_settled();
  await settle();
  expect(seen).toEqual([
    { path: "/session/s1/reply", auth: "Bearer tok", body: { text: "Done.", meta: { cwd: process.cwd(), harness: "pi" } } },
  ]);
});

test("data dir follows the platform", () => {
  delete process.env.TOKENVOICE_HOME;
  expect(dataDir("linux", "/home/u")).toBe("/home/u/.local/share/tokenvoice");
  expect(dataDir("darwin", "/Users/u")).toBe("/Users/u/Library/Application Support/TokenVoice");
});

test("a stray request to the fake server is ignored, not an error", async () => {
  // Something on the machine probes local ports with HEAD /; it must not fail whichever test runs.
  await fetch(server.url, { method: "HEAD" });
  await settle();
  expect(seen).toEqual([]);
});
