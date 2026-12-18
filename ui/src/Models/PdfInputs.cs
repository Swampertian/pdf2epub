using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;

namespace Epubmaxxing.Models;

/// <summary>Result of expanding user-picked paths into PDF files.</summary>
public sealed record PdfExpansion(IReadOnlyList<string> Pdfs, IReadOnlyList<string> EmptyFolders);

/// <summary>
/// Resolves picked or dropped paths into PDF files, like the CLI's
/// <c>workspace.find_pdfs</c>: a folder contributes the PDFs directly inside it
/// (not subfolders), sorted by name; a file counts only if it is a PDF.
/// </summary>
public static class PdfInputs
{
    public static PdfExpansion Expand(IEnumerable<string> paths)
    {
        var pdfs = new List<string>();
        var emptyFolders = new List<string>();
        foreach (var path in paths)
        {
            if (Directory.Exists(path))
            {
                var found = PdfsInFolder(path);
                if (found.Count == 0)
                {
                    emptyFolders.Add(path);
                }
                pdfs.AddRange(found);
            }
            else if (File.Exists(path) && IsPdf(path))
            {
                pdfs.Add(path);
            }
        }

        return new PdfExpansion(pdfs, emptyFolders);
    }

    public static bool IsPdf(string path) =>
        string.Equals(Path.GetExtension(path), ".pdf", StringComparison.OrdinalIgnoreCase);

    private static List<string> PdfsInFolder(string folder) =>
        Directory.EnumerateFiles(folder, "*", SearchOption.TopDirectoryOnly)
            .Where(IsPdf)
            .Order(StringComparer.Ordinal)
            .ToList();
}
