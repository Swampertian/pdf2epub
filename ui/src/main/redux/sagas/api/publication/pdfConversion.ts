import * as path from "node:path";
import { randomUUID } from "node:crypto";
import { readdir, stat } from "node:fs/promises";
import { dialog, shell } from "electron";
import { call as callTyped, spawn as spawnTyped, SagaGenerator } from "typed-redux-saga/macro";
import { PdfConversionBatch, PdfConversionCapabilities, PdfConversionOptions } from "readium-desktop/common/api/interface/pdfConversion";
import { isAcceptedExtension } from "readium-desktop/common/extension";
import { getLibraryWindowFromDi } from "readium-desktop/main/di";
import { pdf2epubConvert, pdf2epubRoot, probePdfConversion, validatePdfOutputDirectory } from "readium-desktop/main/pdf2epub/converter";
import { importFromFs } from "./import";
import { PdfImportConversion } from "./import/importFromFs";

const batches = new Map<string, { state: PdfConversionBatch; abort: AbortController }>();
const BATCH_HISTORY_LIMIT = 32;

export function* pdfConversionCapabilities(): SagaGenerator<PdfConversionCapabilities | null> {
    return yield* callTyped(probePdfConversion);
}

export function* findPdfsInDirectories(paths: string[]): SagaGenerator<string[]> {
    const files = new Set<string>();
    for (const directory of paths) {
        if (typeof directory !== "string" || !directory) continue;
        const absolutePath = path.resolve(directory);
        const entries = yield* callTyped(() => readdir(absolutePath, { withFileTypes: true }).catch((): [] => []));
        for (const entry of entries) {
            if (entry.isFile() && isAcceptedExtension("pdf", path.extname(entry.name))) {
                files.add(path.join(absolutePath, entry.name));
            }
        }
    }
    return [...files].sort((a, b) =>
        path.basename(a).localeCompare(path.basename(b), undefined, { sensitivity: "base" }) || a.localeCompare(b));
}

export function* selectPdfOutputDirectory(): SagaGenerator<string | null> {
    const win = getLibraryWindowFromDi();
    if (!win || win.isDestroyed() || win.webContents.isDestroyed()) return null;
    const selection = yield* callTyped(() => dialog.showOpenDialog(win, {
        properties: ["openDirectory", "createDirectory"],
    }));
    return selection.canceled ? null : (selection.filePaths[0] ?? null);
}

export function* openPdfOutputDirectory(id: string, filePath: string): SagaGenerator<boolean> {
    const directory = batches.get(id)?.state.files.find((file) => file.path === filePath)?.outputDirectory;
    if (!directory) return false;
    const info = yield* callTyped(() => stat(directory).catch((): undefined => undefined));
    if (!info?.isDirectory()) return false;
    const error = yield* callTyped(() => shell.openPath(directory));
    return !error;
}

export function* startPdfConversion(paths: string[], options: PdfConversionOptions): SagaGenerator<string> {
    if (!pdf2epubRoot()) throw new Error("pdf2epub worker is not configured");
    if (!Array.isArray(paths) || !paths.length || paths.some((file) => typeof file !== "string" ||
        !path.isAbsolute(file) || !isAcceptedExtension("pdf", path.extname(file)))) {
        throw new Error("PDF conversion requires local PDF files");
    }
    if (options?.mode !== "text" && options?.mode !== "comic") {
        throw new Error("Invalid PDF conversion mode");
    }
    if (options.device !== undefined && !["cpu", "cuda", "mps"].includes(options.device)) {
        throw new Error("Invalid PDF conversion device");
    }
    if (options.logLevel !== undefined && !["debug", "info", "warning", "error"].includes(options.logLevel)) {
        throw new Error("Invalid PDF conversion log level");
    }
    if ((options.startPage !== undefined && (!Number.isSafeInteger(options.startPage) || options.startPage < 0)) ||
        (options.maxPages !== undefined && (!Number.isSafeInteger(options.maxPages) || options.maxPages < 1))) {
        throw new Error("Invalid PDF conversion page range");
    }
    const markdownOnly = options.mode === "text" && options.options?.skipEpub === true;
    const reuseMarkdown = options.mode === "text" && options.options?.skipMarkdown === true;
    if (reuseMarkdown && markdownOnly) {
        throw new Error("Reusing Markdown requires EPUB output");
    }
    if (options.outputDir !== undefined) {
        yield* callTyped(validatePdfOutputDirectory, options.outputDir);
    }
    if (Array.from(batches.values()).some(({ state }) => state.running)) {
        throw new Error("A PDF conversion is already running");
    }
    if (batches.size >= BATCH_HISTORY_LIMIT) {
        batches.delete(batches.keys().next().value);
    }

    const id = randomUUID();
    const abort = new AbortController();
    const state: PdfConversionBatch = {
        files: [...new Set(paths)].map((file) => ({ path: file, status: "queued" })),
        running: true,
        cancelling: false,
    };
    batches.set(id, { state, abort });

    yield* spawnTyped(function* () {
        try {
            for (const file of state.files) {
                if (abort.signal.aborted) {
                    file.status = "cancelled";
                    continue;
                }
                file.status = "converting";
                let importing = false;
                const conversion: PdfImportConversion = {
                    options,
                    signal: abort.signal,
                    onProgress: (progress) => { file.progress = progress; },
                    onImporting: () => {
                        importing = true;
                        file.status = "importing";
                        file.progress = undefined;
                    },
                    onError: (error) => { file.error = error instanceof Error ? error.message : String(error); },
                };
                try {
                    // Run disk-output jobs before library deduplication. A retry of a
                    // missing library copy can then use the same newly converted EPUB.
                    if (options.outputDir !== undefined || markdownOnly || reuseMarkdown) {
                        const result = yield* callTyped(pdf2epubConvert, file.path,
                            conversion.onProgress, abort.signal, options);
                        file.outputDirectory = result.outputDirectory;
                        if (markdownOnly) {
                            file.status = "saved";
                            continue;
                        }
                        conversion.convertedEpubPath = result.epubPath;
                        abort.signal.throwIfAborted();
                    }
                    const publications = yield* callTyped(importFromFs, file.path, false, 0, conversion);
                    file.status = publications?.length ? "imported" :
                        abort.signal.aborted && !importing ? "cancelled" : "failed";
                } catch (error) {
                    if (!abort.signal.aborted) conversion.onError(error);
                    file.status = abort.signal.aborted && !importing ? "cancelled" : "failed";
                } finally {
                    file.progress = undefined;
                }
            }
        } finally {
            state.running = false;
        }
    });
    return id;
}

export function* pdfConversionStatus(id: string): SagaGenerator<PdfConversionBatch | null> {
    const state = batches.get(id)?.state;
    return state ? { ...state, files: state.files.map((file) => ({ ...file })) } : null;
}

export function* cancelPdfConversion(id: string): SagaGenerator<boolean> {
    const batch = batches.get(id);
    if (!batch?.state.running) return false;
    batch.state.cancelling = true;
    batch.abort.abort();
    return true;
}
