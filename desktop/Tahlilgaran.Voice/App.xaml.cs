using System.IO;
using System.Net;
using System.Net.Http;
using System.Windows;
using System.Windows.Threading;
using Microsoft.Extensions.DependencyInjection;
using Microsoft.Extensions.Logging;
using Tahlilgaran.Voice.Core.Resources;
using Tahlilgaran.Voice.Core.Services;
using Tahlilgaran.Voice.Core.ViewModels;
using Tahlilgaran.Voice.Services;

namespace Tahlilgaran.Voice;

public partial class App : Application
{
    private ServiceProvider? _services;

    protected override async void OnStartup(StartupEventArgs arguments)
    {
        base.OnStartup(arguments);
        DispatcherUnhandledException += HandleDispatcherException;
        TaskScheduler.UnobservedTaskException += (_, eventArgs) => eventArgs.SetObserved();
        var services = new ServiceCollection();
        services.AddLogging(builder => builder.ClearProviders());
        services.AddHttpClient(TranscriptionClient.ClientName, client =>
        {
            client.Timeout = Timeout.InfiniteTimeSpan;
            client.MaxResponseContentBufferSize = 1024 * 1024;
        }).ConfigurePrimaryHttpMessageHandler(() => new SocketsHttpHandler
        {
            AllowAutoRedirect = false, AutomaticDecompression = DecompressionMethods.GZip | DecompressionMethods.Deflate,
            PooledConnectionLifetime = TimeSpan.FromMinutes(5),
        });
        services.AddSingleton<ITranscriptionClient, TranscriptionClient>();
        services.AddSingleton<IAudioRecorder, MicrophoneRecorder>();
        services.AddSingleton<IAudioFileReader, AudioFileReader>();
        services.AddSingleton<IUserInteraction, WindowsInteraction>();
        var settingsDirectory = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData), "TahlilgaranVoice");
        services.AddSingleton<ISettingsStore>(new ProtectedSettingsStore(settingsDirectory));
        services.AddSingleton<ConnectionViewModel>();
        services.AddSingleton<StudioViewModel>();
        services.AddSingleton<MainWindow>();
        _services = services.BuildServiceProvider();
        var viewModel = _services.GetRequiredService<StudioViewModel>();
        MainWindow = _services.GetRequiredService<MainWindow>();
        MainWindow.Show();
        await viewModel.InitializeAsync(CancellationToken.None);
    }

    private void HandleDispatcherException(object sender, DispatcherUnhandledExceptionEventArgs arguments)
    {
        arguments.Handled = true;
        if (MainWindow?.DataContext is StudioViewModel viewModel)
        {
            viewModel.HasError = true;
            viewModel.Status = UiText.Get("UnexpectedError");
        }
        else { MessageBox.Show(UiText.Get("UnexpectedError"), UiText.AppTitle); Shutdown(1); }
    }

    protected override void OnExit(ExitEventArgs arguments)
    {
        _services?.Dispose();
        base.OnExit(arguments);
    }
}
