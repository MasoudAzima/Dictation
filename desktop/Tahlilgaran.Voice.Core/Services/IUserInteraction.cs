namespace Tahlilgaran.Voice.Core.Services;

public interface IUserInteraction
{
    string? ChooseAudioFile();
    Task CopyTextAsync(string text);
}
