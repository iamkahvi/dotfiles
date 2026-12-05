// Gemini's OpenAI endpoint returns thought summaries as marked content, not reasoning_content.
// It also requires the original tool-call signatures on replay. Pi does not handle these fields.
// Adapt both formats here and save tool-call signatures for use after a restart.

import { mkdirSync, readFileSync, renameSync, writeFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { homedir } from "node:os";
import type { ExtensionAPI } from "@earendil-works/pi-coding-agent";

const AGENT_DIR = process.env.PI_CODING_AGENT_DIR || join(homedir(), ".pi", "agent");
const STORE_PATH = join(AGENT_DIR, "cache", "gemini-thought-signatures.json");
const PROXY_HOST = "ai.tail37572.ts.net";
const CHAT_PATH = "/v1/chat/completions";
const MODEL_RE = /^gemini-(?:2\.5-flash(?:-lite)?$|[34](?:[.-]|$))/;
const MAX_ENTRIES = 1000;
const FLASH_BUDGETS = { minimal: 128, low: 2048, medium: 8192, high: 24576 } as const;

interface ToolCallLike {
	id?: string;
	index?: number;
	extra_content?: { google?: { thought_signature?: string } };
}

// tool call id -> thought signature
const store = loadStore();

function loadStore(): Map<string, string> {
	try {
		const raw = JSON.parse(readFileSync(STORE_PATH, "utf8"));
		return new Map(Object.entries(raw).filter(([, v]) => typeof v === "string") as [string, string][]);
	} catch {
		return new Map();
	}
}

function persist(signatures: Map<string, string>): void {
	if (signatures.size === 0) return;
	try {
		const entries = [...new Map([...loadStore(), ...signatures])].slice(-MAX_ENTRIES);
		mkdirSync(dirname(STORE_PATH), { recursive: true });
		const tmp = `${STORE_PATH}.${process.pid}.tmp`;
		writeFileSync(tmp, JSON.stringify(Object.fromEntries(entries)), { mode: 0o600 });
		renameSync(tmp, STORE_PATH);
	} catch {
		// The current process can still use the signatures from memory.
	}
}

function requestThoughtSummaries(body: any): boolean {
	const effort = body.reasoning_effort;
	if (typeof effort !== "string" || !Object.hasOwn(FLASH_BUDGETS, effort)) return false;
	const config = body.model.startsWith("gemini-2.5-")
		? { thinking_budget: effort === "minimal" && body.model.endsWith("-lite")
			? 512
			: FLASH_BUDGETS[effort as keyof typeof FLASH_BUDGETS] }
		: { thinking_level: effort };
	const extra = (body.extra_body ??= {});
	const google = (extra.google ??= {});
	// Gemini rejects requests that send both reasoning_effort and thinking_config.
	google.thinking_config ??= { ...config, include_thoughts: true };
	delete body.reasoning_effort;
	return true;
}

function injectSignatures(body: any): number {
	let injected = 0;
	const messages = body?.messages;
	if (!Array.isArray(messages)) return 0;
	for (const message of messages) {
		if (message?.role !== "assistant" || !Array.isArray(message.tool_calls)) continue;
		for (const tc of message.tool_calls as ToolCallLike[]) {
			if (!tc?.id || typeof tc.id !== "string") continue;
			if (tc.extra_content?.google?.thought_signature) continue; // never clobber
			const sig = store.get(tc.id);
			if (sig) {
				tc.extra_content = { google: { thought_signature: sig } };
				injected++;
			}
		}
	}
	return injected;
}

function createSseProcessor() {
	const captured = new Map<string, string>();
	const capture = (id: string, signature: string) => {
		if (store.has(id)) return;
		if (store.size >= MAX_ENTRIES) {
			const oldest = store.keys().next().value;
			if (oldest !== undefined) store.delete(oldest);
		}
		store.set(id, signature);
		captured.set(id, signature);
	};
	const flush = () => {
		persist(captured);
		captured.clear();
	};
	const pendingBySlot = new Map<string, string>(); // slot -> sig without a tool call ID
	const idBySlot = new Map<string, string>();
	const openThoughts = new Set<number>();

	const transform = (data: string): string | undefined => {
		// OpenAI's client can cancel the stream as soon as it sees [DONE].
		if (data === "[DONE]") {
			flush();
			return;
		}
		let chunk: any;
		try {
			chunk = JSON.parse(data);
		} catch {
			return;
		}
		const choices = chunk?.choices;
		if (!Array.isArray(choices)) return;
		let changed = false;
		for (const [ci, choice] of choices.entries()) {
			const delta = choice?.delta;
			if (typeof delta?.content === "string" && delta.content.length > 0) {
				const choiceIndex = choice.index ?? ci;
				if (delta.extra_content?.google?.thought === true) {
					delta.reasoning_content = delta.content.replace(/^<thought>/, "");
					delete delta.content;
					openThoughts.add(choiceIndex);
					changed = true;
				} else if (openThoughts.delete(choiceIndex) && delta.content.startsWith("</thought>")) {
					// Google puts the end tag in the first unmarked chunk.
					delta.content = delta.content.slice("</thought>".length);
					changed = true;
				}
			}
			const toolCalls = delta?.tool_calls;
			if (!Array.isArray(toolCalls)) continue;
			for (let ti = 0; ti < toolCalls.length; ti++) {
				const tc: ToolCallLike = toolCalls[ti];
				if (!tc || typeof tc !== "object") continue;
				const slot = `${ci}:${tc.index ?? ti}`;
				const sig = tc.extra_content?.google?.thought_signature;
				if (typeof tc.id === "string" && tc.id) {
					idBySlot.set(slot, tc.id);
					const signature = sig ?? pendingBySlot.get(slot);
					if (typeof signature === "string") capture(tc.id, signature);
					pendingBySlot.delete(slot);
				} else if (typeof sig === "string") {
					const id = idBySlot.get(slot);
					if (id) capture(id, sig);
					else pendingBySlot.set(slot, sig);
				}
			}
		}
		return changed ? JSON.stringify(chunk) : undefined;
	};

	return { transform, flush };
}

function wrapResponse(res: Response): Response {
	const decoder = new TextDecoder();
	const encoder = new TextEncoder();
	const { transform, flush } = createSseProcessor();
	let buffer = "";
	const transformLine = (line: string) => {
		if (!line.startsWith("data:")) return line;
		const data = transform(line.slice(5).trim());
		return data === undefined ? line : `data: ${data}`;
	};

	const tapped = res.body!.pipeThrough(
		new TransformStream<Uint8Array, Uint8Array>({
			transform(chunk, controller) {
				buffer += decoder.decode(chunk, { stream: true });
				const lines = buffer.split("\n");
				buffer = lines.pop()!;
				if (lines.length) controller.enqueue(encoder.encode(lines.map(transformLine).join("\n") + "\n"));
			},
			flush(controller) {
				const rest = buffer + decoder.decode();
				if (rest) controller.enqueue(encoder.encode(transformLine(rest)));
				flush();
			},
		}),
	);

	const headers = new Headers(res.headers);
	headers.delete("content-length");
	return new Response(tapped, { status: res.status, statusText: res.statusText, headers });
}

const originalFetch = globalThis.fetch;

async function patchedFetch(input: RequestInfo | URL, init?: RequestInit): Promise<Response> {
	let outInit = init;
	let tap = false;
	try {
		const url: string =
			typeof input === "string"
				? input
				: input instanceof URL
					? input.href
					: (input as Request)?.url ?? "";
		const method = String(init?.method ?? (input as Request)?.method ?? "GET").toUpperCase();
		const target = new URL(url);
		if (method === "POST" && target.hostname === PROXY_HOST && target.pathname === CHAT_PATH) {
			let bodyText: string | undefined;
			if (typeof init?.body === "string") {
				bodyText = init.body;
			} else if (init?.body == null && typeof Request !== "undefined" && input instanceof Request) {
				bodyText = await input.clone().text();
			}
			if (bodyText) {
				let body: any = null;
				try {
					body = JSON.parse(bodyText);
				} catch {
					// not JSON; pass through
				}
				if (body && typeof body.model === "string" && MODEL_RE.test(body.model)) {
					const requestedThoughts = requestThoughtSummaries(body);
					const injected = injectSignatures(body);
					if (requestedThoughts || injected > 0) {
						const headers = new Headers(
							init?.headers ?? (typeof Request !== "undefined" && input instanceof Request ? input.headers : undefined),
						);
						headers.delete("content-length");
						outInit = { ...init, headers, body: JSON.stringify(body) };
					}
					tap = body.stream === true;
				}
			}
		}
	} catch {
		// any mistake here must not break the request; fall through with original args
	}

	const res = await originalFetch.call(globalThis, input, outInit);
	if (tap && res.ok && res.body) {
		try {
			return wrapResponse(res);
		} catch {
			return res;
		}
	}
	return res;
}

export default function (_pi: ExtensionAPI): void {
	// Patch once per process. Each /reload calls this factory again.
	const g = globalThis as any;
	const GUARD = Symbol.for("pi.geminiThoughtSignatures.patched");
	if (g[GUARD]) return;
	g[GUARD] = true;
	g.fetch = patchedFetch;
}
