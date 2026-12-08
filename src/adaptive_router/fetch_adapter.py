"""Download the published LoRA gate adapter, so the fine-tuned gate runs without retraining.

  python -m adaptive_router.fetch_adapter --repo <user>/atlas-gate-lora                       # from Hugging Face
  python -m adaptive_router.fetch_adapter --url https://.../atlas-gate-lora-v1.zip --sha256 <hash>   # from a release asset

The defaults come from GATE_ADAPTER_REPO / GATE_ADAPTER_URL / GATE_ADAPTER_SHA256. The adapter lands in GATE_ADAPTER_PATH (models/gate-lora), which
is where the API looks (GATE_BACKEND=auto uses it when it exists). The base model (Qwen/Qwen3-0.6B, about 1.2 GB) is downloaded from Hugging Face
by transformers the first time the gate runs. What this refuses: a URL without a checksum, a checksum mismatch, a zip that holds anything but
the three adapter files (no path tricks), a download over 200 MB, and an adapter trained for a different set of experts.
"""
import argparse
import hashlib
import json
import shutil
import tempfile
import urllib.request
import zipfile
from pathlib import Path

from .agents.types import EXPERTS
from .config import settings

REQUIRED = ("adapter_config.json", "adapter_model.safetensors", "gate_config.json")
MAX_BYTES = 200_000_000


class FetchError(Exception):
    """Something to tell the user plainly; never a stack trace."""


def complete(directory: Path) -> bool:
    return all((directory / n).is_file() for n in REQUIRED)


def verify(directory: Path) -> None:
    missing = [n for n in REQUIRED if not (directory / n).is_file()]
    if missing:
        raise FetchError("the adapter is missing: " + ", ".join(missing))
    try:
        cfg = json.loads((directory / "gate_config.json").read_text(encoding="utf-8"))
    except ValueError as exc:
        raise FetchError("gate_config.json is not valid JSON") from exc
    if list(cfg.get("experts", [])) != list(EXPERTS):
        raise FetchError(f"this adapter was trained for experts {cfg.get('experts')}, but Atlas uses {list(EXPERTS)}")


def sha256_of(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _download(url: str, to: Path, allow_file: bool) -> None:
    scheme = url.split(":", 1)[0].lower()
    if scheme != "https" and not (allow_file and scheme == "file"):
        raise FetchError("the adapter URL must be https")
    with urllib.request.urlopen(url, timeout=60) as r, to.open("wb") as out:  # noqa: S310 (scheme checked above)
        size = 0
        while chunk := r.read(1 << 20):
            size += len(chunk)
            if size > MAX_BYTES:
                raise FetchError("the download is larger than 200 MB; refusing it")
            out.write(chunk)


def _unzip(archive: Path, into: Path) -> None:
    with zipfile.ZipFile(archive) as z:
        names = {Path(i.filename).name: i for i in z.infolist() if not i.is_dir()}
        extra = sorted(n for n in names if n not in REQUIRED and n not in ("README.md", "SHA256SUMS"))
        if extra:
            raise FetchError("the zip holds unexpected files: " + ", ".join(extra))
        for info in z.infolist():
            if not info.is_dir() and (".." in Path(info.filename).parts or Path(info.filename).is_absolute()):
                raise FetchError("the zip holds a path that leaves the folder; refusing it")
        for name in REQUIRED:
            if name not in names:
                raise FetchError(f"the zip does not contain {name}")
            if names[name].file_size > MAX_BYTES:
                raise FetchError("a file in the zip is too large")
            with z.open(names[name]) as src, (into / name).open("wb") as dst:
                shutil.copyfileobj(src, dst)


def fetch(dest: str | Path, *, repo: str = "", url: str = "", sha256: str = "", revision: str | None = None, force: bool = False, allow_file: bool = False) -> Path:
    dest = Path(dest)
    if complete(dest) and not force:
        verify(dest)
        return dest
    if not repo and not url:
        raise FetchError("no download location is configured: pass --repo <user>/<name> or --url <https link> --sha256 <hash> "
                         "(or set GATE_ADAPTER_REPO / GATE_ADAPTER_URL / GATE_ADAPTER_SHA256)")
    dest.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=dest.parent) as tmp_name:
        tmp, staged = Path(tmp_name), Path(tmp_name) / "adapter"
        staged.mkdir()
        if repo:
            try:
                from huggingface_hub import snapshot_download
                snapshot_download(repo_id=repo, revision=revision, local_dir=str(staged), allow_patterns=list(REQUIRED))
            except Exception as exc:
                raise FetchError(f"could not download {repo} from Hugging Face ({type(exc).__name__}: {exc})") from exc
        else:
            if not sha256:
                raise FetchError("a URL needs its SHA-256 (--sha256): an unchecked download is never used")
            archive = tmp / "adapter.zip"
            _download(url, archive, allow_file)
            if sha256_of(archive) != sha256.lower():
                raise FetchError("the download's SHA-256 does not match; refusing it")
            try:
                _unzip(archive, staged)
            except zipfile.BadZipFile as exc:
                raise FetchError("the download is not a zip file") from exc
        verify(staged)
        if dest.exists():
            shutil.rmtree(dest)
        staged.replace(dest)
    return dest


def main() -> None:
    ap = argparse.ArgumentParser(description="Download the published Atlas gate LoRA adapter")
    ap.add_argument("--repo", default=settings.gate_adapter_repo)
    ap.add_argument("--url", default=settings.gate_adapter_url)
    ap.add_argument("--sha256", default=settings.gate_adapter_sha256)
    ap.add_argument("--revision", default=None)
    ap.add_argument("--dest", default=settings.gate_adapter_path)
    ap.add_argument("--force", action="store_true", help="replace an adapter that is already there")
    a = ap.parse_args()
    try:
        out = fetch(a.dest, repo=a.repo, url=a.url, sha256=a.sha256, revision=a.revision, force=a.force)
    except FetchError as exc:
        raise SystemExit(f"error: {exc}")
    print(f"adapter ready in {out}. Start the API with GATE_BACKEND=auto (the default) and it will use the fine-tuned gate.")


if __name__ == "__main__":
    main()
