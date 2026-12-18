using System;
using System.Collections.Generic;
using System.Collections.ObjectModel;
using System.Linq;
using CommunityToolkit.Mvvm.ComponentModel;
using Epubmaxxing.Worker;

namespace Epubmaxxing.ViewModels;

/// <summary>E-reader screen a comic is fitted to (mirrors pdf2epub.comic.devices).</summary>
public sealed record DeviceProfileOption(string Name, int Width, int Height)
{
    public string DisplayName { get; } = string.Join(' ', Name.Split('-')
        .Select(word => word.Length == 0 ? word : char.ToUpperInvariant(word[0]) + word[1..]));

    public string Resolution => $"{Width} × {Height} px";
}

/// <summary>Heading rank at which a book is split into EPUB sections.</summary>
public sealed record SplitLevelOption(string Value)
{
    public string Label => Value switch
    {
        "auto" => "Automatic",
        "none" => "Single section",
        "1" => "Heading 1",
        _ => $"Headings 1–{Value}",
    };
}

/// <summary>
/// Every option the worker's convert method accepts (see pdf2epub.worker.protocol),
/// with the backend defaults, plus the mapping to a <see cref="ConvertRequest"/>.
/// </summary>
public partial class ConversionSettingsViewModel : ViewModelBase
{
    public const string DefaultProfile = "kindle-paperwhite";

    // Fallbacks until the worker's initialize reply lists its own.
    private static readonly DeviceProfileOption[] KnownProfiles =
    [
        new("kindle-basic", 1072, 1448),
        new("kindle-colorsoft", 1264, 1680),
        new("kindle-oasis", 1264, 1680),
        new("kindle-paperwhite", 1236, 1648),
        new("kindle-scribe", 1860, 2480),
        new("kobo-clara", 1072, 1448),
        new("kobo-elipsa", 1404, 1872),
        new("kobo-libra", 1264, 1680),
        new("kobo-sage", 1440, 1920),
    ];

    private static readonly string[] KnownSplitLevels = ["auto", "1", "2", "3", "4", "5", "6", "none"];

    public ConversionSettingsViewModel()
    {
        Profiles = new ObservableCollection<DeviceProfileOption>(KnownProfiles);
        SplitLevels = new ObservableCollection<SplitLevelOption>(KnownSplitLevels.Select(level => new SplitLevelOption(level)));
        _selectedProfile = Profiles.First(profile => profile.Name == DefaultProfile);
        _selectedSplitLevel = SplitLevels[0];
    }

    // Content type
    [ObservableProperty]
    [NotifyPropertyChangedFor(nameof(IsBook))]
    private bool _isComic = true;

    public bool IsBook
    {
        get => !IsComic;
        set => IsComic = !value;
    }

    public string Mode => IsComic ? "comic" : "text";

    // Pages and metadata (both modes)
    /// <summary>First page to convert, 1-based as shown to the user; null starts at the first page.</summary>
    [ObservableProperty]
    private decimal? _firstPage;

    [ObservableProperty]
    private decimal? _maxPages;

    /// <summary>dc:language override such as pt-BR; empty lets the worker detect it.</summary>
    [ObservableProperty]
    private string? _language;

    // Book (text mode)
    [ObservableProperty]
    [NotifyPropertyChangedFor(nameof(IsMarkdownOutput))]
    [NotifyPropertyChangedFor(nameof(CanReuseMarkdown))]
    private bool _isEpubOutput = true;

    public bool IsMarkdownOutput
    {
        get => !IsEpubOutput;
        set => IsEpubOutput = !value;
    }

    [ObservableProperty]
    private SplitLevelOption _selectedSplitLevel;

    [ObservableProperty]
    private bool _forceOcr;

    [ObservableProperty]
    private bool _extractImages = true;

    [ObservableProperty]
    private bool _useCover = true;

    [ObservableProperty]
    private bool _cleanParagraphs = true;

    [ObservableProperty]
    private bool _reuseMarkdown;

    /// <summary>Reusing the markdown only makes sense when an EPUB is built from it.</summary>
    public bool CanReuseMarkdown => IsEpubOutput;

    // Comic mode
    [ObservableProperty]
    private DeviceProfileOption _selectedProfile;

    [ObservableProperty]
    [NotifyPropertyChangedFor(nameof(IsLeftToRight))]
    private bool _isRightToLeft = true;

    public bool IsLeftToRight
    {
        get => !IsRightToLeft;
        set => IsRightToLeft = !value;
    }

    [ObservableProperty]
    private bool _cropMargins = true;

    [ObservableProperty]
    private bool _splitSpreads = true;

    [ObservableProperty]
    private bool _grayscale = true;

    [ObservableProperty]
    private bool _enhance;

    /// <summary>False once a worker reports that it cannot run Real-ESRGAN (no torch).</summary>
    [ObservableProperty]
    private bool _canEnhance = true;

    public ObservableCollection<DeviceProfileOption> Profiles { get; }
    public ObservableCollection<SplitLevelOption> SplitLevels { get; }

    partial void OnIsEpubOutputChanged(bool value)
    {
        if (!value)
            ReuseMarkdown = false;
    }

    partial void OnCanEnhanceChanged(bool value)
    {
        if (!value)
            Enhance = false;
    }

    /// <summary>Adopts the profiles, split levels and capabilities the connected worker reports.</summary>
    public void ApplyWorkerInfo(WorkerInfo info)
    {
        CanEnhance = info.Capabilities.Enhance;

        if (info.Profiles is { Length: > 0 } profiles)
        {
            var selected = SelectedProfile.Name;
            Replace(Profiles, profiles.Select(profile => new DeviceProfileOption(profile.Name, profile.Width, profile.Height)));
            SelectedProfile = Profiles.FirstOrDefault(profile => profile.Name == selected)
                              ?? Profiles.FirstOrDefault(profile => profile.Name == DefaultProfile)
                              ?? Profiles[0];
        }

        if (info.SplitLevels is { Length: > 0 } levels)
        {
            var selected = SelectedSplitLevel.Value;
            Replace(SplitLevels, levels.Select(level => new SplitLevelOption(level)));
            SelectedSplitLevel = SplitLevels.FirstOrDefault(level => level.Value == selected) ?? SplitLevels[0];
        }
    }

    private static void Replace<T>(ObservableCollection<T> target, IEnumerable<T> items)
    {
        var list = items.ToList();
        if (target.SequenceEqual(list))
            return;
        target.Clear();
        foreach (var item in list)
            target.Add(item);
    }

    public ConvertRequest BuildRequest(string pdfPath, string? outputDir) => new(
        pdfPath, Mode, outputDir,
        StartPage: FirstPage is { } first && first > 1 ? (int)first - 1 : null,
        MaxPages: MaxPages is { } max && max >= 1 ? (int)max : null,
        Language: string.IsNullOrWhiteSpace(Language) ? null : Language.Trim(),
        Options: IsComic ? ComicOptions() : TextOptions());

    /// <summary>Options of text mode, keyed as the worker expects.</summary>
    public IReadOnlyDictionary<string, object> TextOptions() => new Dictionary<string, object>
    {
        ["splitLevel"] = SelectedSplitLevel.Value,
        ["forceOcr"] = ForceOcr,
        ["extractImages"] = ExtractImages,
        ["cover"] = UseCover,
        ["clean"] = CleanParagraphs,
        ["skipMarkdown"] = ReuseMarkdown && CanReuseMarkdown,
        ["skipEpub"] = IsMarkdownOutput,
    };

    /// <summary>Options of comic mode, keyed as the worker expects.</summary>
    public IReadOnlyDictionary<string, object> ComicOptions() => new Dictionary<string, object>
    {
        ["profile"] = SelectedProfile.Name,
        ["direction"] = IsRightToLeft ? "rtl" : "ltr",
        ["splitSpreads"] = SplitSpreads,
        ["crop"] = CropMargins,
        ["color"] = !Grayscale,
        ["enhance"] = Enhance && CanEnhance,
    };
}
