using System;
using System.Diagnostics;
using System.IO;
using System.Linq;
using System.Security.Cryptography;
using System.Threading;
using System.Threading.Tasks;

namespace Epubmaxxing.Worker;

/// <summary>Provisions the locked worker environments shipped with the desktop app.</summary>
internal sealed class DesktopRuntime(string bundleDirectory)
{
    private const string PythonVersion = "3.13.18";
    private const string CudaProbe = "import torch; assert torch.ones(1, device='cuda').item() == 1";

    private readonly string _dataDirectory = Path.Combine(
        Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData,
            Environment.SpecialFolderOption.DoNotVerify), "Epubmaxxing");
    private readonly string _bundleDirectory = bundleDirectory;

    public bool OffersCuda => OperatingSystem.IsLinux()
        && File.Exists(Path.Combine(_bundleDirectory, "pylock.cu132.toml"));

    public bool HasCudaRuntime => OffersCuda && IsReady(EnvironmentPath("cu132"));

    public async Task<string> PrepareAsync(
        string profile, IProgress<string>? progress, CancellationToken cancellation)
    {
        var environment = EnvironmentPath(profile);
        var python = PythonPath(environment);
        if (IsReady(environment))
            return python;

        Directory.CreateDirectory(environment);
        progress?.Report($"Preparing the {DeviceName(profile)} worker for this user…");
        // A second app instance waits for the installer; it must never use a partial environment.
        using var installLock = await WaitForInstallLockAsync(environment, cancellation).ConfigureAwait(false);
        if (IsReady(environment))
            return python;

        File.Delete(Path.Combine(environment, ".ready"));
        await RunUvAsync("Install Python", cancellation, "venv", "--no-project", "--allow-existing",
            "--managed-python", "--python", PythonVersion, environment).ConfigureAwait(false);

        progress?.Report($"Downloading and installing {DeviceName(profile)} libraries…");
        await RunUvAsync("Install worker dependencies", cancellation, "pip", "sync", "--no-build",
            "--require-hashes", "--python", python, Lockfile(profile)).ConfigureAwait(false);
        await RunUvAsync("Install the worker", cancellation, "pip", "install", "--no-deps", "--no-index",
            "--python", python, WorkerWheel()).ConfigureAwait(false);

        progress?.Report($"Checking the {DeviceName(profile)} libraries…");
        var check = StartInBundle(python, "-I", "-X", "utf8", "-c",
            "import torch; from marker.converters.pdf import PdfConverter");
        check.Environment["TORCH_DEVICE"] = "cpu";
        var (exitCode, error) = await RunAsync(check, cancellation).ConfigureAwait(false);
        if (exitCode != 0)
            throw new InvalidOperationException($"The installed worker libraries could not be loaded.\n{error.Trim()}");

        cancellation.ThrowIfCancellationRequested();
        using (File.Create(Path.Combine(environment, ".ready"))) { }
        return python;
    }

    public async Task<bool> CanUseCudaAsync(string python, CancellationToken cancellation)
    {
        using var timeout = CancellationTokenSource.CreateLinkedTokenSource(cancellation);
        timeout.CancelAfter(TimeSpan.FromSeconds(30));
        var startInfo = StartInBundle(python, "-I", "-c", CudaProbe);
        try
        {
            var (exitCode, error) = await RunAsync(startInfo, timeout.Token).ConfigureAwait(false);
            if (exitCode != 0)
                Trace.TraceWarning($"CUDA probe failed: {error.Trim()}");
            return exitCode == 0;
        }
        catch (OperationCanceledException) when (!cancellation.IsCancellationRequested)
        {
            Trace.TraceWarning("CUDA probe timed out.");
            return false;
        }
    }

    public ProcessStartInfo StartWorker(string python) =>
        StartInBundle(python, "-I", "-X", "utf8", "-m", "pdf2epub.worker.server");

    private string Lockfile(string profile) => Path.Combine(_bundleDirectory, $"pylock.{profile}.toml");
    private string WorkerWheel() => Directory.EnumerateFiles(_bundleDirectory, "pdf2epub-*.whl").Single();

    private string EnvironmentPath(string profile)
    {
        if (!Path.IsPathFullyQualified(_dataDirectory))
            throw new InvalidOperationException("Could not locate the per-user application data directory.");

        var lockfile = Lockfile(profile);
        if (!File.Exists(lockfile))
            throw new FileNotFoundException($"The desktop bundle is missing the {profile} dependency lockfile.", lockfile);

        using var release = IncrementalHash.CreateHash(HashAlgorithmName.SHA256);
        release.AppendData(File.ReadAllBytes(lockfile));
        release.AppendData(File.ReadAllBytes(WorkerWheel()));
        var revision = Convert.ToHexString(release.GetHashAndReset())[..24].ToLowerInvariant();
        return Path.Combine(_dataDirectory, "runtimes", $"{profile}-{PythonVersion}-{revision}", "venv");
    }

    private static string PythonPath(string environment) => OperatingSystem.IsWindows()
        ? Path.Combine(environment, "Scripts", "python.exe")
        : Path.Combine(environment, "bin", "python");

    private static bool IsReady(string environment) =>
        File.Exists(Path.Combine(environment, ".ready")) && File.Exists(PythonPath(environment));

    private static string DeviceName(string profile) => profile == "cpu" ? "CPU" : "CUDA";

    private static async Task<FileStream> WaitForInstallLockAsync(string environment, CancellationToken cancellation)
    {
        // Keep the lock outside the venv, where uv may create or update files.
        var path = Path.Combine(Path.GetDirectoryName(environment)!, "install.lock");
        var waiting = Stopwatch.StartNew();
        while (true)
        {
            cancellation.ThrowIfCancellationRequested();
            try
            {
                return File.Open(path, FileMode.OpenOrCreate, FileAccess.ReadWrite, FileShare.None);
            }
            catch (IOException error) when (IsLockConflict(error) && waiting.Elapsed < TimeSpan.FromMinutes(30))
            {
                await Task.Delay(500, cancellation).ConfigureAwait(false);
            }
        }
    }

    private static bool IsLockConflict(IOException error) => (error.HResult & 0xffff) is
        11 or 32 or 33; // EAGAIN on Linux, sharing or lock violation on Windows

    private ProcessStartInfo StartInBundle(string executable, params string[] arguments)
    {
        var startInfo = new ProcessStartInfo(executable)
        {
            WorkingDirectory = _bundleDirectory,
            UseShellExecute = false,
            CreateNoWindow = true,
        };
        foreach (var argument in arguments)
            startInfo.ArgumentList.Add(argument);
        return startInfo;
    }

    private async Task RunUvAsync(string operation, CancellationToken cancellation, params string[] arguments)
    {
        var uv = Path.Combine(_bundleDirectory, OperatingSystem.IsWindows() ? "uv.exe" : "uv");
        var startInfo = StartInBundle(uv, arguments);
        startInfo.Environment["UV_NO_CONFIG"] = "1";
        startInfo.Environment["UV_NO_PROGRESS"] = "1";
        startInfo.Environment["UV_PYTHON_INSTALL_DIR"] = Path.Combine(_dataDirectory, "python");
        startInfo.Environment["UV_CACHE_DIR"] = Path.Combine(_dataDirectory, "uv-cache");
        var (exitCode, error) = await RunAsync(startInfo, cancellation).ConfigureAwait(false);
        if (exitCode != 0)
            throw new InvalidOperationException($"{operation} failed (exit code {exitCode}).\n{error.Trim()}");
        Trace.WriteLine(error.Trim(), operation);
    }

    private static async Task<(int ExitCode, string Error)> RunAsync(
        ProcessStartInfo startInfo, CancellationToken cancellation)
    {
        cancellation.ThrowIfCancellationRequested();
        startInfo.RedirectStandardError = true;
        startInfo.RedirectStandardOutput = true;
        using var process = Process.Start(startInfo)
            ?? throw new InvalidOperationException($"Could not start {startInfo.FileName}.");
        var error = process.StandardError.ReadToEndAsync();
        var output = process.StandardOutput.BaseStream.CopyToAsync(Stream.Null);
        try
        {
            await process.WaitForExitAsync(cancellation).ConfigureAwait(false);
        }
        catch (OperationCanceledException)
        {
            try
            {
                process.Kill(entireProcessTree: true);
            }
            catch (InvalidOperationException) when (process.HasExited)
            {
            }
            await process.WaitForExitAsync().ConfigureAwait(false);
            throw;
        }
        finally
        {
            await Task.WhenAll(error, output).ConfigureAwait(false);
        }
        return (process.ExitCode, await error.ConfigureAwait(false));
    }
}
