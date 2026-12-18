using Avalonia;
using Avalonia.Controls.ApplicationLifetimes;
using Avalonia.Markup.Xaml;
using Epubmaxxing.ViewModels;
using Epubmaxxing.Views;
using Epubmaxxing.Worker;

namespace Epubmaxxing;

public partial class App : Application
{
    public override void Initialize()
    {
        AvaloniaXamlLoader.Load(this);
    }

    public override void OnFrameworkInitializationCompleted()
    {
        if (ApplicationLifetime is IClassicDesktopStyleApplicationLifetime desktop)
        {
            desktop.MainWindow = new MainWindow
            {
                DataContext = new MainViewModel(new WorkerProcess()),
            };
        }

        base.OnFrameworkInitializationCompleted();
    }
}
