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
    if (method === "initialize") {
        send({ method: "log", params: { level: "info", message: "starting worker" } });
        return send({ id, result: {} });
    }
    if (method === "shutdown") return process.exit(0);
    if (method !== "convert" || params.pdfPath.includes("hung")) return;
    if (params.pdfPath.includes("fail")) {
        send({ id, result: { jobId: "job-1" } });
        return send({ method: "job/failed", params: { jobId: "job-1", error: "fake failure" } });
    }
    try { fs.mkdirSync(lock); } catch { fs.appendFileSync(overlap, "x"); }
    send({ id, result: { jobId: "job-1" } });
    const progress = setInterval(() => send({ method: "job/progress", params: { jobId: "job-1", stage: "extracting", current: 0, total: null } }), 50);
    setTimeout(() => {
        clearInterval(progress);
        const workDir = path.join(params.outputDir, path.basename(params.pdfPath, ".pdf"));
        fs.mkdirSync(workDir);
        fs.writeFileSync(path.join(workDir, "request.json"), JSON.stringify({ params, args: process.argv.slice(2) }));
        const epubPath = params.options?.skipEpub ? null : path.join(workDir, "book.epub");
        if (epubPath) fs.writeFileSync(epubPath, "epub");
        fs.rmdirSync(lock);
        send({ method: "job/finished", params: { jobId: "job-1", epubPath, workDir } });
    }, 300);
});
`;

const fakeEnv = ["PDF2EPUB_WORKER_COMMAND", "PDF2EPUB_IDLE_TIMEOUT_MS", "PDF2EPUB_MAX_PAGES", "FAKE_LOCK", "FAKE_OVERLAP"];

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
        delete process.env.PDF2EPUB_MAX_PAGES;
    });

    afterAll(() => {
        for (const name of fakeEnv) delete process.env[name];
        fs.rmSync(sandbox, { force: true, recursive: true });
    });

    it("runs a parallel multi-file import one conversion at a time", async () => {
        const results = await Promise.all(["a.pdf", "b.pdf", "c.pdf"].map((name) => pdf2epubConvert(path.join(sandbox, name))));

        expect(fs.existsSync(process.env.FAKE_OVERLAP)).toBe(false);
        expect(new Set(results.map(({ epubPath }) => epubPath)).size).toBe(3);
        for (const { epubPath, clean } of results) {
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
        const { clean } = await first;
        clean();
    });

    it("gives up on a silent worker and frees the queue for the next import", async () => {
        // Longer than the fake's 50 ms progress interval, shorter than its 300 ms conversion.
        process.env.PDF2EPUB_IDLE_TIMEOUT_MS = "200";
        const hung = pdf2epubConvert(path.join(sandbox, "hung.pdf"));
        const next = pdf2epubConvert(path.join(sandbox, "next.pdf"));
        await expect(hung).rejects.toThrow("inactive");

        const { epubPath, clean } = await next;
        expect(fs.readFileSync(epubPath, "utf8")).toBe("epub");
        clean();
    });

    it("keeps Markdown-only output and sends device and log level as CLI arguments", async () => {
        const outputDir = fs.mkdtempSync(path.join(sandbox, "output-"));
        process.env.PDF2EPUB_MAX_PAGES = "9";
        const pdfPath = path.join(sandbox, "markdown.pdf");
        const options = { forceOcr: true, splitLevel: "2", extractImages: false, skipEpub: true };
        const { epubPath, outputDirectory, clean } = await pdf2epubConvert(pdfPath, undefined, undefined, {
            mode: "text", device: "cpu", logLevel: "debug", outputDir, startPage: 0, maxPages: 3, language: "en", options,
        });

        expect(epubPath).toBeUndefined();
        expect(outputDirectory).toBe(path.join(outputDir, "markdown"));
        clean();
        expect(JSON.parse(fs.readFileSync(path.join(outputDirectory, "request.json"), "utf8"))).toEqual({
            args: ["--device", "cpu", "--log-level", "debug"],
            params: { pdfPath, outputDir, mode: "text", startPage: 0, maxPages: 3, language: "en", options },
        });
    });

    it("uses the page-limit fallback when the request omits it", async () => {
        process.env.PDF2EPUB_MAX_PAGES = "3";
        const { epubPath, clean } = await pdf2epubConvert(path.join(sandbox, "fallback.pdf"));
        try {
            const request = JSON.parse(fs.readFileSync(path.join(path.dirname(epubPath), "request.json"), "utf8"));
            expect(request.params.maxPages).toBe(3);
        } finally {
            clean();
        }
    });

    it("leaves the selected folder intact when the worker fails", async () => {
        const outputDir = fs.mkdtempSync(path.join(sandbox, "output-"));
        const unrelated = path.join(outputDir, "notes.txt");
        fs.writeFileSync(unrelated, "keep");
        await expect(pdf2epubConvert(path.join(sandbox, "fail.pdf"), undefined, undefined, {
            mode: "comic", outputDir,
        })).rejects.toThrow("fake failure");
        expect(fs.readFileSync(unrelated, "utf8")).toBe("keep");
    });
});
