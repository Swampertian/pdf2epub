using System;
using System.Diagnostics;
using System.IO;
using System.Runtime.InteropServices;
using System.Threading;
using System.Threading.Tasks;

namespace Epubmaxxing.Worker;

public sealed class WorkerProcess : IAsyncDisposable
{
    private const int SupportedProtocolVersion = 1;
    private static readonly TimeSpan StartupTimeout = TimeSpan.FromSeconds(15);
    private static readonly TimeSpan ShutdownTimeout = TimeSpan.FromSeconds(5);

    private readonly SemaphoreSlim _lifecycle = new(1);
    private readonly CancellationTokenSource _stopping = new();
    private readonly DesktopRuntime? _runtime;
    private Process? _process;
    private WorkerClient? _client;
    private WorkerInfo? _info;
    private string? _device;
    private string? _fallback;
    private bool _disposed;

    public WorkerProcess()
    {
        var engine = Path.Combine(AppContext.BaseDirectory, "engine");
        if (Directory.Exists(engine))
            _runtime = new DesktopRuntime(engine);
    }

    public bool IsPackaged => _runtime is not null;
    public bool OffersCuda => _runtime?.OffersCuda == true;

    public async Task<(WorkerClient Client, WorkerInfo Info, string? Fallback)> ConnectAsync(
        string? device, IProgress<string>? progress = null)
    {
        var cancellation = _stopping.Token;
        await _lifecycle.WaitAsync(cancellation).ConfigureAwait(false);
        try
        {
            ObjectDisposedException.ThrowIf(_disposed, this);
            if (_device == device && _client is { Completion.IsCompleted: false } client && _info is not null)
                return (client, _info, _fallback);

            await StopAsync().ConfigureAwait(false);
            try
            {
                var (startInfo, actualDevice, fallback) = await PrepareLaunchAsync(device, progress, cancellation)
                    .ConfigureAwait(false);
                cancellation.ThrowIfCancellationRequested();
                progress?.Report("Connecting to worker…");
                _process = StartProcess(startInfo, actualDevice);
                _process.BeginErrorReadLine();
                var connection = new WorkerClient(_process.StandardInput.BaseStream, _process.StandardOutput.BaseStream);
                _client = connection;
                connection.Log += entry => Trace.WriteLine($"[{entry.Level}] {entry.Logger}: {entry.Message}", "Worker");
                connection.StartListening();

                using var timeout = CancellationTokenSource.CreateLinkedTokenSource(cancellation);
                timeout.CancelAfter(StartupTimeout);
                var info = await connection.InitializeAsync(timeout.Token).WaitAsync(timeout.Token).ConfigureAwait(false);
                if (info.ProtocolVersion != SupportedProtocolVersion)
                    throw new InvalidDataException($"Unsupported worker protocol {info.ProtocolVersion}; expected {SupportedProtocolVersion}.");

                _info = info;
                _device = device;
                _fallback = fallback;
                return (connection, info, fallback);
            }
            catch
            {
                await StopAsync().ConfigureAwait(false);
                throw;
            }
        }
        finally
        {
            _lifecycle.Release();
        }
    }

    private async Task<(ProcessStartInfo StartInfo, string? Device, string? Fallback)> PrepareLaunchAsync(
        string? device, IProgress<string>? progress, CancellationToken cancellation)
    {
        if (_runtime is null)
        {
            var development = new ProcessStartInfo("uv") { WorkingDirectory = FindRepositoryRoot() };
            development.ArgumentList.Add("run");
            development.ArgumentList.Add("--no-sync");
            development.ArgumentList.Add("pdf2epub-worker");
            return (development, device, null);
        }

        string? fallback = null;
        if (device == "cuda" || (device is null && _runtime.HasCudaRuntime))
        {
            if (!_runtime.OffersCuda || !NativeLibrary.TryLoad("libcuda.so.1", out var driver))
            {
                fallback = "NVIDIA driver unavailable";
            }
            else
            {
                NativeLibrary.Free(driver);
                var cuda = await _runtime.PrepareAsync("cu132", progress, cancellation).ConfigureAwait(false);
                progress?.Report("Checking CUDA…");
                if (await _runtime.CanUseCudaAsync(cuda, cancellation).ConfigureAwait(false))
                    return (_runtime.StartWorker(cuda), "cuda", null);
                fallback = "CUDA check failed";
            }
        }

        var cpu = await _runtime.PrepareAsync("cpu", progress, cancellation).ConfigureAwait(false);
        return (_runtime.StartWorker(cpu), "cpu", fallback);
    }

    private static Process StartProcess(ProcessStartInfo startInfo, string? device)
    {
        startInfo.UseShellExecute = false;
        startInfo.CreateNoWindow = true;
        startInfo.RedirectStandardInput = true;
        startInfo.RedirectStandardOutput = true;
        startInfo.RedirectStandardError = true;
        if (device is not null)
        {
            startInfo.ArgumentList.Add("--device");
            startInfo.ArgumentList.Add(device);
        }

        var process = new Process { StartInfo = startInfo };
        process.ErrorDataReceived += (_, args) =>
        {
            if (args.Data is { } line)
                Trace.WriteLine(line, "Worker stderr");
        };
        try
        {
            if (!process.Start())
                throw new InvalidOperationException("Could not start the Python worker.");
            return process;
        }
        catch
        {
            process.Dispose();
            throw;
        }
    }

    private static string FindRepositoryRoot()
    {
        foreach (var start in new[] { AppContext.BaseDirectory, Environment.CurrentDirectory })
        {
            for (var directory = new DirectoryInfo(start); directory is not null; directory = directory.Parent)
            {
                if (File.Exists(Path.Combine(directory.FullName, "pyproject.toml"))
                    && File.Exists(Path.Combine(directory.FullName, "src", "pdf2epub", "worker", "server.py")))
                    return directory.FullName;
            }
        }
        throw new DirectoryNotFoundException("Could not find the pdf2epub repository root.");
    }

    /// <summary>
    /// Kills the worker without waiting for its job, for a job that ignores cancellation.
    /// The next <see cref="ConnectAsync"/> starts a fresh one.
    /// </summary>
    public async Task TerminateAsync()
    {
        await _lifecycle.WaitAsync().ConfigureAwait(false);
        try
        {
            var (process, client) = Detach();
            using (process)
            using (client)
            {
                if (process is not null)
                    await KillAsync(process).ConfigureAwait(false);
            }
        }
        finally
        {
            _lifecycle.Release();
        }
    }

    private (Process? Process, WorkerClient? Client) Detach()
    {
        var detached = (_process, _client);
        _process = null;
        _client = null;
        _info = null;
        _device = null;
        _fallback = null;
        return detached;
    }

    private static async Task KillAsync(Process process)
    {
        try
        {
            if (!process.HasExited)
                process.Kill(entireProcessTree: true);
        }
        catch (InvalidOperationException) when (process.HasExited)
        {
            // It exited between HasExited and Kill.
        }
        await process.WaitForExitAsync().ConfigureAwait(false);
    }

    private async Task StopAsync()
    {
        var (detachedProcess, detachedClient) = Detach();
        using var process = detachedProcess;
        using var client = detachedClient;

        if (process is null || process.HasExited)
            return;

        using var timeout = new CancellationTokenSource(ShutdownTimeout);
        try
        {
            if (client is { Completion.IsCompleted: false })
                await client.ShutdownAsync(timeout.Token).WaitAsync(timeout.Token).ConfigureAwait(false);
            process.StandardInput.Close();
            await process.WaitForExitAsync(timeout.Token).ConfigureAwait(false);
        }
        catch (Exception error)
        {
            Trace.TraceWarning($"Worker shutdown: {error.Message}");
            await KillAsync(process).ConfigureAwait(false);
        }
    }

    public async Task DisconnectAsync()
    {
        await _lifecycle.WaitAsync().ConfigureAwait(false);
        try
        {
            await StopAsync().ConfigureAwait(false);
        }
        finally
        {
            _lifecycle.Release();
        }
    }

    public async ValueTask DisposeAsync()
    {
        // Stop provisioning before waiting for the connection lock.
        await _stopping.CancelAsync().ConfigureAwait(false);
        await _lifecycle.WaitAsync().ConfigureAwait(false);
        try
        {
            _disposed = true;
            await StopAsync().ConfigureAwait(false);
        }
        finally
        {
            _lifecycle.Release();
        }
    }
}
