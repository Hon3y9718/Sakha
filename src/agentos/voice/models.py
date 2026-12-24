"""The voice models AgentOS may download: pinned sources, sizes, licences and hashes."""

from agentos.voice.setup import ModelEntry

# The download host answers with one redirect to its content host, named here and nowhere else.
WHISPER = ModelEntry(
    host="huggingface.co",
    path="ggerganov/whisper.cpp/resolve/5359861c739e955e79d9a303bcbc70fb988958b1/ggml-base.en.bin",
    size_bytes=147964211,
    license="MIT",
    sha256="a03779c86df3323075f5e796cb2ce5029f00ec8869eee3fdfb897afe36c6d002",
    redirect_host="us.aws.cdn.hf.co",
)

VOSK = ModelEntry(
    host="alphacephei.com",
    path="vosk/models/vosk-model-small-en-us-0.15.zip",
    size_bytes=41205931,
    license="Apache-2.0",
    sha256="30f26242c4eb449f948e42cb302dd7a686cb29a3423a8367f99ff41780942498",
    unpack=True,
)

MODELS = (WHISPER, VOSK)
