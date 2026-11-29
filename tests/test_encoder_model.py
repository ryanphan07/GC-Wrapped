"""The pinned encoder files (D146): no torch needed."""

from pathlib import Path

import pytest

from gcwrapped.classifier import encoder_model
from gcwrapped.tagging import model


def test_every_file_comes_from_the_pinned_revision_with_its_own_checksum() -> None:
    specs = encoder_model.specs()
    assert {s.file for s in specs} == set(encoder_model.FILES)
    for spec in specs:
        assert spec.url == (
            f"https://huggingface.co/{encoder_model.REPOSITORY}/resolve/"
            f"{encoder_model.REVISION}/{spec.file}"
        )
        assert len(spec.sha256) == 64 and int(spec.sha256, 16) >= 0
    assert len(encoder_model.REVISION) == 40
    assert "model.safetensors" in encoder_model.FILES  # weights that cannot run code
    assert not any(name.endswith((".bin", ".pt", ".py")) for name in encoder_model.FILES)


def test_the_model_must_be_present_with_its_checksums(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("GCW_MODEL_DIR", str(tmp_path))
    with pytest.raises(encoder_model.EncoderModelMissingError):
        encoder_model.require_present()
    folder = encoder_model.directory()
    assert folder.parent == tmp_path and encoder_model.REVISION[:12] in folder.name
    folder.mkdir()
    for name in encoder_model.FILES:
        (folder / name).write_bytes(b"not the pinned file")
    with pytest.raises(model.ChecksumMismatchError):
        encoder_model.require_present()


def test_encoder_model_downloads_what_is_missing_and_prints_fixed_lines(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("GCW_MODEL_DIR", str(tmp_path))
    fetched: list[str] = []

    def ensure(directory: Path, spec: model.ModelSpec) -> bool:
        fetched.append(spec.file)
        return spec.file == "config.json"

    monkeypatch.setattr(model, "ensure_model", ensure)  # the network is the boundary
    assert encoder_model.run_encoder_model() == 0
    lines = capsys.readouterr().out.splitlines()
    assert sorted(fetched) == sorted(encoder_model.FILES)
    assert lines[-3:] == ["files: 5", "files downloaded: 1", "encoder-model: ok"]


def test_a_failed_download_names_the_exception_type_only(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("GCW_MODEL_DIR", str(tmp_path))

    def ensure(directory: Path, spec: model.ModelSpec) -> bool:
        raise OSError(f"cannot write {directory}")

    monkeypatch.setattr(model, "ensure_model", ensure)
    assert encoder_model.run_encoder_model() == 1
    assert capsys.readouterr().out == "encoder-model: failed at model (OSError)\n"
