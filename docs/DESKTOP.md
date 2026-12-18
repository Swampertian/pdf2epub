# Epubmaxxing desktop

## Install and convert

1. Extract `Epubmaxxing-linux-x64.tar.gz` (64-bit Linux) or
   `Epubmaxxing-win-x64.zip` (64-bit Windows 10/11) to a folder you can keep.
2. Open `Epubmaxxing` on Linux or `Epubmaxxing.exe` on Windows.
3. Add a PDF and choose **Convert**. The app sets up Python and the CPU
   libraries for your user account on the first conversion. Keep the app
   folder intact; you do not need admin access, Python, .NET, `uv` or an SDK.

Linux requires a graphical desktop and the usual .NET/Avalonia system
libraries (including glibc, ICU, OpenSSL, X11 or Wayland, and fontconfig).
The build targets Ubuntu 24.04 x64. On Windows, if PyTorch reports a missing
Visual C++ runtime DLL, install the
[Microsoft Visual C++ Redistributable (x64)](https://aka.ms/vc14/vc_redist.x64.exe).

An internet connection is needed for the first setup. The first book
conversion also downloads about 3.3 GiB of Marker/Surya models from their
original source. Close and reopen the app to retry an interrupted setup;
completed downloads are reused. After the downloads, conversion runs locally
and can be used offline. The application and model weights have separate
licenses; see [the Marker model license](https://github.com/datalab-to/marker/blob/v1.10.2/MODEL_LICENSE).

The downloaded Python and worker libraries are stored under
`%LOCALAPPDATA%\Epubmaxxing` on Windows and `$XDG_DATA_HOME/Epubmaxxing`
(`~/.local/share/Epubmaxxing` by default) on Linux. Model caches are shared
between the CPU and CUDA environments. To remove the app, close it and remove
the extracted folder and its user-data directory. Converted books and shared
model caches are stored separately.

## Optional NVIDIA acceleration on Linux

With a working NVIDIA driver that supports the CUDA 13.2 PyTorch build,
select **CUDA** in Settings and start a conversion. The app downloads several
GiB into a separate environment and checks that it can run a CUDA operation.
If the driver is unavailable or the CUDA operation fails, it reports the
reason and uses CPU. **Automatic** prefers a working CUDA environment once
installed; it never downloads CUDA by itself. **CPU** always uses the CPU
environment. Windows ships with CPU support in this release.

## Build the archives

From the repository root with the .NET 10 SDK and `uv` 0.13.10:

```sh
uv run --no-project scripts/build-desktop.py linux-x64
uv run --no-project scripts/build-desktop.py win-x64
```

The archives are written to `out/desktop/`. The **Desktop packages** GitHub
Actions workflow builds both targets on their native OS, extracts each archive,
and checks that the bundled app can provision and start its CPU worker. It
uploads the archives as workflow artifacts.
