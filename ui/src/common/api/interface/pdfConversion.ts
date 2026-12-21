export type PdfConversionOptions = {
    /** First page to convert, using the worker's zero-based index. */
    startPage?: number;
    maxPages?: number;
    language?: string;
    device?: "cpu" | "cuda" | "mps";
    logLevel?: "debug" | "info" | "warning" | "error";
    outputDir?: string;
} & ({
    mode: "text";
    options?: {
        forceOcr: boolean;
        splitLevel: string;
        extractImages?: boolean;
        cover?: boolean;
        clean?: boolean;
        skipMarkdown?: boolean;
        skipEpub?: boolean;
    };
} | {
    mode: "comic";
    options?: {
        direction: "ltr" | "rtl";
        profile: string;
        enhance: boolean;
        crop?: boolean;
        splitSpreads?: boolean;
        color?: boolean;
    };
});

export interface PdfConversionCapabilities {
    capabilities: { text: boolean; comic: boolean; enhance: boolean };
    splitLevels: string[];
    profiles: { name: string; width?: number; height?: number }[];
    detectedLanguages: string[];
}

export interface PdfConversionProgress {
    stage: string;
    current: number;
    total: number | null;
}

export interface PdfConversionFile {
    path: string;
    status: "queued" | "converting" | "importing" | "imported" | "saved" | "failed" | "cancelled";
    progress?: PdfConversionProgress;
    error?: string;
    outputDirectory?: string;
}

export interface PdfConversionBatch {
    files: PdfConversionFile[];
    running: boolean;
    cancelling: boolean;
}
