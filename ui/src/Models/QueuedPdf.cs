using System.IO;

namespace Epubmaxxing.Models;

/// <summary>A PDF waiting in the conversion queue.</summary>
public sealed record QueuedPdf(string Path)
{
    public string FileName => System.IO.Path.GetFileName(Path);

    public string Title => System.IO.Path.GetFileNameWithoutExtension(Path);

    public string SizeLabel => FormatSize(new FileInfo(Path) is { Exists: true } info ? info.Length : 0);

    private static string FormatSize(long bytes) => bytes switch
    {
        >= 1L << 30 => $"{bytes / (double)(1L << 30):0.0} GB",
        >= 1L << 20 => $"{bytes / (double)(1L << 20):0.0} MB",
        >= 1L << 10 => $"{bytes / (double)(1L << 10):0} KB",
        _ => $"{bytes} B",
    };
}
