using System;
using System.IO;
using System.Threading;
using System.Threading.Tasks;
using Newtonsoft.Json.Serialization;
using StreamJsonRpc;

namespace Epubmaxxing.Worker;

public sealed class WorkerClient : IDisposable
{
    private readonly JsonRpc _rpc;

    public WorkerClient(Stream toWorker, Stream fromWorker)
    {
        var formatter = new JsonMessageFormatter();
        formatter.JsonSerializer.ContractResolver = new CamelCasePropertyNamesContractResolver();
        _rpc = new JsonRpc(new NewLineDelimitedMessageHandler(toWorker, fromWorker, formatter));
        _rpc.AddLocalRpcTarget(new Notifications(this));
    }

    public event Action<JobStarted>? JobStarted;
    public event Action<JobProgress>? JobProgress;
    public event Action<JobFinished>? JobFinished;
    public event Action<JobFailed>? JobFailed;
    public event Action<JobCancelled>? JobCancelled;
    public event Action<WorkerLog>? Log;

    public Task Completion => _rpc.Completion;

    public void StartListening() => _rpc.StartListening();

    public Task<WorkerInfo> InitializeAsync(CancellationToken cancellationToken = default) =>
        _rpc.InvokeWithParameterObjectAsync<WorkerInfo>("initialize", null, cancellationToken);

    public Task<ConvertReply> ConvertAsync(ConvertRequest request, CancellationToken cancellationToken = default) =>
        _rpc.InvokeWithParameterObjectAsync<ConvertReply>("convert", request, cancellationToken);

    public Task<CancelReply> CancelAsync(CancelRequest request, CancellationToken cancellationToken = default) =>
        _rpc.InvokeWithParameterObjectAsync<CancelReply>("cancel", request, cancellationToken);

    public Task ShutdownAsync(CancellationToken cancellationToken = default) =>
        _rpc.InvokeWithParameterObjectAsync("shutdown", null, cancellationToken);

    public void Dispose() => _rpc.Dispose();

    private sealed class Notifications(WorkerClient client)
    {
        [JsonRpcMethod("job/started", UseSingleObjectParameterDeserialization = true)]
        public void Started(JobStarted notification) => client.JobStarted?.Invoke(notification);

        [JsonRpcMethod("job/progress", UseSingleObjectParameterDeserialization = true)]
        public void Progress(JobProgress notification) => client.JobProgress?.Invoke(notification);

        [JsonRpcMethod("job/finished", UseSingleObjectParameterDeserialization = true)]
        public void Finished(JobFinished notification) => client.JobFinished?.Invoke(notification);

        [JsonRpcMethod("job/failed", UseSingleObjectParameterDeserialization = true)]
        public void Failed(JobFailed notification) => client.JobFailed?.Invoke(notification);

        [JsonRpcMethod("job/cancelled", UseSingleObjectParameterDeserialization = true)]
        public void Cancelled(JobCancelled notification) => client.JobCancelled?.Invoke(notification);

        [JsonRpcMethod("log", UseSingleObjectParameterDeserialization = true)]
        public void Log(WorkerLog notification) => client.Log?.Invoke(notification);
    }
}
