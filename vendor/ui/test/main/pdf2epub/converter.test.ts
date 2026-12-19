import * as fs from "node:fs";
import * as os from "node:os";
import * as path from "node:path";

import { afterAll, afterEach, beforeAll, describe, expect, it } from "@jest/globals";

import { pdf2epubConvert } from "readium-desktop/main/pdf2epub/converter";

// Stands in for `uv run pdf2epub-worker`: speaks the JSON-RPC protocol, records whether two
// conversions ever overlap in time, and never answers `convert` for a PDF named "hung".
const fakeWorker = `
const fs = require("node:fs");
const path = require("node:path");
const readline = require("node:readline");
const { FAKE_LOCK: lock, FAKE_OVERLAP: overlap } = process.env;
const send = (message) => process.stdout.write(JSON.stringify({ jsonrpc: "2.0", ...message }) + "\\n");
readline.createInterface({ input: process.stdin }).on("line", (line) => {
    const { id, method, params } = JSON.parse(line);
    if (method === "initialize") return send({ id, result: {} });
    if (method === "shutdown") return process.exit(0);
    if (method !== "convert" || params.pdfPath.includes("hung")) return;
    try { fs.mkdirSync(lock); } catch { fs.appendFileSync(overlap, "x"); }
    send({ id, result: { jobId: "job-1" } });
    const progress = setInterval(() => send({ method: "job/progress", params: { jobId: "job-1", stage: "extracting", current: 0, total: null } }), 50);
    setTimeout(() => {
        clearInterval(progress);
        const epubPath = path.join(params.outputDir, "book.epub");
        fs.writeFileSync(epubPath, "epub");
        fs.rmdirSync(lock);
        send({ method: "job/finished", params: { jobId: "job-1", epubPath } });
    }, 300);
});
`;

const fakeEnv = ["PDF2EPUB_WORKER_COMMAND", "PDF2EPUB_IDLE_TIMEOUT_MS", "FAKE_LOCK", "FAKE_OVERLAP"];

describe("pdf2epubConvert", () => {
    let sandbox: string;

    beforeAll(() => {
        sandbox = fs.mkdtempSync(path.join(os.tmpdir(), "pdf2epub-test-"));
        const script = path.join(sandbox, "fake-worker.js");
        fs.writeFileSync(script, fakeWorker);
        process.env.PDF2EPUB_WORKER_COMMAND = JSON.stringify([process.execPath, script]);
        process.env.FAKE_LOCK = path.join(sandbox, "converting");
        process.env.FAKE_OVERLAP = path.join(sandbox, "overlap");
    });

    afterEach(() => {
        delete process.env.PDF2EPUB_IDLE_TIMEOUT_MS;
    });

    afterAll(() => {
        for (const name of fakeEnv) delete process.env[name];
        fs.rmSync(sandbox, { force: true, recursive: true });
    });

    it("runs a parallel multi-file import one conversion at a time", async () => {
        const results = await Promise.all(["a.pdf", "b.pdf", "c.pdf"].map((name) => pdf2epubConvert(path.join(sandbox, name))));

        expect(fs.existsSync(process.env.FAKE_OVERLAP)).toBe(false);
        expect(new Set(results.map(([epubPath]) => epubPath)).size).toBe(3);
        for (const [epubPath, clean] of results) {
            expect(fs.readFileSync(epubPath, "utf8")).toBe("epub");
            clean();
            expect(fs.existsSync(epubPath)).toBe(false);
        }
    });

    it("skips a conversion cancelled while it waits in the queue", async () => {
        const abort = new AbortController();
        const first = pdf2epubConvert(path.join(sandbox, "first.pdf"));
        const queued = pdf2epubConvert(path.join(sandbox, "queued.pdf"), undefined, abort.signal);
        abort.abort();

        await expect(queued).rejects.toThrow("pdf2epub cancelled");
        const [, clean] = await first;
        clean();
    });

    it("gives up on a silent worker and frees the queue for the next import", async () => {
        // Longer than the fake's 50 ms progress interval, shorter than its 300 ms conversion.
        process.env.PDF2EPUB_IDLE_TIMEOUT_MS = "200";
        const hung = pdf2epubConvert(path.join(sandbox, "hung.pdf"));
        const next = pdf2epubConvert(path.join(sandbox, "next.pdf"));
        await expect(hung).rejects.toThrow("inactive");

        const [epubPath, clean] = await next;
        expect(fs.readFileSync(epubPath, "utf8")).toBe("epub");
        clean();
    });
});
