using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.Linq;
using Avalonia.Controls;
using Avalonia.Input;
using Avalonia.Interactivity;
using Avalonia.Platform.Storage;
using Avalonia.Threading;
using Epubmaxxing.Models;
using Epubmaxxing.ViewModels;

namespace Epubmaxxing.Views;

public partial class MainWindow : Window
{
    private bool _closing;
    private bool _workerStopped;

    private static readonly FilePickerFileType PdfFileType = new("PDF documents")
    {
        Patterns = ["*.pdf"],
        MimeTypes = ["application/pdf"],
    };

    public MainWindow()
    {
        InitializeComponent();
        ImportPage.AddHandler(DragDrop.DragEnterEvent, OnDragEnter);
        ImportPage.AddHandler(DragDrop.DragLeaveEvent, OnDragLeave);
        ImportPage.AddHandler(DragDrop.DropEvent, OnDrop);
        Opened += async (_, _) =>
        {
            if (ViewModel is { } viewModel)
                await viewModel.RefreshLibraryCommand.ExecuteAsync(null);
        };
        Closing += OnClosing;
    }

    private MainViewModel? ViewModel => DataContext as MainViewModel;

    private async void OnClosing(object? sender, WindowClosingEventArgs e)
    {
        if (_workerStopped || ViewModel is not { } viewModel)
            return;

        e.Cancel = true;
        if (_closing)
            return;

        _closing = true;
        IsEnabled = false;
        try
        {
            await viewModel.StopWorkerAsync();
        }
        catch (System.Exception error)
        {
            Trace.TraceError($"Could not stop worker: {error}");
        }
        finally
        {
            _workerStopped = true;
            Dispatcher.UIThread.Post(Close);
        }
    }

    private async void OnChooseLibraryFolderClicked(object? sender, RoutedEventArgs e)
    {
        if (ViewModel is not { } viewModel)
            return;

        try
        {
            var folders = await StorageProvider.OpenFolderPickerAsync(new FolderPickerOpenOptions
            {
                Title = "Select a folder to scan for PDFs",
            });
            if (LocalPaths(folders).FirstOrDefault() is { } path)
            {
                viewModel.LibraryPdfDirectory = path;
                await viewModel.RefreshLibraryCommand.ExecuteAsync(null);
            }
        }
        catch (Exception error)
        {
            viewModel.LibraryStatus = $"Could not choose a PDF folder: {error.Message}";
        }
    }

    private async void OnOpenLibraryFileClicked(object? sender, RoutedEventArgs e)
    {
        if (sender is not Button { DataContext: LibraryFile entry } || ViewModel is not { } viewModel)
            return;

        try
        {
            using var file = await StorageProvider.TryGetFileFromPathAsync(entry.Path);
            if (file is null || !await Launcher.LaunchFileAsync(file))
                viewModel.LibraryStatus = $"Could not open {entry.FileName}.";
        }
        catch (Exception error)
        {
            viewModel.LibraryStatus = $"Could not open {entry.FileName}: {error.Message}";
        }
    }

    private async void OnBrowseFilesClicked(object? sender, RoutedEventArgs e)
    {
        var files = await StorageProvider.OpenFilePickerAsync(new FilePickerOpenOptions
        {
            Title = "Select PDFs",
            AllowMultiple = true,
            FileTypeFilter = [PdfFileType],
        });
        ViewModel?.AddPaths(LocalPaths(files));
    }

    private async void OnBrowseFolderClicked(object? sender, RoutedEventArgs e)
    {
        var folders = await StorageProvider.OpenFolderPickerAsync(new FolderPickerOpenOptions
        {
            Title = "Select folders with PDFs",
            AllowMultiple = true,
        });
        ViewModel?.AddPaths(LocalPaths(folders));
    }

    private async void OnChooseOutputClicked(object? sender, RoutedEventArgs e)
    {
        if (ViewModel is not { } viewModel)
            return;

        var start = await StorageProvider.TryGetFolderFromPathAsync(viewModel.OutputDirectory);
        var folders = await StorageProvider.OpenFolderPickerAsync(new FolderPickerOpenOptions
        {
            Title = "Select output folder",
            SuggestedStartLocation = start,
        });
        if (LocalPaths(folders).FirstOrDefault() is { } path)
            viewModel.OutputDirectory = path;
    }

    private void OnDragEnter(object? sender, DragEventArgs e)
    {
        EmptyDropZone.Classes.Set("dragover", true);
        e.DragEffects = DragDropEffects.Copy;
    }

    private void OnDragLeave(object? sender, DragEventArgs e) => EmptyDropZone.Classes.Set("dragover", false);

    private void OnDrop(object? sender, DragEventArgs e)
    {
        EmptyDropZone.Classes.Set("dragover", false);
        var files = e.DataTransfer.TryGetFiles() ?? [];
        ViewModel?.AddPaths(LocalPaths(files));
    }

    private static IEnumerable<string> LocalPaths(IEnumerable<IStorageItem> items) =>
        items.Select(item => item.TryGetLocalPath()).OfType<string>();
}
