import * as React from "react";
import { PdfConversionCapabilities, PdfConversionOptions } from "readium-desktop/common/api/interface/pdfConversion";
import * as styles from "readium-desktop/renderer/assets/styles/components/alert.modals.scss";
import { useTranslator } from "readium-desktop/renderer/common/hooks/useTranslator";
import { apiDialogAction } from "../apiAction";

const primaryButton = `${styles.AlertDialogButton} ${styles.yes}`;
const secondaryButton = `${styles.AlertDialogButton} ${styles.abort}`;

export function PdfConversionSettings({ worker, disabled, submitting, actions, onSubmit }: {
    worker: PdfConversionCapabilities;
    disabled: boolean;
    submitting: boolean;
    actions: React.ReactNode;
    onSubmit: (options: PdfConversionOptions) => void;
}) {
    const [__] = useTranslator();
    const [mode, setMode] = React.useState<PdfConversionOptions["mode"]>(worker.capabilities.text ? "text" : "comic");
    const [format, setFormat] = React.useState<"epub" | "markdown">("epub");
    const [reuseMarkdown, setReuseMarkdown] = React.useState(false);
    const [outputDir, setOutputDir] = React.useState<string>();
    const [choosing, setChoosing] = React.useState(false);
    const [directoryError, setDirectoryError] = React.useState(false);
    const languageSuggestionsId = React.useId();
    const markdownOnly = mode === "text" && format === "markdown";
    const reuse = mode === "text" && format === "epub" && reuseMarkdown;
    const defaultProfile = worker.profiles.find(({ name }) => name === "kindle-paperwhite") ?? worker.profiles[0];

    const chooseDirectory = async () => {
        setChoosing(true);
        setDirectoryError(false);
        try {
            const selected = await apiDialogAction("publication/selectPdfOutputDirectory");
            if (selected) setOutputDir(selected);
        } catch {
            setDirectoryError(true);
        } finally {
            setChoosing(false);
        }
    };

    const submit = (event: React.FormEvent<HTMLFormElement>) => {
        event.preventDefault();
        if (disabled || choosing) return;
        const fields = new FormData(event.currentTarget);
        const firstPage = fields.get("firstPage");
        const maxPages = fields.get("maxPages");
        const device = fields.get("device");
        const logLevel = fields.get("logLevel");
        const shared: Omit<PdfConversionOptions, "mode" | "options"> = {
            startPage: firstPage ? Number(firstPage) - 1 : undefined,
            maxPages: maxPages ? Number(maxPages) : undefined,
            language: String(fields.get("language") ?? "").trim() || undefined,
            device: device === "cpu" || device === "cuda" || device === "mps" ? device : undefined,
            logLevel: logLevel === "debug" || logLevel === "warning" || logLevel === "error" ? logLevel : undefined,
            outputDir,
        };
        if (mode === "comic") {
            onSubmit({ ...shared, mode, options: {
                profile: String(fields.get("profile")),
                direction: fields.get("direction") === "ltr" ? "ltr" : "rtl",
                crop: fields.has("crop"),
                splitSpreads: fields.has("splitSpreads"),
                color: !fields.has("grayscale"),
                enhance: fields.has("enhance"),
            } });
        } else {
            onSubmit({ ...shared, mode, options: {
                splitLevel: String(fields.get("splitLevel") ?? "auto"),
                forceOcr: fields.has("forceOcr"),
                extractImages: reuse || fields.has("extractImages"),
                cover: fields.has("cover"),
                clean: fields.has("clean"),
                skipMarkdown: reuse,
                skipEpub: markdownOnly,
            } });
        }
    };

    return <form onSubmit={submit}>
        <fieldset disabled={submitting}>
            <legend>{__("pdfConversion.general")}</legend>
            <p><label>{__("pdfConversion.mode")}{" "}
                <select value={mode} onChange={(event) => setMode(event.target.value === "comic" ? "comic" : "text")}>
                    {worker.capabilities.text && <option value="text">{__("pdfConversion.text")}</option>}
                    {worker.capabilities.comic && <option value="comic">{__("pdfConversion.comic")}</option>}
                </select>
            </label></p>
            <p hidden={mode !== "text"}><label>{__("pdfConversion.outputFormat")}{" "}
                <select value={format} onChange={(event) => {
                    setFormat(event.target.value === "markdown" ? "markdown" : "epub");
                    if (event.target.value === "markdown") setReuseMarkdown(false);
                }}>
                    <option value="epub">{__("pdfConversion.epub")}</option>
                    <option value="markdown">{__("pdfConversion.markdown")}</option>
                </select>
            </label></p>
            <fieldset hidden={mode !== "comic"} disabled={mode !== "comic"}>
                <legend>{__("pdfConversion.comic")}</legend>
                <p><label>{__("pdfConversion.profile")}{" "}
                    <select name="profile" defaultValue={defaultProfile?.name} required>
                        {worker.profiles.map(({ name, width, height }) => <option key={name} value={name}>
                            {name}{width && height ? ` (${width} × ${height} px)` : ""}
                        </option>)}
                    </select>
                </label></p>
                <p><label>{__("pdfConversion.direction")}{" "}
                    <select name="direction" defaultValue="rtl">
                        <option value="rtl">{__("pdfConversion.rtl")}</option>
                        <option value="ltr">{__("pdfConversion.ltr")}</option>
                    </select>
                </label></p>
            </fieldset>
            <p><label>{__("pdfConversion.firstPage")}{" "}
                <input type="number" name="firstPage" min={1} max={Number.MAX_SAFE_INTEGER} step={1} placeholder="1" disabled={reuse} />
            </label></p>
            <p><label>{__("pdfConversion.maxPages")}{" "}
                <input type="number" name="maxPages" min={1} max={Number.MAX_SAFE_INTEGER} step={1}
                    placeholder={__("pdfConversion.allPages")} disabled={reuse} />
            </label></p>
            <p><label>{__("pdfConversion.language")}{" "}
                <input name="language" placeholder={__("pdfConversion.languagePlaceholder")} spellCheck={false}
                    list={languageSuggestionsId} />
            </label></p>
            <datalist id={languageSuggestionsId}>
                {worker.detectedLanguages.map((code) => <option key={code} value={code} />)}
            </datalist>
            <p><label>{__("pdfConversion.device")}{" "}
                <select name="device" defaultValue="">
                    <option value="">{__("pdfConversion.auto")}</option>
                    <option value="cpu">CPU</option>
                    <option value="cuda">CUDA (NVIDIA)</option>
                    <option value="mps">MPS (Apple)</option>
                </select>
            </label></p>
        </fieldset>
        <fieldset disabled={submitting || choosing}>
            <legend>{__("pdfConversion.outputFolder")}</legend>
            <p style={{ overflowWrap: "anywhere" }}>{outputDir ??
                (markdownOnly || reuse ? __("pdfConversion.nextToPdf") : __("pdfConversion.libraryOnly"))}</p>
            <button type="button" className={secondaryButton} onClick={() => { void chooseDirectory(); }}>
                {__("pdfConversion.chooseFolder")}
            </button>{" "}
            {outputDir && <button type="button" className={secondaryButton} onClick={() => setOutputDir(undefined)}>
                {__("pdfConversion.resetFolder")}
            </button>}
            {directoryError && <p role="alert">{__("pdfConversion.folderError")}</p>}
        </fieldset>
        <details>
            <summary>{__("pdfConversion.advanced")}</summary>
            <p><label>{__("pdfConversion.logLevel")}{" "}
                <select name="logLevel" defaultValue="info" disabled={submitting}>
                    <option value="error">{__("pdfConversion.logError")}</option>
                    <option value="warning">{__("pdfConversion.logWarning")}</option>
                    <option value="info">{__("pdfConversion.logInfo")}</option>
                    <option value="debug">{__("pdfConversion.logDebug")}</option>
                </select>
            </label></p>
            <fieldset hidden={mode !== "text"} disabled={submitting || mode !== "text"}>
                <legend>{__("pdfConversion.text")}</legend>
                <p><label>{__("pdfConversion.chapters")}{" "}
                    <select name="splitLevel" defaultValue="auto" disabled={markdownOnly}>
                        {worker.splitLevels.map((level) => <option key={level} value={level}>
                            {level === "auto" ? __("pdfConversion.auto") : level === "none" ? __("pdfConversion.none") : level}
                        </option>)}
                    </select>
                </label></p>
                <p><label><input type="checkbox" name="forceOcr" disabled={reuse} /> {__("pdfConversion.ocr")}</label></p>
                <p><label><input type="checkbox" name="extractImages" defaultChecked disabled={reuse} /> {__("pdfConversion.images")}</label></p>
                <p><label><input type="checkbox" name="cover" defaultChecked disabled={markdownOnly} /> {__("pdfConversion.cover")}</label></p>
                <p><label><input type="checkbox" name="clean" defaultChecked disabled={markdownOnly} /> {__("pdfConversion.clean")}</label></p>
                <p><label><input type="checkbox" checked={reuseMarkdown} disabled={markdownOnly}
                    onChange={(event) => setReuseMarkdown(event.target.checked)} /> {__("pdfConversion.reuseMarkdown")}</label></p>
                <p>{__("pdfConversion.reuseHelp")}</p>
            </fieldset>
            <fieldset hidden={mode !== "comic"} disabled={submitting || mode !== "comic"}>
                <legend>{__("pdfConversion.comic")}</legend>
                <p><label><input type="checkbox" name="crop" defaultChecked /> {__("pdfConversion.crop")}</label></p>
                <p><label><input type="checkbox" name="splitSpreads" defaultChecked /> {__("pdfConversion.splitSpreads")}</label></p>
                <p><label><input type="checkbox" name="grayscale" defaultChecked /> {__("pdfConversion.grayscale")}</label></p>
                <p><label><input type="checkbox" name="enhance" disabled={!worker.capabilities.enhance} />
                    {" "}{__("pdfConversion.enhance")}</label></p>
            </fieldset>
        </details>
        <p className={styles.AlertDialogButtonContainer} style={{ flexWrap: "wrap" }}>
            {actions}
            <button type="submit" className={primaryButton} disabled={disabled || choosing}>
                {markdownOnly ? __("pdfConversion.saveMarkdown") : __("pdfConversion.confirm")}
            </button>
        </p>
    </form>;
}
