import * as path from "node:path";
import * as React from "react";
import { useDispatch, useSelector } from "react-redux";
import { PdfConversionCapabilities, PdfConversionFile, PdfConversionOptions } from "readium-desktop/common/api/interface/pdfConversion";
import { DialogType, DialogTypeName } from "readium-desktop/common/models/dialog";
import { dialogActions } from "readium-desktop/common/redux/actions";
import { ILibraryRootState } from "readium-desktop/common/redux/states/renderer/libraryRootState";
import * as styles from "readium-desktop/renderer/assets/styles/components/alert.modals.scss";
import * as Dialog from "readium-desktop/renderer/common/components/Dialog";
import { useTranslator } from "readium-desktop/renderer/common/hooks/useTranslator";
import { apiDispatch } from "readium-desktop/renderer/common/redux/api/api";
import { apiAction } from "../apiAction";
import { isPdfPath } from "../requestPublicationImport";
import { PdfConversionSettings } from "./PdfConversionSettings";

const primaryButton = `${styles.AlertDialogButton} ${styles.yes}`;
const secondaryButton = `${styles.AlertDialogButton} ${styles.abort}`;

type DisplayedPdfConversionFile = PdfConversionFile & { batchId?: string };

function PdfImportDialog({ paths, busy, submitting, error, close, keep, convert }: {
    paths: string[];
    busy: boolean;
    submitting: boolean;
    error: boolean;
    close: () => void;
    keep: () => void;
    convert: (options: PdfConversionOptions) => void;
}) {
    const [__] = useTranslator();
    const [worker, setWorker] = React.useState<PdfConversionCapabilities | null>();
    const [configure, setConfigure] = React.useState(false);
    React.useEffect(() => {
        let mounted = true;
        apiAction("publication/pdfConversionCapabilities").then((result) => {
            if (mounted) setWorker(result);
        }).catch(() => { if (mounted) setWorker(null); });
        return () => { mounted = false; };
    }, []);

    const actions = <>
        <button type="button" className={secondaryButton} disabled={submitting} onClick={close}>{__("dialog.cancel")}</button>
        <button type="button" className={secondaryButton} disabled={submitting} onClick={keep}>{__("pdfConversion.keep")}</button>
    </>;

    return <Dialog.Root triggerless isOpen onOpenChange={(open) => { if (!open && !submitting) close(); }}>
        <Dialog.Portal className={styles.AlertDialogOverlay}>
            <Dialog.Content className={styles.AlertDialogContent} style={{ overflowY: "auto" }}>
                <Dialog.Title className={styles.AlertDialogTitle}>
                    {configure ? __("pdfConversion.settings") : __("pdfConversion.importTitle")}
                </Dialog.Title>
                <Dialog.Description>{__("pdfConversion.description")}</Dialog.Description>
                <ul>{paths.map((file) => <li key={file} title={file}>{path.basename(file)}</li>)}</ul>
                {worker === undefined && !busy && <p role="status">{__("pdfConversion.checking")}</p>}
                {(worker === null || (worker && !worker.capabilities.text && !worker.capabilities.comic)) &&
                    <p role="status">{__("pdfConversion.unavailable")}</p>}
                {error && <p role="alert">{__("pdfConversion.startFailed")}</p>}
                {configure && worker
                    ? <PdfConversionSettings worker={worker} disabled={busy} submitting={submitting} actions={actions} onSubmit={convert} />
                    : <p className={styles.AlertDialogButtonContainer} style={{ flexWrap: "wrap" }}>
                        {actions}
                        <button type="button" className={primaryButton}
                        disabled={busy || !(worker?.capabilities.text || worker?.capabilities.comic)}
                        onClick={() => setConfigure(true)}>{__("pdfConversion.convert")}</button>
                    </p>}
            </Dialog.Content>
        </Dialog.Portal>
    </Dialog.Root>;
}

export function PdfImport() {
    const [__] = useTranslator();
    const dispatch = useDispatch();
    const paths = useSelector((state: ILibraryRootState) => state.dialog.open && state.dialog.type === DialogTypeName.PdfImport
        ? (state.dialog.data as DialogType[DialogTypeName.PdfImport]).paths : undefined);
    const [files, setFiles] = React.useState<DisplayedPdfConversionFile[]>([]);
    const [id, setId] = React.useState<string>();
    const [options, setOptions] = React.useState<PdfConversionOptions>();
    const [working, setWorking] = React.useState(false);
    const [cancelling, setCancelling] = React.useState(false);
    const [error, setError] = React.useState(false);
    const [connectionError, setConnectionError] = React.useState(false);
    const [openFolderError, setOpenFolderError] = React.useState(false);
    const busy = working || !!id;
    const close = () => dispatch(dialogActions.closeRequest.build());

    React.useEffect(() => {
        if (!id) return undefined;
        let disposed = false;
        let timer: ReturnType<typeof setTimeout>;
        let imported = 0;
        const poll = async () => {
            try {
                const result = await apiAction("publication/pdfConversionStatus", id);
                if (disposed) return;
                if (!result) {
                    setFiles((previous) => previous.map((file) => file.status === "queued" ||
                        file.status === "converting" || file.status === "importing" ? { ...file, status: "failed" } : file));
                    setId(undefined);
                    setCancelling(false);
                    return;
                }
                setConnectionError(false);
                const updates = new Map(result.files.map((file) => [file.path, { ...file, batchId: id }]));
                setFiles((previous) => previous.map((file) => updates.get(file.path) ?? file));
                const importedNow = result.files.filter((file) => file.status === "imported").length;
                if (importedNow > imported) {
                    apiDispatch(dispatch)()("publication/findAllRefresh")();
                    imported = importedNow;
                }
                if (!result.running) {
                    setId(undefined);
                    setCancelling(false);
                    return;
                }
            } catch {
                if (disposed) return;
                setConnectionError(true);
            }
            timer = setTimeout(() => { void poll(); }, 500);
        };
        void poll();
        return () => { disposed = true; clearTimeout(timer); };
    }, [dispatch, id]);

    const start = async (selected: string[], settings: PdfConversionOptions, retry = false) => {
        setWorking(true);
        setError(false);
        setConnectionError(false);
        setOpenFolderError(false);
        const pdfs = [...new Set(selected.filter(isPdfPath))];
        try {
            const job = await apiAction("publication/startPdfConversion", pdfs, settings);
            const queued = pdfs.map((file): PdfConversionFile => ({ path: file, status: "queued" }));
            setFiles((previous) => retry
                ? previous.map((file) => queued.find((item) => item.path === file.path) ?? file)
                : queued);
            setOptions(settings);
            setId(job);
            if (!retry) {
                close();
                const otherFiles = selected.filter((file) => !isPdfPath(file));
                if (otherFiles.length) apiDispatch(dispatch)()("publication/importFromFs")(otherFiles, false);
            }
        } catch {
            setError(true);
        } finally {
            setWorking(false);
        }
    };

    const cancel = async () => {
        if (!id) return;
        setCancelling(true);
        try {
            await apiAction("publication/cancelPdfConversion", id);
        } catch {
            setConnectionError(true);
            setCancelling(false);
        }
    };

    const incomplete = files.filter((file) => file.status === "failed" || file.status === "cancelled").map((file) => file.path);
    const openFolder = async (file: DisplayedPdfConversionFile) => {
        setOpenFolderError(false);
        try {
            if (await apiAction("publication/openPdfOutputDirectory", file.batchId, file.path)) return;
        } catch {
            // The folder may have moved since conversion finished.
        }
        setOpenFolderError(true);
    };
    const keepIncomplete = async () => {
        setWorking(true);
        for (const file of incomplete) {
            try {
                const imported = await apiAction("publication/importFromFs", file, false);
                if (!imported?.length) continue;
                setFiles((previous) => previous.filter((item) => item.path !== file));
            } catch {
                // Keep the file in the results so it can be retried.
            }
        }
        setWorking(false);
    };

    const statusLabel = (file: PdfConversionFile): string => {
        switch (file.status) {
            case "queued": return __("pdfConversion.queued");
            case "importing": return __("pdfConversion.importing");
            case "imported": return __("pdfConversion.imported");
            case "saved": return __("pdfConversion.saved");
            case "failed": return __("pdfConversion.failed");
            case "cancelled": return __("pdfConversion.cancelled");
            case "converting":
                switch (file.progress?.stage) {
                    case "loading_models": return __("pdfConversion.models");
                    case "extracting": return __("pdfConversion.extracting");
                    case "pages": return __("pdfConversion.pages");
                    case "saving": return __("pdfConversion.savingMarkdown");
                    case "packaging": return __("pdfConversion.packaging");
                    default: return __("pdfConversion.preparing");
                }
        }
    };

    return <>
        {paths && <PdfImportDialog key={JSON.stringify(paths)} paths={paths} busy={busy} submitting={working} error={error}
            close={() => { setError(false); close(); }}
            keep={() => {
                close();
                apiDispatch(dispatch)()("publication/importFromFs")(paths, false);
            }}
            convert={(settings) => { void start(paths, settings); }} />}
        {!!files.length && <section aria-label={__("pdfConversion.progress")}
            style={{ padding: "0.75rem 1.25rem", borderBottom: "1px solid var(--color-gray-250)" }}>
            <strong>{__("pdfConversion.progress")}</strong>
            <ul style={{ maxHeight: "25vh", overflowY: "auto" }}>
                {files.map((file) => {
                    const active = file.status === "converting" || file.status === "importing";
                    const status = statusLabel(file);
                    const total = file.progress?.total > 0 ? file.progress.total : undefined;
                    const current = total ? Math.min(file.progress.current, total) : undefined;
                    return <li key={file.path} title={file.path}>
                        <span>{path.basename(file.path)} — {status}</span>{" "}
                        {active && <progress aria-label={`${path.basename(file.path)} — ${status}`} max={total} value={current} />}
                        {active && total && <span> {current}/{total}</span>}
                        {file.status === "failed" && file.error && <div>{file.error}</div>}
                        {file.outputDirectory && <div style={{ overflowWrap: "anywhere" }}>
                            <span>{file.outputDirectory}</span>{" "}
                            <button type="button" className={secondaryButton} onClick={() => { void openFolder(file); }}>
                                {__("pdfConversion.openFolder")}
                            </button>
                        </div>}
                    </li>;
                })}
            </ul>
            {connectionError && <p role="alert">{__("pdfConversion.connectionError")}</p>}
            {openFolderError && <p role="alert">{__("pdfConversion.openFolderError")}</p>}
            {error && !paths && <p role="alert">{__("pdfConversion.startFailed")}</p>}
            <div className={styles.AlertDialogButtonContainer}>
                {id && <button type="button" className={secondaryButton} disabled={cancelling}
                    onClick={() => { void cancel(); }}>{cancelling ? __("pdfConversion.cancelling") : __("dialog.cancel")}</button>}
                {!busy && !!incomplete.length && <>
                    <button type="button" className={primaryButton} onClick={() => { void start(incomplete, options, true); }}>
                        {__("pdfConversion.retry")}
                    </button>
                    <button type="button" className={secondaryButton} onClick={() => { void keepIncomplete(); }}>
                        {__("pdfConversion.keep")}
                    </button>
                </>}
                {!busy && <button type="button" className={secondaryButton} onClick={() => { setFiles([]); setError(false); }}>
                    {__("pdfConversion.dismiss")}
                </button>}
            </div>
        </section>}
    </>;
}
