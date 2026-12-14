using System.Buffers.Binary;
using Tahlilgaran.Voice.Core.Models;
using Tahlilgaran.Voice.Core.Services;
using Xunit;

namespace Tahlilgaran.Voice.Tests;

public sealed class AudioTests
{
    [Fact]
    public void ProducesSixteenKilohertzMonoSixteenBitWavWithoutADiskFile()
    {
        var pcm = new byte[32000];
        pcm[0] = 42;
        var wav = PcmWaveEncoder.Encode(pcm);
        Assert.Equal("RIFF", System.Text.Encoding.ASCII.GetString(wav, 0, 4));
        Assert.Equal(16000, BinaryPrimitives.ReadInt32LittleEndian(wav.AsSpan(24)));
        Assert.Equal(1, BinaryPrimitives.ReadInt16LittleEndian(wav.AsSpan(22)));
        Assert.Equal(16, BinaryPrimitives.ReadInt16LittleEndian(wav.AsSpan(34)));
        Assert.Equal(32000, BinaryPrimitives.ReadInt32LittleEndian(wav.AsSpan(40)));
        Assert.Equal(pcm, wav.AsSpan(44).ToArray());
    }

    [Fact]
    public void ReleasingAClipClearsItsAudioBuffer()
    {
        var bytes = new byte[] { 10, 20, 30 };
        var clip = new AudioClip(bytes, "audio/wav");
        clip.Dispose();
        Assert.All(bytes, value => Assert.Equal(0, value));
        Assert.Throws<ObjectDisposedException>(clip.Validate);
    }

    [Fact]
    public void RejectsEmptyOrOversizedClips()
    {
        using var empty = new AudioClip([], "audio/wav");
        Assert.Equal("EmptyAudio", Assert.Throws<VoiceClientException>(empty.Validate).Code);
        using var oversized = new AudioClip(new byte[AudioClip.MaxBytes + 1], "audio/wav");
        Assert.Equal("payload_too_large", Assert.Throws<VoiceClientException>(oversized.Validate).Code);
    }
}
