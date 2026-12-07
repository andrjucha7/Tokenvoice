// Records what the Pi extension sends: bun record_pi.ts <extension abs path> <out.json>
// Used by tests/test_adapter_contract.py, and to record a fixture before a version bump.
import { mkdtempSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
const [ext, out] = process.argv.slice(2);
const seen: any[] = [];
const server = Bun.serve({ port: 0, async fetch(req) {
  const path = new URL(req.url).pathname;
  // Other local processes sometimes probe a new port (a HEAD /); record only the extension.
  if (req.method !== "POST" || !path.startsWith("/session/")) return new Response(null, { status: 404 });
  seen.push({ method: req.method, path, adapter: req.headers.get("x-tokenvoice-adapter"), body: await req.json() });
  return Response.json({ ok: true }); } });
const home = mkdtempSync(join(tmpdir(), "rec-")); writeFileSync(join(home, "token"), "tok");
process.env.TOKENVOICE_HOME = home; process.env.TOKENVOICE_PORT = String(server.port); process.env.TOKENVOICE_SESSION = "s1";
const { default: register } = await import(ext);
const run = async (host?: string) => {
  if (host) process.env.TOKENVOICE_HOST = host; else delete process.env.TOKENVOICE_HOST;
  const h: Record<string, any> = {}; register({ on: (n: string, f: any) => (h[n] = f) });
  await h.input({ source: "interactive" });
  await h.agent_end({ messages: [{ role: "assistant", content: [{ type: "text", text: "Done. Tests pass." }] }] });
  await h.agent_settled();
  await new Promise((r) => setTimeout(r, 150));
};
await run(); await run("vps");
for (const s of seen) if (s.body?.meta?.cwd) s.body.meta.cwd = "/srv/app";
server.stop(true);
const version = seen[0]?.adapter ?? "pi/1";
writeFileSync(out, JSON.stringify({ adapter: version, recorded_from: "integrations/pi/tokenvoice.ts", requests: seen }, null, 2) + "\n");
console.log(JSON.stringify(seen));
