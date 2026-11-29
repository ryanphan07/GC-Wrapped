"""The pinned encoder of arm (b) (D146) and `make encoder-model`.

Same rules as the llama.cpp models (D90): an exact Hugging Face commit, a sha256 per file checked
before a file gets its name, stored under GCW_MODEL_DIR outside the repo. Downloading sends no chat
data: each request is a plain GET of a public file. Nothing here imports torch.
"""

from pathlib import Path

from gcwrapped.tagging import model

ENCODER_ID = "paraphrase-multilingual-minilm-l12-v2"
REPOSITORY = "sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2"  # Apache-2.0
REVISION = "e8f8c211226b894fcb81acc59f3b34ba3efd5f42"
# Only what loading the encoder and its tokenizer reads; safetensors, so no pickle is loaded.
FILES = {
    "config.json": "6300193cb75e01cf80c96decef7187dfb33094d97cc1490b7ead6ff134476e4e",
    "model.safetensors": "eaa086f0ffee582aeb45b36e34cdd1fe2d6de2bef61f8a559a1bbc9bd955917b",
    "special_tokens_map.json": "378eb3bf733eb16e65792d7e3fda5b8a4631387ca04d2015199c4d4f22ae554d",
    "tokenizer.json": "2c3387be76557bd40970cec13153b3bbf80407865484b209e655e5e4729076b8",
    "tokenizer_config.json": "5036ea374ffedd706e3bef33e2e0d6953cb868ef8a490e76e32ba0faa37a6b9b",
}


class EncoderModelMissingError(Exception):
    """A file of the encoder is not in GCW_MODEL_DIR: run make encoder-model."""


def directory() -> Path:
    return model.model_dir() / f"{ENCODER_ID}-{REVISION[:12]}"


def specs() -> list[model.ModelSpec]:
    base = f"https://huggingface.co/{REPOSITORY}/resolve/{REVISION}"
    return [
        model.ModelSpec(file=name, sha256=digest, url=f"{base}/{name}", enable_thinking=None)
        for name, digest in FILES.items()
    ]


def require_present() -> Path:
    """The model directory, only if every file is there with its pinned checksum."""
    folder = directory()
    for spec in specs():
        path = folder / spec.file
        if not path.is_file():
            raise EncoderModelMissingError
        if model.sha256_of(path) != spec.sha256:
            raise model.ChecksumMismatchError
    return folder


def run_encoder_model() -> int:
    """`make encoder-model`: download what is missing; a rerun changes nothing."""
    try:
        folder = directory()
        downloaded = sum(model.ensure_model(folder, spec) for spec in specs())
    except Exception as exc:  # type name only: OS and URL messages can echo paths
        print(f"encoder-model: failed at model ({type(exc).__name__})")
        return 1
    print(f"model id: {ENCODER_ID}")
    print(f"model revision: {REVISION}")
    print(f"files: {len(FILES)}")
    print(f"files downloaded: {downloaded}")
    print("encoder-model: ok")
    return 0
