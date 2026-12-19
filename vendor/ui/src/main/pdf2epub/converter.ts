// SPIKE: convert a PDF to EPUB through the pdf2epub JSON-RPC stdio worker.
// Enabled only when PDF2EPUB_ROOT points at a pdf2epub checkout with a synced venv.

import debug_ from "debug";
import { ChildProcessWithoutNullStreams, spawn } from "node:child_process";
import * as crypto from "node:crypto";
import * as fs from "node:fs";
import * as readline from "node:readline";
import { createTempDir } from "readium-desktop/main/fs/path";

const debug = debug_("readium-desktop:main#pdf2epub/converter");

// Model downloads on a first run can stay silent for minutes; a real hang stays silent forever.
const DEFAULT_IDLE_TIMEOUT_MS = 15 * 60 * 1000;
const EXIT_GRACE_MS = 5000;

export const pdf2epubRoot = (): string | undefined => process.env.PDF2EPUB_ROOT || undefined;

export interface Pdf2EpubProgress {
    stage: string;
    current: number;
    total: number | null;
}

export type TPdf2EpubResult = [epubPath: string, clean: () => void];

type RpcMessage = {
    id?: number;
    method?: string;
    params?: Record<string, unknown>;
    result?: Record<string, unknown>;
    error?: { code: number; message: string };
};

const rpcLine = (id: number, method: string, params: Record<string, unknown> = {}) =>
    JSON.stringify({ jsonrpc: "2.0", id, method, params }) + "\n";

const idleTimeoutMs = () => Number(process.env.PDF2EPUB_IDLE_TIMEOUT_MS) || DEFAULT_IDLE_TIMEOUT_MS;

// PDF2EPUB_WORKER_COMMAND (a JSON array) replaces `uv run pdf2epub-worker`, e.g. for a test double.
function workerCommand(): [command: string, args: string[]] {
    const override = process.env.PDF2EPUB_WORKER_COMMAND;
    if (override) {
        const [command, ...args] = JSON.parse(override) as string[];
        return [command, args];
    }
    return ["uv", ["run", "--no-sync", "pdf2epub-worker"]];
}

function spawnWorker(): ChildProcessWithoutNullStreams {
    const [command, args] = workerCommand();
    const worker = spawn(command, args, {
        cwd: pdf2epubRoot(),
        env: process.env,
        stdio: ["pipe", "pipe", "inherit"],
        // Own process group on POSIX, so killing it also reaches the Python child of `uv run`.
        detached: process.platform !== "win32",
    });
    // Writing to a worker that already exited raises EPIPE here, not as an exception.
    worker.stdin.on("error", (error) => debug("worker stdin", error));
    return worker;
}

function killWorkerTree(worker: ChildProcessWithoutNullStreams): void {
    if (worker.exitCode !== null || worker.signalCode !== null || worker.pid === undefined) return;
    try {
        if (process.platform === "win32") {
            spawn("taskkill", ["/pid", String(worker.pid), "/T", "/F"], { stdio: "ignore" });
        } else {
            process.kill(-worker.pid, "SIGKILL");
        }
    } catch (error) {
        debug("kill worker", error);
    }
}

function waitForClose(worker: ChildProcessWithoutNullStreams, timeoutMs: number): Promise<void> {
    if (worker.exitCode !== null || worker.signalCode !== null) return Promise.resolve();
    return new Promise((resolve) => {
        const timer = setTimeout(resolve, timeoutMs);
        worker.once("close", () => {
            clearTimeout(timer);
            resolve();
        });
    });
}

// Thorium imports a multi-file selection in parallel; each worker loads its own models,
// so conversions run one at a time to keep RAM and VRAM bounded.
let conversionQueue: Promise<unknown> = Promise.resolve();

export function pdf2epubConvert(
    pdfPath: string,
    onProgress?: (progress: Pdf2EpubProgress) => void,
    signal?: AbortSignal,
): Promise<TPdf2EpubResult> {
    const conversion = conversionQueue.then(() => convertWithWorker(pdfPath, onProgress, signal));
    conversionQueue = conversion.catch((): void => undefined);
    return conversion;
}

async function convertWithWorker(
    pdfPath: string,
    onProgress: ((progress: Pdf2EpubProgress) => void) | undefined,
    signal: AbortSignal | undefined,
): Promise<TPdf2EpubResult> {
    // A conversion cancelled while waiting in the queue must not start a worker.
    if (signal?.aborted) throw new Error("pdf2epub cancelled");

    const outputDir = await createTempDir(crypto.randomUUID(), "pdf2epub");
    const clean = () => fs.rmSync(outputDir, { force: true, recursive: true });
    const worker = spawnWorker();

    let nextId = 1;
    const send = (method: string, params?: Record<string, unknown>) => {
        const id = nextId++;
        worker.stdin.write(rpcLine(id, method, params));
        return id;
    };

    let succeeded = false;
    let idleTimer: NodeJS.Timeout | undefined;
    let onAbort: (() => void) | undefined;

    try {
        const epubPath = await new Promise<string>((resolve, reject) => {
            const initializeId = send("initialize");
            let convertId: number | undefined;
            let jobId: string | undefined;

            const restartIdleTimer = () => {
                clearTimeout(idleTimer);
                idleTimer = setTimeout(
                    () => reject(new Error(`pdf2epub worker inactive for ${idleTimeoutMs()} ms`)),
                    idleTimeoutMs());
            };
            restartIdleTimer();

            onAbort = () => reject(new Error("pdf2epub cancelled"));
            signal?.addEventListener("abort", onAbort, { once: true });

            worker.on("error", reject);
            // "close" fires after stdout is drained, so a job/failed sent just before a crash is not lost.
            worker.on("close", (code, killSignal) =>
                reject(new Error(`pdf2epub worker exited (${code ?? killSignal})`)));

            // The readline handler runs synchronously for every line of a chunk, so the job id
            // must be set here: the convert reply and the first job notifications can arrive together.
            readline.createInterface({ input: worker.stdout }).on("line", (line) => {
                restartIdleTimer();
                let message: RpcMessage;
                try {
                    message = JSON.parse(line);
                } catch {
                    debug("worker stdout (not JSON)", line);
                    return;
                }

                if (message.id === initializeId) {
                    if (message.error) return reject(new Error(`pdf2epub initialize: ${message.error.message}`));
                    debug("worker initialized", message.result);
                    const maxPages = Number(process.env.PDF2EPUB_MAX_PAGES) || undefined; // SPIKE
                    convertId = send("convert", { pdfPath, outputDir, maxPages });
                    return;
                }
                if (message.id === convertId) {
                    if (message.error) return reject(new Error(`pdf2epub convert: ${message.error.message}`));
                    jobId = message.result.jobId as string;
                    debug("job", jobId, pdfPath);
                    return;
                }

                const params = message.params ?? {};
                if (message.method === "log") {
                    debug("worker", params.level, params.message);
                    return;
                }
                if (jobId === undefined || params.jobId !== jobId) return;

                switch (message.method) {
                    case "job/progress":
                        onProgress?.(params as unknown as Pdf2EpubProgress);
                        break;
                    case "job/finished":
                        if (params.epubPath) resolve(params.epubPath as string);
                        else reject(new Error("pdf2epub produced no EPUB"));
                        break;
                    case "job/failed":
                        reject(new Error(`pdf2epub failed: ${JSON.stringify(params.error)}`));
                        break;
                    case "job/cancelled":
                        reject(new Error("pdf2epub cancelled"));
                        break;
                }
            });
        });
        succeeded = true;
        return [epubPath, clean];
    } catch (error) {
        clean();
        throw error;
    } finally {
        clearTimeout(idleTimer);
        if (onAbort) signal?.removeEventListener("abort", onAbort);
        worker.removeAllListeners("close");
        if (succeeded) {
            worker.stdin.end(rpcLine(nextId++, "shutdown"));
        } else {
            // Failed, cancelled or hung: a running job must not keep converting in the background.
            killWorkerTree(worker);
        }
        // The next queued conversion starts only once this worker has released its models.
        await waitForClose(worker, EXIT_GRACE_MS);
        // A worker still alive after the grace period (slow shutdown, ignored kill) is not left behind.
        killWorkerTree(worker);
    }
}
