using Epubmaxxing.ViewModels;
using Epubmaxxing.Worker;
using Xunit;

namespace Epubmaxxing.Tests;

public sealed class ConversionSettingsTests
{
    [Fact]
    public void DefaultsMatchTheBackend()
    {
        var settings = new ConversionSettingsViewModel();

        var request = settings.BuildRequest("/books/a.pdf", "/out");

        Assert.Equal(new ConvertRequest("/books/a.pdf", "comic", "/out", Options: request.Options), request);
        Assert.Equal(new Dictionary<string, object>
        {
            ["profile"] = "kindle-paperwhite",
            ["direction"] = "rtl",
            ["splitSpreads"] = true,
            ["crop"] = true,
            ["color"] = false,
            ["enhance"] = false,
        }, request.Options);

        settings.IsBook = true;
        Assert.Equal(new Dictionary<string, object>
        {
            ["splitLevel"] = "auto",
            ["forceOcr"] = false,
            ["extractImages"] = true,
            ["cover"] = true,
            ["clean"] = true,
            ["skipMarkdown"] = false,
            ["skipEpub"] = false,
        }, settings.BuildRequest("/books/a.pdf", null).Options);
    }

    [Fact]
    public void MapsUserChoicesToWorkerParams()
    {
        var settings = new ConversionSettingsViewModel
        {
            IsBook = true,
            FirstPage = 3,
            MaxPages = 10,
            Language = " pt-BR ",
            IsMarkdownOutput = true,
            ForceOcr = true,
            ExtractImages = false,
        };
        settings.SelectedSplitLevel = settings.SplitLevels.Single(level => level.Value == "2");

        var request = settings.BuildRequest("/books/a.pdf", "/out");

        Assert.Equal("text", request.Mode);
        Assert.Equal(2, request.StartPage);
        Assert.Equal(10, request.MaxPages);
        Assert.Equal("pt-BR", request.Language);
        Assert.Equal("2", request.Options!["splitLevel"]);
        Assert.Equal(true, request.Options["skipEpub"]);
        Assert.Equal(true, request.Options["forceOcr"]);
        Assert.Equal(false, request.Options["extractImages"]);
    }

    [Fact]
    public void MarkdownOutputCannotReuseMarkdown()
    {
        var settings = new ConversionSettingsViewModel { IsBook = true, ReuseMarkdown = true };

        settings.IsMarkdownOutput = true;

        Assert.False(settings.ReuseMarkdown);
        Assert.Equal(false, settings.TextOptions()["skipMarkdown"]);
    }

    [Fact]
    public void AdoptsWorkerProfilesAndCapabilities()
    {
        var settings = new ConversionSettingsViewModel { Enhance = true };
        settings.SelectedProfile = settings.Profiles.Single(profile => profile.Name == "kobo-sage");

        settings.ApplyWorkerInfo(new WorkerInfo(1, null, "cpu", new WorkerCapabilities(true, true, Enhance: false),
            ["text", "comic"], ["rtl", "ltr"],
            [new WorkerProfile("kobo-sage", 1440, 1920), new WorkerProfile("new-reader", 900, 1200)],
            ["auto", "none"], ["en"]));

        Assert.Equal(["kobo-sage", "new-reader"], settings.Profiles.Select(profile => profile.Name));
        Assert.Equal("kobo-sage", settings.SelectedProfile.Name);
        Assert.Equal("New Reader", settings.Profiles[1].DisplayName);
        Assert.Equal(["auto", "none"], settings.SplitLevels.Select(level => level.Value));
        Assert.False(settings.CanEnhance);
        Assert.Equal(false, settings.ComicOptions()["enhance"]);
    }
}
