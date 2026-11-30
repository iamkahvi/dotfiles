/**
 * Rex Fork Extension
 *
 * Forks the current Pi session into a new Rex split, tab (window), or floating
 * pane while keeping the parent session open and untouched.
 *
 * Hooks:
 * - `session_before_fork`: prompts where to open `/fork` and `/clone` when
 *   running inside Rex (Split, Tab, Floating, or Current pane).
 *
 * Commands:
 * - `/rex-fork [--split|--tab|--float] [prompt]`: forks at the current leaf
 *   and asks whether to open the fork in a Split, Tab, or Floating pane.
 */

import { SessionManager, type ExtensionAPI, type ExtensionContext } from "@earendil-works/pi-coding-agent";
import { execFile, spawn } from "node:child_process";
import { accessSync, constants, existsSync, unlinkSync } from "node:fs";
import { join } from "node:path";

type RexPlacement = "split" | "tab" | "floating";

interface RexBlockInspectResult {
	session_id?: string;
	block?: {
		block_id?: string;
		window_id?: string;
	};
}

const DEFAULT_FLOAT_BOUNDS: [number, number, number, number] = [0.1, 0.08, 0.8, 0.84];
const REX_TIMEOUT_MS = 10_000;
const MACOS_REX_FALLBACK = "/Applications/Rex.app/Contents/Helpers/Rex Server.rex/Contents/MacOS/rex";

function isExecutable(filePath: string): boolean {
	try {
		accessSync(filePath, constants.X_OK);
		return true;
	} catch {
		return false;
	}
}

function resolveRexBinary(): string {
	const binDir = process.env.REX_BIN_DIR;
	if (binDir) {
		const candidate = join(binDir, "rex");
		if (isExecutable(candidate)) return candidate;
	}

	const pathEnv = process.env.PATH ?? "";
	for (const dir of pathEnv.split(":")) {
		if (!dir) continue;
		const candidate = join(dir, "rex");
		if (isExecutable(candidate)) return candidate;
	}

	if (isExecutable(MACOS_REX_FALLBACK)) {
		return MACOS_REX_FALLBACK;
	}

	return "rex";
}

function runCommand(file: string, args: string[], stdinText?: string): Promise<string> {
	if (stdinText === undefined) {
		return new Promise((resolve, reject) => {
			execFile(file, args, { timeout: REX_TIMEOUT_MS, maxBuffer: 2 * 1024 * 1024 }, (err, stdout, stderr) => {
				if (err) {
					const detail = stderr.trim() || stdout.trim() || err.message;
					reject(new Error(detail));
					return;
				}
				resolve(stdout);
			});
		});
	}

	return new Promise((resolve, reject) => {
		const child = spawn(file, args, { stdio: ["pipe", "pipe", "pipe"] });
		let stdout = "";
		let stderr = "";
		let settled = false;

		const timer = setTimeout(() => {
			if (settled) return;
			settled = true;
			child.kill("SIGTERM");
			reject(new Error(`rex command timed out after ${REX_TIMEOUT_MS}ms`));
		}, REX_TIMEOUT_MS);

		child.stdout.setEncoding("utf8");
		child.stderr.setEncoding("utf8");
		child.stdout.on("data", (chunk: string) => {
			stdout += chunk;
		});
		child.stderr.on("data", (chunk: string) => {
			stderr += chunk;
		});
		child.on("error", (err) => {
			if (settled) return;
			settled = true;
			clearTimeout(timer);
			reject(err);
		});
		child.on("close", (code) => {
			if (settled) return;
			settled = true;
			clearTimeout(timer);
			if (code !== 0) {
				const detail = stderr.trim() || stdout.trim() || `rex exited with status ${code}`;
				reject(new Error(detail));
				return;
			}
			resolve(stdout);
		});

		child.stdin.end(stdinText, "utf8");
	});
}

async function inspectCurrentBlock(rexBin: string, blockId: string): Promise<{ sessionId: string; windowId?: string }> {
	const raw = await runCommand(rexBin, ["block", "inspect", blockId, "--json"]);
	const parsed = JSON.parse(raw) as RexBlockInspectResult;
	if (!parsed.session_id) {
		throw new Error("Rex did not return the current session ID.");
	}
	return {
		sessionId: parsed.session_id,
		windowId: parsed.block?.window_id,
	};
}

function buildLabel(sessionName: string | undefined): string {
	const trimmed = sessionName?.trim();
	if (!trimmed) return "pi fork";
	const compact = trimmed.replace(/\s+/g, " ");
	return compact.length > 34 ? `fork: ${compact.slice(0, 31)}...` : `fork: ${compact}`;
}

function createForkedSessionFile(ctx: ExtensionContext, targetLeafId: string | null): string | undefined {
	const sessionFile = ctx.sessionManager.getSessionFile();
	if (!sessionFile) {
		throw new Error("Cannot fork an ephemeral (--no-session) session into Rex.");
	}
	if (!existsSync(sessionFile)) {
		throw new Error("Send a message before you fork this session.");
	}
	if (!targetLeafId) {
		return undefined;
	}

	const sessionDir = ctx.sessionManager.getSessionDir();
	const manager = SessionManager.open(sessionFile, sessionDir);
	const forkedPath = manager.createBranchedSession(targetLeafId);
	if (!forkedPath || !existsSync(forkedPath)) {
		return undefined;
	}
	return forkedPath;
}

async function openInRex(options: {
	placement: RexPlacement;
	blockId: string;
	cwd: string;
	label: string;
	forkedSessionPath?: string;
	initialPrompt?: string;
}): Promise<void> {
	const rexBin = resolveRexBinary();
	const { sessionId, windowId } = await inspectCurrentBlock(rexBin, options.blockId);

	const command = ["pi"];
	if (options.forkedSessionPath) {
		command.push("--session", options.forkedSessionPath);
	}
	if (options.initialPrompt) {
		command.push("--", options.initialPrompt);
	}

	const layout = {
		block: {
			flavor: "com.superlogical.terminal.shell",
			label: options.label,
			options: {
				command,
				cwd: options.cwd,
				interactive: true,
			},
		},
	};

	let method: string;
	let payload: Record<string, unknown>;

	if (options.placement === "split") {
		method = "session.new_split";
		payload = {
			session_id: sessionId,
			anchor_id: options.blockId,
			direction: "horizontal",
			side: "after",
			ratio: 0.5,
			focus: true,
			layout,
		};
	} else if (options.placement === "tab") {
		method = "session.new_window";
		payload = {
			session_id: sessionId,
			window_label: options.label,
			focus: true,
			layout,
		};
	} else {
		method = "session.new_layer";
		payload = {
			session_id: sessionId,
			...(windowId ? { window_id: windowId } : {}),
			bounds: DEFAULT_FLOAT_BOUNDS,
			focus: true,
			layout,
		};
	}

	await runCommand(rexBin, ["api", "call", "-s", sessionId, method, "-"], JSON.stringify(payload));
}

function parseCommandArgs(rawArgs: string): { placement?: RexPlacement; prompt?: string } {
	const trimmed = rawArgs.trim();
	if (!trimmed) return {};

	const match = /^--(split|tab|float|floating)(?:\s+([\s\S]*))?$/.exec(trimmed);
	if (!match) {
		return { prompt: trimmed };
	}

	const flag = match[1];
	const placement: RexPlacement = flag === "split" ? "split" : flag === "tab" ? "tab" : "floating";
	const prompt = match[2]?.trim() || undefined;
	return { placement, prompt };
}

function placementLabel(placement: RexPlacement): string {
	if (placement === "split") return "Rex split";
	if (placement === "tab") return "Rex tab";
	return "Rex floating pane";
}

function cleanupFile(filePath: string | undefined): void {
	if (!filePath) return;
	try {
		unlinkSync(filePath);
	} catch {
		// Ignore cleanup failures.
	}
}

async function forkIntoRex(
	pi: ExtensionAPI,
	ctx: ExtensionContext,
	options: {
		placement: RexPlacement;
		targetLeafId: string | null;
		initialPrompt?: string;
	},
): Promise<boolean> {
	const blockId = process.env.REX_BLOCK;
	if (!blockId) {
		ctx.ui.notify("Not inside a Rex terminal (REX_BLOCK is not set).", "warning");
		return false;
	}

	let forkedSessionPath: string | undefined;
	try {
		forkedSessionPath = createForkedSessionFile(ctx, options.targetLeafId);
		await openInRex({
			placement: options.placement,
			blockId,
			cwd: ctx.cwd,
			label: buildLabel(pi.getSessionName()),
			forkedSessionPath,
			initialPrompt: options.initialPrompt,
		});
		ctx.ui.notify(`Opened forked session in a ${placementLabel(options.placement)}.`, "info");
		return true;
	} catch (error) {
		cleanupFile(forkedSessionPath);
		const message = error instanceof Error ? error.message : String(error);
		ctx.ui.notify(`Rex fork failed: ${message}`, "error");
		return false;
	}
}

export default function (pi: ExtensionAPI) {
	pi.on("session_before_fork", async (event, ctx) => {
		if (!process.env.REX_BLOCK || !ctx.hasUI) return;

		const choice = await ctx.ui.select("Open forked session in:", [
			"Split",
			"Tab",
			"Floating",
			"Current pane",
		]);

		if (!choice) {
			return { cancel: true };
		}
		if (choice === "Current pane") {
			return;
		}

		const placement: RexPlacement =
			choice === "Split" ? "split" : choice === "Tab" ? "tab" : "floating";

		const selectedEntry = ctx.sessionManager.getEntry(event.entryId);
		if (!selectedEntry) {
			ctx.ui.notify("Invalid entry ID for fork.", "error");
			return { cancel: true };
		}

		const targetLeafId = event.position === "at" ? selectedEntry.id : selectedEntry.parentId;
		await forkIntoRex(pi, ctx, { placement, targetLeafId });
		return { cancel: true };
	});

	pi.registerCommand("rex-fork", {
		description: "Fork the current session into a Rex split, tab, or floating pane",
		handler: async (args, ctx) => {
			if (!process.env.REX_BLOCK) {
				ctx.ui.notify("Not inside a Rex terminal (REX_BLOCK is not set).", "warning");
				return;
			}

			const leafId = ctx.sessionManager.getLeafId();
			if (!leafId) {
				ctx.ui.notify("Send a message before you fork this session.", "warning");
				return;
			}

			const parsed = parseCommandArgs(args);
			let placement = parsed.placement;
			if (!placement) {
				if (!ctx.hasUI) {
					ctx.ui.notify("Pass --split, --tab, or --float without a UI.", "warning");
					return;
				}
				const choice = await ctx.ui.select("Fork session into Rex:", ["Split", "Tab", "Floating"]);
				if (!choice) return;
				placement = choice === "Split" ? "split" : choice === "Tab" ? "tab" : "floating";
			}

			await forkIntoRex(pi, ctx, {
				placement,
				targetLeafId: leafId,
				initialPrompt: parsed.prompt,
			});
		},
	});
}
