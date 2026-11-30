/**
 * Copy Reply Extension
 *
 * Copies the last assistant reply to the clipboard without an LLM turn.
 *
 * Command:
 * - `/cp [n]`  copies the last assistant reply (or the nth from the end)
 */

import { copyToClipboard, type ExtensionAPI } from "@earendil-works/pi-coding-agent";

interface TextBlock {
	type: string;
	text?: string;
}

interface AssistantMessage {
	role?: string;
	content?: string | TextBlock[];
}

function extractText(content: string | TextBlock[] | undefined): string {
	if (!content) return "";
	if (typeof content === "string") return content.trim();
	return content
		.filter((block): block is { type: "text"; text: string } => block.type === "text" && typeof block.text === "string")
		.map((block) => block.text)
		.join("\n")
		.trim();
}

export default function (pi: ExtensionAPI) {
	pi.registerCommand("cp", {
		description: "Copy the last assistant reply to the clipboard",
		handler: async (args, ctx) => {
			const trimmed = args.trim();
			let offset = 1;
			if (trimmed) {
				const parsed = Number.parseInt(trimmed, 10);
				if (!Number.isInteger(parsed) || parsed < 1 || String(parsed) !== trimmed) {
					ctx.ui.notify("Use /cp or /cp <number> (1 is the latest reply).", "warning");
					return;
				}
				offset = parsed;
			}

			const branch = ctx.sessionManager.getBranch();
			let seen = 0;
			let targetText = "";

			for (let i = branch.length - 1; i >= 0; i--) {
				const entry = branch[i];
				if (entry.type !== "message") continue;
				const message = entry.message as AssistantMessage | undefined;
				if (message?.role !== "assistant") continue;
				const text = extractText(message.content);
				if (!text) continue;
				seen += 1;
				if (seen === offset) {
					targetText = text;
					break;
				}
			}

			if (!targetText) {
				ctx.ui.notify("No assistant reply to copy.", "warning");
				return;
			}

			try {
				await copyToClipboard(targetText);
				ctx.ui.notify(`Copied reply (${targetText.length} chars).`, "info");
			} catch (err) {
				ctx.ui.notify(`Copy failed: ${(err as Error).message}`, "error");
			}
		},
	});
}
