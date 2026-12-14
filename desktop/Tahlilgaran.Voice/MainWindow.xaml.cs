using System.ComponentModel;
using System.Windows;
using System.Windows.Input;
using Tahlilgaran.Voice.Core.ViewModels;

namespace Tahlilgaran.Voice;

public partial class MainWindow : Window
{
    private readonly StudioViewModel _viewModel;

    public MainWindow(StudioViewModel viewModel)
    {
        _viewModel = viewModel;
        InitializeComponent();
        DataContext = viewModel;
        viewModel.Connection.PropertyChanged += ConnectionChanged;
        Closed += (_, _) => viewModel.Connection.PropertyChanged -= ConnectionChanged;
        PreviewKeyDown += OnPreviewKeyDown;
    }

    // PasswordBox intentionally has no plain-text binding in the visual tree.
    private void ApiKeyChanged(object sender, RoutedEventArgs arguments)
    {
        if (_viewModel.Connection.ApiKey != ApiKeyBox.Password) _viewModel.Connection.ApiKey = ApiKeyBox.Password;
    }

    private void ConnectionChanged(object? sender, PropertyChangedEventArgs arguments)
    {
        if (arguments.PropertyName == nameof(ConnectionViewModel.ApiKey) && ApiKeyBox.Password != _viewModel.Connection.ApiKey)
            ApiKeyBox.Password = _viewModel.Connection.ApiKey;
    }

    private void OnPreviewKeyDown(object sender, KeyEventArgs arguments)
    {
        if (arguments.Key != Key.F9 || arguments.IsRepeat) return;
        if (_viewModel.IsRecording && _viewModel.StopRecordingCommand.CanExecute(null)) _viewModel.StopRecordingCommand.Execute(null);
        else if (_viewModel.StartRecordingCommand.CanExecute(null)) _viewModel.StartRecordingCommand.Execute(null);
        arguments.Handled = true;
    }
}
