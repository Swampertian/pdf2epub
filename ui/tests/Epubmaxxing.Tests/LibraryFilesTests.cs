using Epubmaxxing.Models;
using Xunit;

namespace Epubmaxxing.Tests;

public sealed class LibraryFilesTests
{
    [Fact]
    public void FindsSavedConversionsAndExistingSourcePdfsWithoutDuplicates()
    {
        var root = Directory.CreateTempSubdirectory();
        try
        {
            var output = root.CreateSubdirectory("output");
            var workspace = output.CreateSubdirectory("book");
            var pdfFolder = root.CreateSubdirectory("pdfs");
            var source = Path.Combine(pdfFolder.CreateSubdirectory("nested").FullName, "book.PDF");
            var epub = Path.Combine(workspace.FullName, "book.epub");
            var markdown = Path.Combine(workspace.FullName, "book.md");
            File.WriteAllText(source, "");
            File.WriteAllText(epub, "");
            File.WriteAllText(markdown, "");
            File.WriteAllText(Path.Combine(workspace.FullName, ".source-pdf"), source);
            File.WriteAllText(Path.Combine(workspace.CreateSubdirectory("images").FullName, "notes.md"), "");
            File.WriteAllText(Path.Combine(pdfFolder.FullName, "notes.txt"), "");

            var expected = new[] { epub, markdown, source }.Order();
            Assert.Equal(expected, LibraryFiles.Scan(output.FullName, null, default).Select(file => file.Path).Order());
            Assert.Equal(expected, LibraryFiles.Scan(output.FullName, pdfFolder.FullName, default)
                .Select(file => file.Path).Order());

            File.Delete(source);
            Assert.Equal(2, LibraryFiles.Scan(output.FullName, null, default).Length);
        }
        finally
        {
            root.Delete(recursive: true);
        }
    }
}
