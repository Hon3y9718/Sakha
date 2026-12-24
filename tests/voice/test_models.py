"""The real model list: pinned sources, hashes and the one approved redirect."""

from agentos.voice.models import MODELS, VOSK, WHISPER


def test_voice_12_the_list_is_the_two_pinned_models() -> None:
    assert MODELS == (WHISPER, VOSK)
    assert (WHISPER.host, WHISPER.size_bytes, WHISPER.license) == (
        "huggingface.co",
        147964211,
        "MIT",
    )
    assert WHISPER.path == (
        "ggerganov/whisper.cpp/resolve/5359861c739e955e79d9a303bcbc70fb988958b1/ggml-base.en.bin"
    )
    assert WHISPER.sha256 == "a03779c86df3323075f5e796cb2ce5029f00ec8869eee3fdfb897afe36c6d002"
    assert (VOSK.host, VOSK.path, VOSK.size_bytes, VOSK.license) == (
        "alphacephei.com",
        "vosk/models/vosk-model-small-en-us-0.15.zip",
        41205931,
        "Apache-2.0",
    )
    assert VOSK.sha256 == "30f26242c4eb449f948e42cb302dd7a686cb29a3423a8367f99ff41780942498"


def test_voice_12_only_whisper_may_redirect_and_only_vosk_is_unpacked() -> None:
    assert WHISPER.redirect_host == "us.aws.cdn.hf.co"
    assert VOSK.redirect_host is None
    assert (WHISPER.unpack, VOSK.unpack) == (False, True)


def test_voice_12_the_engines_find_the_files_where_setup_puts_them() -> None:
    assert WHISPER.name == "ggml-base.en.bin"
    assert VOSK.folder == "vosk-model-small-en-us-0.15"
