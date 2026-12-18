using System;
using Epubmaxxing.ViewModels;
using Epubmaxxing.Worker;
using Xunit;

namespace Epubmaxxing.Tests;

public sealed class ConversionProgressTests
{
    [Fact]
    public void ShowsMarkersStepWithItsCount()
    {
        var progress = new JobProgress("job-1", "extracting", 12, 40, "Recognizing Text");
        Assert.Equal("book.pdf · Recognizing Text 12/40", MainViewModel.DescribeProgress("book.pdf", progress));
    }

    [Theory]
    [InlineData("loading_models", "book.pdf · Loading models")]
    [InlineData("extracting", "book.pdf · Reading PDF")]
    [InlineData("custom_stage", "book.pdf · custom stage")]
    public void NamesStagesWithoutAStep(string stage, string expected)
    {
        Assert.Equal(expected, MainViewModel.DescribeProgress("book.pdf", new JobProgress("job-1", stage, 0, null)));
    }

    [Fact]
    public void CountsComicPages()
    {
        Assert.Equal("comic.pdf · Processing pages 3/20",
            MainViewModel.DescribeProgress("comic.pdf", new JobProgress("job-1", "pages", 3, 20)));
    }

    [Theory]
    [InlineData(65, "1:05")]
    [InlineData(3725, "1:02:05")]
    public void FormatsElapsedTime(int seconds, string expected)
    {
        Assert.Equal(expected, MainViewModel.FormatElapsed(TimeSpan.FromSeconds(seconds)));
    }
}
