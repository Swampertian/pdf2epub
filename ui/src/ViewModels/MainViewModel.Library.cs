using System;
using System.IO;
using System.Threading;
using System.Threading.Tasks;
using CommunityToolkit.Mvvm.ComponentModel;
using CommunityToolkit.Mvvm.Input;
using Epubmaxxing.Models;

namespace Epubmaxxing.ViewModels;

public partial class MainViewModel
{
    [ObservableProperty]
    private string? _libraryPdfDirectory;

    [ObservableProperty]
    private LibraryFile[] _libraryEntries = [];

    [ObservableProperty]
    private string _libraryStatus = "Looking for PDFs and conversions…";

    [RelayCommand(AllowConcurrentExecutions = true)]
    private async Task RefreshLibraryAsync(CancellationToken cancellation)
    {
        var outputDirectory = OutputDirectory;
        var pdfDirectory = LibraryPdfDirectory;
        LibraryStatus = "Looking for PDFs and conversions…";
        try
        {
            var entries = await Task.Run(() => LibraryFiles.Scan(outputDirectory, pdfDirectory, cancellation), cancellation);
            cancellation.ThrowIfCancellationRequested();
            LibraryEntries = entries;
            LibraryStatus = entries.Length == 0 ? "No PDFs or conversions found." : $"{entries.Length} files";
        }
        catch (OperationCanceledException) when (cancellation.IsCancellationRequested)
        {
            // A newer refresh owns the result.
        }
        catch (Exception error) when (error is IOException or UnauthorizedAccessException)
        {
            if (!cancellation.IsCancellationRequested)
                LibraryStatus = $"Could not read the library: {error.Message}";
        }
    }

    private bool CanQueueLibraryPdf(LibraryFile? file) => file is { IsPdf: true } && !IsConverting;

    [RelayCommand(CanExecute = nameof(CanQueueLibraryPdf))]
    private void QueueLibraryPdf(LibraryFile? file)
    {
        if (file is not null)
            AddPaths([file.Path]);
    }
}
