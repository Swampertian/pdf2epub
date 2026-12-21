# ui — Thorium Reader fork

Desktop UI for pdf2epub, a fork of [Thorium Reader](https://github.com/edrlab/thorium-reader)
(Electron, React, Redux Saga). BSD 3-Clause, see `LICENSE`: keep it, and do not use the
EDRLab or Thorium names or logos to promote this fork.

## Upstream

- Repository: https://github.com/edrlab/thorium-reader
- Commit: `e87f369` (2026-12-18, version 3.6.0-beta.1)

Paths below `ui/` match the upstream repository root, so an upstream diff applies with
`git apply --directory=ui`.

## Removed from the snapshot

Repository infrastructure that the build and tests do not need:

- `.git`, `.github`, `.github_release`, `.agents`, `.claude`, `.vscode`, `.history`
- `AGENTS.md`, `CLAUDE.md`, `DEVELOPERS.md`, `README.md`, `CHANGELOG.md`, `changelogs/`, `docs/`, `img/`, `latest.json`
- `projects/` (customization profile CLI/editor/server, OPDS and PDF annotation test servers)
- Docker and Nix files, `package-*.sh` release scripts
- Tests that need `projects/`: `test/customization-profile-server/`,
  `test/customization-profile-editor/`, `test/customization/e2e/`,
  `test/main/customization/cli.test.ts`, `test/main/network/opdsPkce.test.ts`

Cleanup that follows from it:

- `package.json`: scripts that used `projects/` (`start:opds-*`, `test:pdf-annotations:*`,
  customization profile CLI/editor/server builds, deploys and tests) and the
  `@playwright/test` dev dependency they needed; `package-lock.json` loses only playwright.
- `jest.config.js`: ignore entries for the removed folders.
- `scripts/package-customization-profile.sh`, `scripts/thorium-profile-editor.html`.

On an upstream sync, expect conflicts in these files and keep them pruned.

## Local changes

- `src/main/pdf2epub/converter.ts` (new): runs the pdf2epub JSON-RPC worker, one conversion
  at a time, with an idle timeout and process-tree cleanup.
- `src/renderer/library/components/PdfImport.tsx`: lets users keep PDFs or convert them with shared
  settings for the selection. Conversion progress, cancellation and errors are shown per batch.
- `src/renderer/library/components/PdfConversionSettings.tsx`: exposes page ranges, processing
  devices, text and comic options, EPUB and Markdown output, and reuse of an existing Markdown
  extraction. Drop a PDF folder to queue its direct PDF files, or select PDFs individually.
- `src/main/redux/sagas/api/publication/pdfConversion.ts`: connects the library's conversion
  settings and progress to the worker. Plain PDF imports use Thorium's original importer.
- `src/main/db/document/publication.ts`: `sourceFormat` accepts `"pdf2epub"`.
- `src/main/cli/index.ts`: **spike only**, allows CLI PDF import when `PDF2EPUB_ROOT` is set.
- `test/main/pdf2epub/converter.test.ts` (new).

## Setup and run

From the repository root, `scripts/run.sh` checks the requirements, syncs the Python
backend, installs and builds the UI when needed, and starts it. See `scripts/run.sh --help`.

By hand, with Node >= 22 and npm >= 12:

```sh
cd ui
npm ci --ignore-scripts --allow-git=root
node node_modules/electron/install.js   # Electron binary, skipped by --ignore-scripts
npm run build
PDF2EPUB_ROOT=.. ./node_modules/.bin/electron . --user-data-dir=/tmp/pdf2epub-ui
```

Always pass a separate `--user-data-dir`, so an installed Thorium library is not touched.

Optional: `PDF2EPUB_MAX_PAGES` (spike), `PDF2EPUB_IDLE_TIMEOUT_MS` (default 15 min),
`PDF2EPUB_WORKER_COMMAND` (JSON array replacing `uv run pdf2epub-worker`).

Tests: `npm run testFile -- test/main/pdf2epub/converter.test.ts`, or `npm test` for the suite.
