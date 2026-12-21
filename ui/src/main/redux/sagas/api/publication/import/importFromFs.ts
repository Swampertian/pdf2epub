// ==LICENSE-BEGIN==
// Copyright 2017 European Digital Reading Lab. All rights reserved.
// Licensed to the Readium Foundation under one or more contributor license agreements.
// Use of this source code is governed by a BSD-style license
// that can be found in the LICENSE file exposed on Github (readium) in the project repository.
// ==LICENSE-END==

import debug_ from "debug";
import { ImportFailure } from "./importFailure";
import * as path from "node:path";
import { acceptedExtensionObject, isAcceptedExtension } from "readium-desktop/common/extension";
import { computeFileHash, extractCrc32OnZip } from "readium-desktop/main/tools/crc";
import { PublicationDocument } from "readium-desktop/main/db/document/publication";
import { diMainGet } from "readium-desktop/main/di";
import type { IPdfMetadataFallback } from "readium-desktop/main/pdf/manifest";
import { pdfPackager } from "readium-desktop/main/pdf/packager";
import { cbzPackager } from "readium-desktop/main/cbz/packager";
import { pdf2epubConvert, pdf2epubRoot } from "readium-desktop/main/pdf2epub/converter";
import { PdfConversionOptions, PdfConversionProgress } from "readium-desktop/common/api/interface/pdfConversion";
import { lpfToAudiobookConverter } from "readium-desktop/main/w3c/lpf/toAudiobook";
// eslint-disable-next-line local-rules/typed-redux-saga-use-typed-effects
import { call } from "redux-saga/effects";
import { SagaGenerator } from "typed-redux-saga";
import { call as callTyped, cancelled as cancelledTyped } from "typed-redux-saga/macro";

import { importLcplFromFS } from "./importLcplFromFs";
import { importPublicationFromFS } from "./importPublicationFromFs";

import { acceptedExtensionArray } from "readium-desktop/common/extension";
import { getTranslator } from "readium-desktop/common/services/translator";

// Logger
const debug = debug_("readium-desktop:main#saga/api/publication/importFromFSService");

export interface PdfImportConversion {
    options: PdfConversionOptions;
    convertedEpubPath?: string;
    signal?: AbortSignal;
    onProgress?: (progress: PdfConversionProgress) => void;
    onImporting?: () => void;
    onError?: (error: unknown) => void;
}

export function* importFromFsService(
    filePath: string,
    willBeImmediatelyFollowedByOpen: boolean,
    lcpHashedPassphrase?: string,
    preservedIdentifier?: string,
    pdfMetadataFallback?: IPdfMetadataFallback,
    conversion?: PdfImportConversion,
): SagaGenerator<[publicationDoc: PublicationDocument, alreadyImported: boolean]> {

    debug("importFromFsService", filePath);

    const ext = path.extname(filePath);
    const isLCPLicense = isAcceptedExtension("lcpLicence", ext); // || (ext === ".part" && isLcpFile);
    const isLPF = isAcceptedExtension("w3cAudiobook", ext);
    const isPDF = isAcceptedExtension("pdf", ext);
    const convertPdf = isPDF && !!conversion;
    const isCBZ = isAcceptedExtension("cbz", ext);
    const isOPF = isAcceptedExtension("opf", ext);
    const isNccHTML = filePath.replace(/\\/g, "/").toLowerCase().endsWith("/" + acceptedExtensionObject.nccHtml);

    debug("extension", ext);
    debug("lcp/lpf/pdf/cbz/isOPF/isNccHTML", isLCPLicense, isLPF, isPDF, isCBZ, isOPF, isNccHTML);
    // debug(typeof ReadableStream === "undefined" || typeof Promise.allSettled === "undefined");

    if (!acceptedExtensionArray.includes(ext.toLowerCase()) && !isNccHTML) {
        // const store = diMainGet("store");
        // store.dispatch(toastActions.openRequest.build(ToastType.Error, getTranslator().translate("dialog.importError", {
        //     acceptedExtension: `[${ext}] ${acceptedExtensionArray.join(" ")}`,
        // })));
        // return [undefined, false];

        throw new ImportFailure("unsupportedFormat", getTranslator().translate("dialog.importError", {
            acceptedExtension: `[${ext}] ${acceptedExtensionArray.join(" ")}`,
        }));
    }

    let hash =
        isLCPLicense ?
            undefined :
            (isPDF ?
                yield* callTyped(() => computeFileHash(filePath)) :
                ((isOPF || isNccHTML) ? undefined : yield* callTyped(() => extractCrc32OnZip(filePath)))
            );

    const publicationRepository = diMainGet("publication-repository");

    const publicationDocumentWithPreservedIdentifier = preservedIdentifier
        ? yield* callTyped(() => publicationRepository.findByPublicationIdentifier(preservedIdentifier))
        : undefined;
    if (publicationDocumentWithPreservedIdentifier) {
        return [publicationDocumentWithPreservedIdentifier, true];
    }

    let publicationDocumentInRepository = hash
        ? yield* callTyped(() => publicationRepository.findByHashId(hash))
        : undefined;
    if (isPDF && hash && (convertPdf || publicationDocumentInRepository?.sourceFormat === "pdf2epub")) {
        // Older converted books used the original PDF hash. Match those only
        // for EPUB import, while letting both formats coexist in the library.
        if (!(convertPdf && publicationDocumentInRepository?.sourceFormat === "pdf2epub")) {
            hash += convertPdf ? ":pdf2epub" : ":pdf";
            publicationDocumentInRepository = yield* callTyped(() => publicationRepository.findByHashId(hash));
        }
    } else if (isPDF && hash && !publicationDocumentInRepository) {
        // A native PDF imported alongside a legacy EPUB can outlive that EPUB.
        publicationDocumentInRepository = yield* callTyped(() => publicationRepository.findByHashId(hash + ":pdf"));
    }
    if (publicationDocumentInRepository) {
        return [publicationDocumentInRepository, true];
    }

    let publicationDocument: PublicationDocument;
    if (isLCPLicense) {

        debug("is a LCP licence need a converter");
        return yield* callTyped(importLcplFromFS, filePath, willBeImmediatelyFollowedByOpen, lcpHashedPassphrase);

    } else {
        let publicationFilePath = filePath;
        let cleanFct: () => void;
        let linkEpub = false;

        if (isLPF) {

            debug("is a LPF file need a converter");
            // convert .lpf to .audiobook === .webpub
            [publicationFilePath, cleanFct] = yield* callTyped(() => lpfToAudiobookConverter(filePath));

        } else if (convertPdf) {

            if (!pdf2epubRoot()) throw new Error("pdf2epub worker is not configured");
            if (conversion.convertedEpubPath) {
                publicationFilePath = conversion.convertedEpubPath;
                linkEpub = true;
            } else {
                const abort = new AbortController();
                const signal = conversion.signal ? AbortSignal.any([conversion.signal, abort.signal]) : abort.signal;
                try {
                    const { epubPath, outputDirectory, clean } = yield* callTyped(() => pdf2epubConvert(filePath,
                        conversion.onProgress, signal, conversion.options));
                    publicationFilePath = epubPath;
                    linkEpub = outputDirectory !== undefined;
                    cleanFct = clean;
                } finally {
                    if (yield* cancelledTyped()) {
                        abort.abort();
                    }
                }
            }
        } else if (isPDF) {

            debug("is a PDF file need a converter");
            // convert .pdf to .webpub
            publicationFilePath = yield* callTyped(() => pdfPackager(filePath, pdfMetadataFallback));
        } else if (isCBZ) {

            debug("is a CBZ file need a converter");
            // convert .cbz to a fixed-layout .epub
            [publicationFilePath, cleanFct] = yield* callTyped(() => cbzPackager(filePath));
        }

        try {
            if (convertPdf) {
                conversion.signal?.throwIfAborted();
                conversion.onImporting?.();
            }
            publicationDocument = yield* callTyped(
                () => importPublicationFromFS(publicationFilePath, willBeImmediatelyFollowedByOpen, hash, lcpHashedPassphrase,
                    preservedIdentifier, isCBZ ? "cbz" : (convertPdf ? "pdf2epub" : undefined), linkEpub));
        } finally {
            if (cleanFct) {
                yield call(() => cleanFct());
            }
        }
    }

    return [publicationDocument, false];
}
