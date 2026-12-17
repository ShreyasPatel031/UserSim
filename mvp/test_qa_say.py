"""The QA phone's "say" action: speech goes into the microphone through LambdaTest audio injection."""
import base64
import io
import struct
import wave
from unittest import mock

from mvp.device import ios_lambdatest as lt


def _fake_tts(secs: float = 1.0) -> bytes:
    pcm = b"\x01\x00" * int(16000 * secs)
    head = b"RIFF" + struct.pack("<I", 36 + len(pcm)) + b"WAVEfmt " + struct.pack("<IHHIIHH", 16, 1, 1, 16000, 32000, 2, 16) \
        + b"data" + struct.pack("<I", len(pcm))
    return head + pcm


def test_speech_wav_adds_half_second_of_silence():
    resp = mock.Mock(json=lambda: {"audioContent": base64.b64encode(_fake_tts(1.0)).decode()}, raise_for_status=lambda: None)
    with mock.patch("google.auth.default", return_value=(object(), "p")), \
            mock.patch("google.auth.transport.requests.AuthorizedSession") as sess:
        sess.return_value.post.return_value = resp
        w = lt.speech_wav("hello")
    f = wave.open(io.BytesIO(w))
    assert (f.getframerate(), f.getnchannels()) == (16000, 1)
    assert abs(f.getnframes() / 16000 - 1.5) < 0.01


def test_say_injects_taps_then_plays():
    dev = lt.LTDevice.__new__(lt.LTDevice)
    dev.audio, dev.d = True, mock.Mock()
    calls = []
    dev.d.execute_script.side_effect = lambda s, *a: calls.append(s)
    with mock.patch.object(lt, "speech_wav", return_value=_fake_tts(0.1)), \
            mock.patch.object(lt, "upload_audio", return_value="lt://MEDIA1"), \
            mock.patch("mvp.device.ios_browserstack.IOSDevice.act", side_effect=lambda a: calls.append(a["action"])), \
            mock.patch.object(lt.time, "sleep"):
        out = dev.act({"action": "say", "text": "two beers", "x": 10, "y": 20})
    assert out.startswith("ok: spoke")
    assert calls == ["lambda-audio-injection=lt://MEDIA1", "tap", "lambda-audio-start"]


def test_say_without_audio_injection_explains():
    dev = lt.LTDevice.__new__(lt.LTDevice)
    dev.audio = False
    assert "audio injection is not enabled" in dev.act({"action": "say", "text": "x"})
