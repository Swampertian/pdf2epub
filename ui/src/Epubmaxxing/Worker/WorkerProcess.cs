using System;
using System.Diagnostics;
using System.IO;
using System.Threading;
using System.Threading.Tasks;

namespace Epubmaxxing.Worker;

public sealed class WorkerProcess : IAsyncDisposable
{
    private const int SupportedProtocolVersion = 1;
    private static readonly TimeSpan StartupTimeout = TimeSpan.FromSeconds(15);
    private static readonly TimeSpan ShutdownTimeout = TimeSpan.FromSeconds(5);

    private readonly SemaphoreSlim _lifecycle = new(1);
    private Process? _process;
    private WorkerClient? _client;
    private WorkerInfo? _info;
    private string? _device;
    private bool _disposed;

    public async Task<(WorkerClient Client, WorkerInfo Info)> ConnectAsync(string? device)
    {
        await _lifecycle.WaitAsync().ConfigureAwait(false);
        try
        {
            ObjectDisposedException.ThrowIf(_disposed, this);
            if (_device == device && _client is { Completion.IsCompleted: false } client && _info is not null)
                return (client, _info);

            await StopAsync().ConfigureAwait(false);
            try
            {
                _process = StartProcess(device);
                _process.BeginErrorReadLine();
                var connection = new WorkerClient(_process.StandardInput.BaseStream, _process.StandardOutput.BaseStream);
                _client = connection;
                connection.Log += entry => Trace.WriteLine($"[{entry.Level}] {entry.Logger}: {entry.Message}", "Worker");
                connection.StartListening();

                using var timeout = new CancellationTokenSource(StartupTimeout);
                var info = await connection.InitializeAsync(timeout.Token).WaitAsync(timeout.Token).ConfigureAwait(false);
                if (info.ProtocolVersion != SupportedProtocolVersion)
                    throw new InvalidDataException($"Unsupported worker protocol {info.ProtocolVersion}; expected {SupportedProtocolVersion}.");

                _info = info;
                _device = device;
                return (connection, info);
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

    private static Process StartProcess(string? device)
    {
        var startInfo = new ProcessStartInfo("uv")
        {
            WorkingDirectory = FindRepositoryRoot(),
            UseShellExecute = false,
            CreateNoWindow = true,
            RedirectStandardInput = true,
            RedirectStandardOutput = true,
            RedirectStandardError = true,
        };
        // Use the environment already provisioned for the selected Torch build.
        startInfo.ArgumentList.Add("run");
        startInfo.ArgumentList.Add("--no-sync");
        startInfo.ArgumentList.Add("pdf2epub-worker");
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

    private async Task StopAsync()
    {
        using var process = _process;
        using var client = _client;
        _process = null;
        _client = null;
        _info = null;
        _device = null;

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
    }

    public async ValueTask DisposeAsync()
    {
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
