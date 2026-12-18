using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.IO;
using System.Linq;
using System.Threading.Tasks;
using Avalonia.Threading;
using CommunityToolkit.Mvvm.ComponentModel;
using CommunityToolkit.Mvvm.Input;
using Epubmaxxing.Models;
using Epubmaxxing.Worker;
using StreamJsonRpc;

namespace Epubmaxxing.ViewModels;

public partial class MainViewModel
{
    private readonly WorkerProcess _worker;
    private WorkerClient? _client;
    private string? _activeJobId;
    private bool _cancelRequested;

    [ObservableProperty]
    [NotifyCanExecuteChangedFor(nameof(ConvertCommand))]
    [NotifyCanExecuteChangedFor(nameof(RemoveFileCommand))]
    [NotifyCanExecuteChangedFor(nameof(ClearQueueCommand))]
    [NotifyCanExecuteChangedFor(nameof(ResetOutputDirectoryCommand))]
    [NotifyPropertyChangedFor(nameof(CanChangeDevice))]
    private bool _isConverting;

    [ObservableProperty]
    [NotifyCanExecuteChangedFor(nameof(ConvertCommand))]
    [NotifyPropertyChangedFor(nameof(CanChangeDevice))]
    private bool _isConnecting;

    [ObservableProperty]
    private string _device = "Automatic";

    /// <summary>Folder that receives one sub-folder per converted PDF.</summary>
    [ObservableProperty]
    private string _outputDirectory = DefaultOutputDirectory;

    public static string DefaultOutputDirectory { get; } = Path.Combine(DocumentsDirectory(), "Epubmaxxing");

    [ObservableProperty]
    private string _workerStatus = "Worker not connected";

    [ObservableProperty]
    private string? _conversionStatus;

    [ObservableProperty]
    private int _progressPercent;

    [ObservableProperty]
    private bool _isProgressIndeterminate;

    public string[] Devices => !_worker.IsPackaged ? ["Automatic", "CPU", "CUDA", "MPS"]
        : _worker.OffersCuda ? ["Automatic", "CPU", "CUDA"] : ["Automatic", "CPU"];
    public string? DeviceHelp => _worker.OffersCuda
        ? "CUDA is optional. Selecting it downloads several GB on the next conversion. Automatic uses CUDA only once installed."
        : null;
    public bool CanChangeDevice => !IsConverting && !IsConnecting;

    private static string DocumentsDirectory()
    {
        var documents = Environment.GetFolderPath(Environment.SpecialFolder.MyDocuments);
        return string.IsNullOrEmpty(documents)
            ? Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.UserProfile), "Documents")
            : documents;
    }

    [RelayCommand(CanExecute = nameof(CanEditQueue))]
    private void ResetOutputDirectory() => OutputDirectory = DefaultOutputDirectory;

    private string? WorkerDevice => Device == "Automatic" ? null : Device.ToLowerInvariant();

    private bool CanConvert() => HasFiles && !IsConnecting && !IsConverting;
    private bool CanCancelConversion() => _activeJobId is not null && !_cancelRequested;

    partial void OnDeviceChanged(string value)
    {
        if (_client is not null && !_worker.IsPackaged)
            _ = ConnectWorkerAsync();
    }

    private async Task<(WorkerClient Client, WorkerInfo Info, string? Fallback)?> ConnectWorkerAsync()
    {
        IsConnecting = true;
        WorkerStatus = "Connecting to worker…";
        try
        {
            var progress = new Progress<string>(status =>
            {
                if (IsConnecting)
                    WorkerStatus = status;
            });
            var connection = await _worker.ConnectAsync(WorkerDevice, progress);
            if (!ReferenceEquals(_client, connection.Client))
            {
                _client = connection.Client;
                _ = ObserveConnectionAsync(connection.Client);
            }
            var device = connection.Info.Device?.ToUpperInvariant() ?? Device;
            WorkerStatus = connection.Fallback is { } reason
                ? $"Worker connected · {device} ({reason})"
                : $"Worker connected · {device}";
            return connection;
        }
        catch (Exception error)
        {
            _client = null;
            WorkerStatus = "Worker unavailable";
            ConversionStatus = error.Message;
            Trace.TraceError($"Worker connection: {error}");
            return null;
        }
        finally
        {
            IsConnecting = false;
        }
    }

    private async Task ObserveConnectionAsync(WorkerClient client)
    {
        try
        {
            await client.Completion;
        }
        catch (Exception error)
        {
            Trace.TraceWarning($"Worker connection closed: {error.Message}");
        }

        if (ReferenceEquals(_client, client) && !IsConnecting)
        {
            _client = null;
            WorkerStatus = "Worker disconnected";
        }
    }

    [RelayCommand(CanExecute = nameof(CanConvert))]
    private async Task ConvertAsync()
    {
        IsConverting = true;
        IsProgressIndeterminate = true;
        _cancelRequested = false;
        ConversionStatus = "Preparing conversion…";
        try
        {
            if (await ConnectWorkerAsync() is not { } connection)
                return;

            Settings.ApplyWorkerInfo(connection.Info);
            var mode = Settings.Mode;
            if (Settings.IsComic ? !connection.Info.Capabilities.Comic : !connection.Info.Capabilities.Text)
            {
                ConversionStatus = $"The worker does not support {mode} conversion.";
                return;
            }

            var converted = 0;
            var failures = new List<string>();
            foreach (var file in Files.ToArray())
            {
                SelectedFile = file;
                var outcome = await ConvertFileAsync(connection.Client, file);
                if (outcome.Result == JobResult.Cancelled)
                    return;
                if (outcome.Result == JobResult.Finished)
                {
                    converted++;
                    RemoveFile(file);
                }
                else
                {
                    // Keep the failed PDF queued so it can be retried; move on to the next one.
                    failures.Add(outcome.Status);
                }
                if (_cancelRequested)
                    return;
            }
            ConversionStatus = Summary(converted, failures);
        }
        catch (Exception error)
        {
            ConversionStatus = $"Conversion interrupted: {error.Message}";
            Trace.TraceError($"Worker conversion: {error}");
        }
        finally
        {
            IsProgressIndeterminate = false;
            IsConverting = false;
        }
    }

    private static string Summary(int converted, IReadOnlyList<string> failures)
    {
        var done = converted == 1 ? "1 file converted" : $"{converted} files converted";
        return failures.Count switch
        {
            0 => $"{done}.",
            1 => $"{done}, 1 failed (kept in queue).\n{failures[0]}",
            _ => $"{done}, {failures.Count} failed (kept in queue).\n{string.Join("\n", failures)}",
        };
    }

    private enum JobResult { Finished, Failed, Cancelled }

    private async Task<(JobResult Result, string Status)> ConvertFileAsync(WorkerClient client, QueuedPdf file)
    {
        // Subscribe before sending convert: a short job can finish before the UI resumes after the reply.
        var finished = new TaskCompletionSource<(JobResult Result, string Status)>(TaskCreationOptions.RunContinuationsAsynchronously);
        string? jobId = null;
        // Notifications can arrive before the convert reply sets jobId; only one job runs at a time, so accept those.
        bool IsThisJob(string id) => jobId is null || jobId == id;
        var showProgress = true;
        void UpdateStatus(string status, int? percent = null) => Dispatcher.UIThread.Post(() =>
        {
            if (!showProgress || _cancelRequested)
                return;
            ConversionStatus = status;
            IsProgressIndeterminate = percent is null;
            ProgressPercent = percent ?? 0;
        });

        void OnStarted(JobStarted job)
        {
            if (IsThisJob(job.JobId))
                UpdateStatus($"Converting {file.FileName}…");
        }
        void OnProgress(JobProgress progress)
        {
            if (!IsThisJob(progress.JobId))
                return;
            int? percent = progress is { Current: int current, Total: > 0 }
                ? (int)Math.Clamp(100.0 * current / progress.Total.Value, 0, 100)
                : null;
            UpdateStatus($"{file.FileName} · {progress.Stage.Replace('_', ' ')}", percent);
        }
        void OnFinished(JobFinished job)
        {
            if (IsThisJob(job.JobId))
                finished.TrySetResult((JobResult.Finished, $"Saved: {job.EpubPath ?? job.WorkDir}"));
        }
        void OnFailed(JobFailed job)
        {
            if (IsThisJob(job.JobId))
                finished.TrySetResult((JobResult.Failed, $"{file.FileName}: {job.Error.Message}"));
        }
        void OnCancelled(JobCancelled job)
        {
            if (IsThisJob(job.JobId))
                finished.TrySetResult((JobResult.Cancelled, $"Cancelled: {file.FileName}"));
        }

        client.JobStarted += OnStarted;
        client.JobProgress += OnProgress;
        client.JobFinished += OnFinished;
        client.JobFailed += OnFailed;
        client.JobCancelled += OnCancelled;
        try
        {
            IsProgressIndeterminate = true;
            ConversionStatus = $"Submitting {file.FileName}…";
            ConvertReply reply;
            try
            {
                reply = await client.ConvertAsync(Settings.BuildRequest(Path.GetFullPath(file.Path),
                    Path.GetFullPath(OutputDirectory)));
            }
            catch (RemoteInvocationException error)
            {
                // The worker rejected this file (e.g. no longer exists); the connection is still usable.
                return (JobResult.Failed, $"{file.FileName}: {error.Message}");
            }
            jobId = reply.JobId;
            _activeJobId = reply.JobId;
            CancelConversionCommand.NotifyCanExecuteChanged();

            if (await Task.WhenAny(finished.Task, client.Completion) == client.Completion && !finished.Task.IsCompleted)
                throw new IOException("The worker disconnected before reporting the result.");

            var result = await finished.Task;
            ConversionStatus = result.Status;
            return result;
        }
        finally
        {
            showProgress = false;
            _activeJobId = null;
            CancelConversionCommand.NotifyCanExecuteChanged();
            client.JobStarted -= OnStarted;
            client.JobProgress -= OnProgress;
            client.JobFinished -= OnFinished;
            client.JobFailed -= OnFailed;
            client.JobCancelled -= OnCancelled;
        }
    }

    [RelayCommand(CanExecute = nameof(CanCancelConversion))]
    private async Task CancelConversionAsync()
    {
        if (_activeJobId is not { } jobId || _client is not { } client)
            return;

        _cancelRequested = true;
        CancelConversionCommand.NotifyCanExecuteChanged();
        ConversionStatus = "Cancelling…";
        try
        {
            await client.CancelAsync(new CancelRequest(jobId));
        }
        catch (Exception error)
        {
            if (_activeJobId == jobId)
            {
                _cancelRequested = false;
                ConversionStatus = $"Could not cancel: {error.Message}";
                CancelConversionCommand.NotifyCanExecuteChanged();
            }
        }
    }

    public ValueTask StopWorkerAsync() => _worker.DisposeAsync();
}
