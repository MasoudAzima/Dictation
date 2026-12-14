using Tahlilgaran.Voice.Core.Models;

namespace Tahlilgaran.Voice.Core.Services;

public interface ISettingsStore
{
    Task<ConnectionSettings?> LoadAsync(CancellationToken cancellationToken);
    Task SaveAsync(ConnectionSettings settings, bool rememberKey, CancellationToken cancellationToken);
}
