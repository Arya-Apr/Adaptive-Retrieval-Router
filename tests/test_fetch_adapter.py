"""Downloading the published adapter: only checksummed, well-formed adapters are ever installed."""
import hashlib
import json
import zipfile

import pytest

from adaptive_router import fetch_adapter as fa
from adaptive_router.agents.types import EXPERTS

GOOD = {"adapter_config.json": b'{"peft_type": "LORA"}', "adapter_model.safetensors": b"weights",
        "gate_config.json": json.dumps({"base": "Qwen/Qwen3-0.6B", "experts": list(EXPERTS)}).encode()}


def make_zip(path, files=None, extra=None):
    with zipfile.ZipFile(path, "w") as z:
        for name, data in {**(files or GOOD), **(extra or {})}.items():
            z.writestr(name, data)
    return path, hashlib.sha256(path.read_bytes()).hexdigest()


def get(tmp_path, archive, sha, **kw):
    return fa.fetch(tmp_path / "models" / "gate-lora", url=archive.as_uri(), sha256=sha, allow_file=True, **kw)


def test_a_checksummed_zip_installs_and_is_then_left_alone(tmp_path):
    archive, sha = make_zip(tmp_path / "a.zip")
    out = get(tmp_path, archive, sha)
    assert fa.complete(out) and (out / "adapter_model.safetensors").read_bytes() == b"weights"
    (out / "adapter_model.safetensors").write_bytes(b"changed")
    assert get(tmp_path, archive, sha).joinpath("adapter_model.safetensors").read_bytes() == b"changed"  # already there: not replaced
    assert get(tmp_path, archive, sha, force=True).joinpath("adapter_model.safetensors").read_bytes() == b"weights"


def test_a_wrong_checksum_is_refused_and_nothing_is_installed(tmp_path):
    archive, _ = make_zip(tmp_path / "a.zip")
    with pytest.raises(fa.FetchError, match="does not match"):
        get(tmp_path, archive, "0" * 64)
    assert not (tmp_path / "models" / "gate-lora").exists()


def test_a_url_without_a_checksum_is_refused(tmp_path):
    archive, _ = make_zip(tmp_path / "a.zip")
    with pytest.raises(fa.FetchError, match="SHA-256"):
        get(tmp_path, archive, "")


def test_only_https_urls_are_accepted(tmp_path):
    with pytest.raises(fa.FetchError, match="https"):
        fa.fetch(tmp_path / "m", url="http://example.com/a.zip", sha256="0" * 64)
    with pytest.raises(fa.FetchError, match="https"):
        fa.fetch(tmp_path / "m", url=(tmp_path / "a.zip").as_uri(), sha256="0" * 64)  # file:// only when a test opts in


def test_a_zip_with_unexpected_files_is_refused(tmp_path):
    archive, sha = make_zip(tmp_path / "a.zip", extra={"run_me.py": b"print('x')"})
    with pytest.raises(fa.FetchError, match="unexpected files"):
        get(tmp_path, archive, sha)


def test_a_zip_that_escapes_its_folder_is_refused(tmp_path):
    with zipfile.ZipFile(tmp_path / "evil.zip", "w") as z:
        for name, data in GOOD.items():
            z.writestr(name, data)
        z.writestr("../adapter_config.json", b"{}")
    sha = hashlib.sha256((tmp_path / "evil.zip").read_bytes()).hexdigest()
    with pytest.raises(fa.FetchError, match="leaves the folder"):
        get(tmp_path, tmp_path / "evil.zip", sha)
    assert not (tmp_path / "adapter_config.json").exists()


def test_an_incomplete_zip_and_a_non_zip_are_refused(tmp_path):
    archive, sha = make_zip(tmp_path / "a.zip", files={k: v for k, v in GOOD.items() if k != "gate_config.json"})
    with pytest.raises(fa.FetchError, match="does not contain gate_config.json"):
        get(tmp_path, archive, sha)
    junk = tmp_path / "junk.zip"
    junk.write_bytes(b"not a zip")
    with pytest.raises(fa.FetchError, match="not a zip"):
        get(tmp_path, junk, hashlib.sha256(b"not a zip").hexdigest())


def test_an_adapter_trained_for_other_experts_is_refused(tmp_path):
    bad = dict(GOOD, **{"gate_config.json": json.dumps({"experts": ["a", "b"]}).encode()})
    archive, sha = make_zip(tmp_path / "a.zip", files=bad)
    with pytest.raises(fa.FetchError, match="trained for experts"):
        get(tmp_path, archive, sha)


def test_nothing_configured_gives_a_plain_instruction(tmp_path):
    with pytest.raises(fa.FetchError, match="--repo"):
        fa.fetch(tmp_path / "m")


def test_hugging_face_downloads_are_verified_the_same_way(tmp_path, monkeypatch):
    import huggingface_hub

    def fake(repo_id, revision=None, local_dir=None, allow_patterns=None):
        assert repo_id == "someone/atlas-gate-lora" and set(allow_patterns) == set(fa.REQUIRED)
        for name, data in GOOD.items():
            (tmp_path / "x").mkdir(exist_ok=True)
            (__import__("pathlib").Path(local_dir) / name).write_bytes(data)
    monkeypatch.setattr(huggingface_hub, "snapshot_download", fake)
    assert fa.complete(fa.fetch(tmp_path / "m", repo="someone/atlas-gate-lora"))

    def broken(**kw):
        raise OSError("offline")
    monkeypatch.setattr(huggingface_hub, "snapshot_download", lambda **kw: broken())
    with pytest.raises(fa.FetchError, match="could not download"):
        fa.fetch(tmp_path / "n", repo="someone/atlas-gate-lora")
