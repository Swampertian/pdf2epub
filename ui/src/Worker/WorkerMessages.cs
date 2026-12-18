using System.Collections.Generic;

namespace Epubmaxxing.Worker;

public sealed record WorkerInfo(int ProtocolVersion, string? WorkerVersion, string? Device,
    WorkerCapabilities Capabilities, string[] Modes, string[] Directions, WorkerProfile[] Profiles,
    string[] SplitLevels, string[] DetectedLanguages);

public sealed record WorkerCapabilities(bool Text, bool Comic, bool Enhance);
public sealed record WorkerProfile(string Name, int Width, int Height);

public sealed record ConvertRequest(string PdfPath, string Mode, string? OutputDir = null,
    int? StartPage = null, int? MaxPages = null, string? Language = null,
    IReadOnlyDictionary<string, object>? Options = null);

public sealed record ConvertReply(string JobId);
public sealed record CancelRequest(string JobId);
public sealed record CancelReply(string JobId, string State);

public sealed record JobStarted(string JobId);
public sealed record JobProgress(string JobId, string Stage, int? Current, int? Total, string? Detail = null);
public sealed record JobFinished(string JobId, string WorkDir, string? EpubPath);
public sealed record JobFailed(string JobId, WorkerError Error);
public sealed record JobCancelled(string JobId);
public sealed record WorkerError(int Code, string Message);
public sealed record WorkerLog(string Level, string Logger, string Message);
