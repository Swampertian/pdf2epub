# Epubmaxxing UI development

The Avalonia app starts `uv run --no-sync pdf2epub-worker` from the worktree
root. Install `uv` on `PATH` and prepare that worktree with
`uv sync --extra cpu` or `uv sync --extra cu132` before running conversions.
The Settings page selects the device; changing it replaces the connected
worker. EPUBs go to `Documents/Epubmaxxing/<pdf name>/` by default; the
Settings page changes that folder (not saved between runs yet).

The settings card on the Import page exposes every option of the worker's
`convert` method (`ConversionSettingsViewModel`): content type (comic or
book), page range, language, and per mode the CLI's flags — output format,
chapter split, OCR, images, cover and paragraph cleanup for books; device
profile, reading direction, margins, spreads, grayscale and Real-ESRGAN for
comics. They apply to every PDF in the queue. Device profiles and split levels
come from the worker's `initialize` reply once it connects.

Run the C# protocol tests with:

```sh
dotnet test ui/tests/Epubmaxxing.Tests/Epubmaxxing.Tests.csproj
```

From the worktree root, run:

```sh
dotnet watch --project ui/src/Epubmaxxing/Epubmaxxing.csproj run
```

Save an `.axaml` file to update the running Debug app. This also works for
the shared design tokens in `Styles/DesignTokens.axaml`. The Debug-only
`TKCode.Spyglass.HotReload` package handles XAML updates through .NET Hot
Reload; no separate Spyglass server or editor extension is required.

C# changes use .NET Hot Reload and may require a restart for unsupported
edits. If prompted by `dotnet watch`, allow a restart; restarting can lose
the current UI state. Stop the watcher with Ctrl+C.

Release builds do not include the development-only hot reload package.
