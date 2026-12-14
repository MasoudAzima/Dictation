using System.Windows;
using Microsoft.Win32;
using Tahlilgaran.Voice.Core.Resources;
using Tahlilgaran.Voice.Core.Services;

namespace Tahlilgaran.Voice.Services;

public sealed class WindowsInteraction : IUserInteraction
{
    public string? ChooseAudioFile()
    {
        var dialog = new OpenFileDialog
        {
            Title = UiText.ChooseFile, Filter = UiText.Get("FileFilter"),
            CheckFileExists = true, Multiselect = false,
        };
        return dialog.ShowDialog(Application.Current.MainWindow) == true ? dialog.FileName : null;
    }

    public async Task CopyTextAsync(string text)
    {
        await Application.Current.Dispatcher.InvokeAsync(() => Clipboard.SetText(text));
    }
}
