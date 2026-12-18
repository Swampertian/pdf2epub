using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using System.Threading;

namespace Epubmaxxing.Models;

public sealed record LibraryFile(string Path, DateTime Modified)
{
    public string FileName => System.IO.Path.GetFileName(Path);
    public bool IsPdf => PdfInputs.IsPdf(Path);
}

public static class LibraryFiles
{
    // Written by the worker beside the output files in each conversion workspace.
    private const string SourcePdfMarker = ".source-pdf";

    public static LibraryFile[] Scan(string outputDirectory, string? pdfDirectory, CancellationToken cancellation)
    {
        var comparer = OperatingSystem.IsWindows() ? StringComparer.OrdinalIgnoreCase : StringComparer.Ordinal;
        var files = new HashSet<string>(comparer);
        var workspaces = new HashSet<string>(comparer);
        foreach (var path in Enumerate(outputDirectory, maxDepth: 1))
        {
            cancellation.ThrowIfCancellationRequested();
            if (PdfInputs.IsPdf(path))
                files.Add(path);
            else if (Path.GetExtension(path).ToLowerInvariant() is ".epub" or ".md")
            {
                files.Add(path);
                workspaces.Add(Path.GetDirectoryName(path)!);
            }
        }

        foreach (var workspace in workspaces)
        {
            cancellation.ThrowIfCancellationRequested();
            if (ReadSourcePdf(workspace) is { } source)
                files.Add(source);
        }

        if (pdfDirectory is not null)
        {
            foreach (var path in Enumerate(pdfDirectory, maxDepth: int.MaxValue))
            {
                cancellation.ThrowIfCancellationRequested();
                if (PdfInputs.IsPdf(path))
                    files.Add(path);
            }
        }

        return files.Select(path => new LibraryFile(path, File.GetLastWriteTimeUtc(path)))
            .OrderByDescending(file => file.Modified)
            .ThenBy(file => file.Path, comparer)
            .ToArray();
    }

    private static IEnumerable<string> Enumerate(string directory, int maxDepth) =>
        Directory.Exists(directory)
            ? Directory.EnumerateFiles(directory, "*", new EnumerationOptions
            {
                RecurseSubdirectories = true,
                MaxRecursionDepth = maxDepth,
                IgnoreInaccessible = true,
                AttributesToSkip = FileAttributes.Hidden | FileAttributes.System | FileAttributes.ReparsePoint,
            })
            : [];

    private static string? ReadSourcePdf(string workspace)
    {
        try
        {
            var marker = Path.Combine(workspace, SourcePdfMarker);
            if (!File.Exists(marker))
                return null;
            var path = File.ReadAllText(marker).TrimEnd('\r', '\n');
            return Path.IsPathFullyQualified(path) && PdfInputs.IsPdf(path) && File.Exists(path) ? path : null;
        }
        catch (Exception error) when (error is IOException or UnauthorizedAccessException)
        {
            // The workspace can disappear or become unreadable while the library is scanning.
            return null;
        }
    }
}
