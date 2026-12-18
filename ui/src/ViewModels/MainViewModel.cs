using System;
using System.Collections.Generic;
using System.Collections.ObjectModel;
using System.IO;
using System.Linq;
using System.Threading.Tasks;
using CommunityToolkit.Mvvm.ComponentModel;
using CommunityToolkit.Mvvm.Input;
using Epubmaxxing.Models;
using Epubmaxxing.Worker;

namespace Epubmaxxing.ViewModels;

public partial class MainViewModel : ViewModelBase
{
    [ObservableProperty]
    [NotifyPropertyChangedFor(nameof(IsLibrary))]
    [NotifyPropertyChangedFor(nameof(IsImport))]
    [NotifyPropertyChangedFor(nameof(IsSettings))]
    private AppPage _currentPage = AppPage.Library;

    [ObservableProperty]
    [NotifyPropertyChangedFor(nameof(HasSelection))]
    private QueuedPdf? _selectedFile;

    /// <summary>Feedback from the last import, such as folders without PDFs.</summary>
    [ObservableProperty]
    [NotifyPropertyChangedFor(nameof(HasImportNotice))]
    private string? _importNotice;

    public MainViewModel(WorkerProcess worker)
    {
        _worker = worker;
        Files.CollectionChanged += (_, _) =>
        {
            OnPropertyChanged(nameof(HasFiles));
            OnPropertyChanged(nameof(IsQueueEmpty));
            OnPropertyChanged(nameof(ConvertLabel));
            OnPropertyChanged(nameof(QueueSummary));
            ConvertCommand.NotifyCanExecuteChanged();
        };
    }

    public ObservableCollection<QueuedPdf> Files { get; } = [];

    /// <summary>Options sent with every PDF of the next conversion.</summary>
    public ConversionSettingsViewModel Settings { get; } = new();

    public bool IsLibrary => CurrentPage == AppPage.Library;
    public bool IsImport => CurrentPage == AppPage.Import;
    public bool IsSettings => CurrentPage == AppPage.Settings;

    public bool HasFiles => Files.Count > 0;
    public bool IsQueueEmpty => Files.Count == 0;
    public bool HasSelection => SelectedFile is not null;
    public bool HasImportNotice => ImportNotice is not null;

    public string QueueSummary => Files.Count == 1 ? "1 file" : $"{Files.Count} files";
    public string ConvertLabel => Files.Count == 1 ? "Convert 1 file" : $"Convert {Files.Count} files";

    /// <summary>
    /// Queues PDF files and the PDFs directly inside folders (not subfolders,
    /// like the CLI), skipping non-PDFs and files already queued.
    /// </summary>
    public void AddPaths(IEnumerable<string> paths)
    {
        if (IsConverting)
            return;

        var expansion = PdfInputs.Expand(paths);
        var known = Files.Select(file => file.Path).ToHashSet(StringComparer.Ordinal);
        foreach (var path in expansion.Pdfs.Where(known.Add))
        {
            Files.Add(new QueuedPdf(path));
        }

        ImportNotice = expansion.EmptyFolders.Count switch
        {
            0 => null,
            1 => $"No PDF files found in {Path.GetFileName(Path.TrimEndingDirectorySeparator(expansion.EmptyFolders[0]))}",
            var count => $"No PDF files found in {count} folders",
        };
        SelectedFile ??= Files.FirstOrDefault();
        CurrentPage = AppPage.Import;
    }

    [RelayCommand(CanExecute = nameof(CanEditQueue))]
    private void RemoveFile(QueuedPdf file)
    {
        var index = Files.IndexOf(file);
        Files.Remove(file);
        if (SelectedFile == file || SelectedFile is null)
        {
            SelectedFile = Files.Count == 0 ? null : Files[Math.Clamp(index, 0, Files.Count - 1)];
        }
    }

    [RelayCommand(CanExecute = nameof(CanEditQueue))]
    private void ClearQueue()
    {
        Files.Clear();
        SelectedFile = null;
        ImportNotice = null;
    }

    private bool CanEditQueue() => !IsConverting;

    [RelayCommand]
    private async Task ShowLibraryAsync()
    {
        CurrentPage = AppPage.Library;
        await RefreshLibraryCommand.ExecuteAsync(null);
    }

    [RelayCommand]
    private void ShowImport() => CurrentPage = AppPage.Import;

    [RelayCommand]
    private void ShowSettings() => CurrentPage = AppPage.Settings;
}

public enum AppPage
{
    Library,
    Import,
    Settings
}
