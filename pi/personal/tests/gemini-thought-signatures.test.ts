import { afterAll, beforeAll, expect, test } from "bun:test";
import { mkdtempSync, readFileSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";

const url = "https://ai.tail37572.ts.net/v1/chat/completions";
const home = mkdtempSync(join(tmpdir(), "pi-gemini-test-"));
const originalAgentDir = process.env.PI_CODING_AGENT_DIR;
const originalFetch = globalThis.fetch;
const guard = Symbol.for("pi.geminiThoughtSignatures.patched");
const globals = globalThis as typeof globalThis & Record<symbol, boolean>;
const encoder = new TextEncoder();
let chunks: string[] = [];
let sent: any;
let sentMethod: string;

beforeAll(async () => {
	process.env.PI_CODING_AGENT_DIR = home;
	globalThis.fetch = (async (input: RequestInfo | URL, init?: RequestInit) => {
		const request = new Request(input, init);
		sentMethod = request.method;
		sent = await request.json();
		return new Response(new ReadableStream({
			start(controller) {
				for (const chunk of chunks) controller.enqueue(encoder.encode(chunk));
			},
		}));
	}) as typeof fetch;
	const { default: setup } = await import("../extensions/gemini-thought-signatures");
	setup({} as Parameters<typeof setup>[0]);
});

afterAll(() => {
	delete globals[guard];
	globalThis.fetch = originalFetch;
	if (originalAgentDir === undefined) delete process.env.PI_CODING_AGENT_DIR;
	else process.env.PI_CODING_AGENT_DIR = originalAgentDir;
	rmSync(home, { recursive: true, force: true });
});

function request(body: object, endpoint = url) {
	return fetch(endpoint, { method: "POST", body: JSON.stringify(body) });
}

function event(delta: object) {
	return `data: ${JSON.stringify({ choices: [{ delta }] })}\n\n`;
}

test("separates thought summaries from the reply and saves signatures before cancellation", async () => {
	const thought = event({ content: "<thought>summary", extra_content: { google: { thought: true } } });
	chunks = [
		thought.slice(0, 30),
		thought.slice(30) + event({ content: "</thought>reply" }),
		event({ tool_calls: [{ id: "call_test", index: 0 }] }),
		event({ tool_calls: [{ index: 0, extra_content: { google: { thought_signature: "signature" } } }] }),
		"data: [DONE]\n\n",
	];
	const body = { model: "gemini-4-neon", stream: true, reasoning_effort: "high" };
	const response = await request(body);
	expect(sent).toEqual({ model: body.model, stream: true, extra_body: { google: { thinking_config: {
		thinking_level: "high", include_thoughts: true,
	} } } });
	const reader = response.body!.getReader();
	const decoder = new TextDecoder();
	let stream = "";
	while (!stream.includes("[DONE]")) {
		const { value, done } = await reader.read();
		if (done) throw new Error("The stream ended before [DONE].");
		stream += decoder.decode(value, { stream: true });
	}
	await reader.cancel();
	expect(stream).toContain('"reasoning_content":"summary"');
	expect(stream).toContain('"content":"reply"');
	expect(stream).not.toContain("<thought>");
	expect(stream).not.toContain("</thought>");
	const store = join(home, "cache", "gemini-thought-signatures.json");
	expect(JSON.parse(readFileSync(store, "utf8"))).toEqual({ call_test: "signature" });

	const replay = { model: body.model, stream: true, messages: [{ role: "assistant", tool_calls: [{ id: "call_test" }] }] };
	const next = await fetch(new Request(url, { method: "POST", body: JSON.stringify(replay) }));
	expect(sentMethod).toBe("POST");
	expect(sent.extra_body).toBeUndefined();
	expect(sent.messages[0].tool_calls[0].extra_content.google.thought_signature).toBe("signature");
	await next.body!.cancel();
});

test("leaves other endpoints and other model families alone", async () => {
	for (const [endpoint, model] of [[url, "gpt-6.2-sol"], ["https://example.com/v1/chat/completions", "gemini-4-neon"]]) {
		const body = { model, stream: true, reasoning_effort: "high" };
		const response = await request(body, endpoint);
		expect(sent).toEqual(body);
		await response.body!.cancel();
	}
});
