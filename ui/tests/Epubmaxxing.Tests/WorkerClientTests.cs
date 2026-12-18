using System.IO.Pipelines;
using System.Text.Json;
using Epubmaxxing.ViewModels;
using Epubmaxxing.Worker;
using StreamJsonRpc;
using Xunit;

namespace Epubmaxxing.Tests;

public sealed class WorkerClientTests
{
    [Fact]
    public async Task SendsTypedCallsAsNewlineDelimitedJson()
    {
        using var worker = new FakeWorker();
        var initialize = worker.Client.InitializeAsync();
        await worker.ReplyAsync("initialize", """
            {"protocolVersion":1,"workerVersion":"0.2.0","device":"cpu","capabilities":{"text":false,"comic":true,"enhance":false},"modes":["text","comic"],"directions":["rtl"],"profiles":[{"name":"kindle","width":800,"height":1000}],"splitLevels":[],"detectedLanguages":[]}
            """);
        var info = await initialize.WaitAsync(FakeWorker.Timeout);
        Assert.Equal(1, info.ProtocolVersion);
        Assert.True(info.Capabilities.Comic);
        Assert.Equal(new WorkerProfile("kindle", 800, 1000), Assert.Single(info.Profiles));

        var convert = worker.Client.ConvertAsync(new ConvertRequest("/books/vol 1.pdf", "comic", MaxPages: 2));
        await worker.ReplyAsync("convert", """{"jobId":"1"}""", args =>
        {
            Assert.Equal("/books/vol 1.pdf", args.GetProperty("pdfPath").GetString());
            Assert.Equal("comic", args.GetProperty("mode").GetString());
            Assert.Equal(2, args.GetProperty("maxPages").GetInt32());
        });
        Assert.Equal("1", (await convert.WaitAsync(FakeWorker.Timeout)).JobId);

        var cancel = worker.Client.CancelAsync(new CancelRequest("1"));
        await worker.ReplyAsync("cancel", """{"jobId":"1","state":"cancelled"}""",
            args => Assert.Equal("1", args.GetProperty("jobId").GetString()));
        Assert.Equal(new CancelReply("1", "cancelled"), await cancel.WaitAsync(FakeWorker.Timeout));

        var shutdown = worker.Client.ShutdownAsync();
        await worker.ReplyAsync("shutdown", "null");
        await shutdown.WaitAsync(FakeWorker.Timeout);
    }

    [Fact]
    public async Task DispatchesJobAndLogNotifications()
    {
        using var worker = new FakeWorker();
        var started = new TaskCompletionSource<JobStarted>();
        var progress = new TaskCompletionSource<JobProgress>();
        var finished = new TaskCompletionSource<JobFinished>();
        var failed = new TaskCompletionSource<JobFailed>();
        var cancelled = new TaskCompletionSource<JobCancelled>();
        var log = new TaskCompletionSource<WorkerLog>();
        worker.Client.JobStarted += started.SetResult;
        worker.Client.JobProgress += progress.SetResult;
        worker.Client.JobFinished += finished.SetResult;
        worker.Client.JobFailed += failed.SetResult;
        worker.Client.JobCancelled += cancelled.SetResult;
        worker.Client.Log += log.SetResult;

        await worker.SendAsync("""{"jsonrpc":"2.0","method":"job/started","params":{"jobId":"1"}}""");
        await worker.SendAsync("""{"jsonrpc":"2.0","method":"job/progress","params":{"jobId":"1","stage":"render","current":null,"total":null}}""");
        await worker.SendAsync("""{"jsonrpc":"2.0","method":"job/finished","params":{"jobId":"1","workDir":"/out","epubPath":"/out/book.epub"}}""");
        await worker.SendAsync("""{"jsonrpc":"2.0","method":"job/failed","params":{"jobId":"2","error":{"code":-32010,"message":"invalid PDF","data":{"type":"ValueError"}}}}""");
        await worker.SendAsync("""{"jsonrpc":"2.0","method":"job/cancelled","params":{"jobId":"3"}}""");
        await worker.SendAsync("""{"jsonrpc":"2.0","method":"log","params":{"level":"info","logger":"worker","message":"ready"}}""");

        Assert.Equal(new JobStarted("1"), await started.Task.WaitAsync(FakeWorker.Timeout));
        Assert.Equal(new JobProgress("1", "render", null, null), await progress.Task.WaitAsync(FakeWorker.Timeout));
        Assert.Equal(new JobFinished("1", "/out", "/out/book.epub"), await finished.Task.WaitAsync(FakeWorker.Timeout));
        Assert.Equal(new JobFailed("2", new WorkerError(-32010, "invalid PDF")), await failed.Task.WaitAsync(FakeWorker.Timeout));
        Assert.Equal(new JobCancelled("3"), await cancelled.Task.WaitAsync(FakeWorker.Timeout));
        Assert.Equal(new WorkerLog("info", "worker", "ready"), await log.Task.WaitAsync(FakeWorker.Timeout));
    }

    [Fact]
    public async Task RejectsRpcErrors()
    {
        using var worker = new FakeWorker();
        var convert = worker.Client.ConvertAsync(new ConvertRequest("relative.pdf", "comic"));
        await worker.ReplyAsync("convert", """{"code":-32602,"message":"pdfPath must be absolute"}""",
            replyField: "error");

        var error = await Assert.ThrowsAsync<RemoteMethodNotFoundException>(
            () => convert.WaitAsync(FakeWorker.Timeout));
        Assert.Equal("pdfPath must be absolute", error.Message);
    }

    [Fact]
    public async Task SendsOptionsAsCamelCaseObject()
    {
        using var worker = new FakeWorker();
        var settings = new ConversionSettingsViewModel { CropMargins = false };

        var convert = worker.Client.ConvertAsync(settings.BuildRequest("/books/a.pdf", "/out"));
        await worker.ReplyAsync("convert", """{"jobId":"1"}""", args =>
        {
            var options = args.GetProperty("options");
            Assert.False(options.GetProperty("crop").GetBoolean());
            Assert.Equal("kindle-paperwhite", options.GetProperty("profile").GetString());
            Assert.Equal("rtl", options.GetProperty("direction").GetString());
        });
        Assert.Equal("1", (await convert.WaitAsync(FakeWorker.Timeout)).JobId);
    }

    private sealed class FakeWorker : IDisposable
    {
        public static readonly TimeSpan Timeout = TimeSpan.FromSeconds(5);

        private readonly StreamReader _requests;
        private readonly StreamWriter _responses;

        public FakeWorker()
        {
            var requests = new Pipe();
            var responses = new Pipe();
            _requests = new StreamReader(requests.Reader.AsStream());
            _responses = new StreamWriter(responses.Writer.AsStream()) { AutoFlush = true, NewLine = "\n" };
            Client = new WorkerClient(requests.Writer.AsStream(), responses.Reader.AsStream());
            Client.StartListening();
        }

        public WorkerClient Client { get; }

        public Task SendAsync(string message) => _responses.WriteLineAsync(message).WaitAsync(Timeout);

        public async Task ReplyAsync(string method, string payload, Action<JsonElement>? checkArguments = null,
            string replyField = "result")
        {
            var line = await _requests.ReadLineAsync().WaitAsync(Timeout);
            using var request = JsonDocument.Parse(Assert.IsType<string>(line));
            var root = request.RootElement;
            Assert.Equal("2.0", root.GetProperty("jsonrpc").GetString());
            Assert.Equal(method, root.GetProperty("method").GetString());
            checkArguments?.Invoke(root.GetProperty("params"));

            await SendAsync($$"""{"jsonrpc":"2.0","id":{{root.GetProperty("id").GetRawText()}},"{{replyField}}":{{payload}}}""");
        }

        public void Dispose()
        {
            _responses.Dispose();
            Client.Dispose();
            _requests.Dispose();
        }
    }
}
