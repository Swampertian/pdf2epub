using Avalonia;
using System;
using System.Diagnostics;
using System.Threading.Tasks;
using Epubmaxxing.Worker;

namespace Epubmaxxing;

sealed class Program
{
    // Initialization code. Don't use any Avalonia, third-party APIs or any
    // SynchronizationContext-reliant code before AppMain is called: things aren't initialized
    // yet and stuff might break.
    [STAThread]
    public static int Main(string[] args)
    {
        Trace.Listeners.Add(new ConsoleTraceListener(useErrorStream: true));
        return args switch
        {
            ["--check-worker"] => CheckWorkerAsync("cpu").GetAwaiter().GetResult(),
            ["--check-worker", "cpu" or "cuda" or "automatic"] =>
                CheckWorkerAsync(args[1] == "automatic" ? null : args[1]).GetAwaiter().GetResult(),
            _ => BuildAvaloniaApp().StartWithClassicDesktopLifetime(args),
        };
    }

    private static async Task<int> CheckWorkerAsync(string? device)
    {
        try
        {
            await using var worker = new WorkerProcess();
            if (!worker.IsPackaged)
                throw new InvalidOperationException("This check requires an extracted desktop distribution.");
            var (_, info, fallback) = await worker.ConnectAsync(device).ConfigureAwait(false);
            if (!info.Capabilities.Text || !info.Capabilities.Enhance
                || (device is not null && info.Device != device))
                throw new InvalidOperationException(
                    $"Worker reported device '{info.Device}', expected '{device ?? "automatic"}'. {fallback}");
            Console.WriteLine($"Worker {info.WorkerVersion}: protocol {info.ProtocolVersion}, {info.Device}. {fallback}".TrimEnd());
            return 0;
        }
        catch (Exception error)
        {
            Console.Error.WriteLine(error);
            return 1;
        }
    }

    // Avalonia configuration, don't remove; also used by visual designer.
    public static AppBuilder BuildAvaloniaApp()
        => AppBuilder.Configure<App>()
            .UsePlatformDetect()
#if DEBUG
            .WithDeveloperTools()
#endif
            .WithInterFont()
            .LogToTrace();
}
