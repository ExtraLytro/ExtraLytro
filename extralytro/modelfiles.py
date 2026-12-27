"""Known AI model files: checked against their SHA-256 before anything opens them.

Loading a tampered model can run code on the PC, even with torch's weights_only=True
(CVE-2025-32434 affects torch before 2.6, which torch-directml still needs). So each
known model is tied to one published version and checked every time it is loaded.

Your own models are fine too, but nothing can check them: pass allow_custom=True to
say you trust the file. To move a known model to a newer version, change its revision
and all its checksums here.
"""
from __future__ import annotations

import hashlib
import io
import logging
import os

log = logging.getLogger("extralytro")

# Hugging Face models: repo -> (commit, {file: sha256})
HUB = {
    "depth-anything/Depth-Anything-V2-Small-hf": (
        "5426e4f0f36572d16453bbda7a8389317b1bef99", {
            "config.json": "c56698d3643dde1f83ea2212759e6b31a22b8f827246a36dd007ee8a22b3ff75",
            "preprocessor_config.json":
                "d41175c0d889477ca8fc67191e540faef14baf6275157b3fdecf78469e6bbf84",
            "model.safetensors":
                "3152477ce0d8d6978d76b995120de97cb5b928701fd0f817769f59e249a16b70"}),
    "depth-anything/Depth-Anything-V2-Base-hf": (
        "b1958afc87fb45a9e3746cb387596094de553ed8", {
            "config.json": "1f616484953fbbddcc14da69ab81ef834fd58c11be04fa2f2eecf5696b2f7389",
            "preprocessor_config.json":
                "d41175c0d889477ca8fc67191e540faef14baf6275157b3fdecf78469e6bbf84",
            "model.safetensors":
                "9996d15c334d264cfcc29f4318d7d3789a006ecc444782c2fb82f7eaa1acb8bf"}),
    "depth-anything/Depth-Anything-V2-Large-hf": (
        "7581137eff8d4e94f6e796d3baea0e9fa79b22d2", {
            "config.json": "0ceca59ffa2350fb7c19e4565e2e5d28e2d491ec296ba91ab8c779474f9a7458",
            "preprocessor_config.json":
                "d41175c0d889477ca8fc67191e540faef14baf6275157b3fdecf78469e6bbf84",
            "model.safetensors":
                "4e01e34ed5549b529b70b92d53226bc370f03041977b390d3dde45d47f516cf9"}),
}

# DistgSSR weights from the BasicLFSR v1.0 release: file -> sha256
DISTGSSR = {
    "DistgSSR_2xSR_5x5.pth.tar":
        "1d1b6edc8dee563abffacd6cd82563df5e2e6c28966f71a363b838127e9b935b",
    "DistgSSR_4xSR_5x5.pth.tar":
        "43344b5dd830183cae3cc5938c30aa62c742e568fd11dd831a6bbf048540c352",
}


class ModelFileError(RuntimeError):
    """A known model's file doesn't match its published checksum."""

    def __init__(self, name):
        super().__init__(f"{name} doesn't match the published checksum, so it wasn't "
                         "opened. The file may be damaged or tampered with: download it "
                         "again. If it is your own model, pass it as a custom model with "
                         "allow_custom=True.")


def allow_custom_model(name, allow_custom):
    """Stop unless the caller opted in to a model we have no checksum for, then warn."""
    if not allow_custom:
        raise ValueError(f"{name} isn't a known model, so it can't be checked, and a "
                         "malicious model can run code on this PC. If you trust it, pass "
                         "allow_custom=True (--allow-custom-model in the scripts).")
    log.warning("UNCHECKED custom model: %s. A malicious model can run code on this PC; "
                "only use files you trust, with torch 2.6 or newer.", name)


def read_checked(path, sha256):
    """The file's contents, as an open buffer, if its SHA-256 matches. Load from this
    rather than the path, so the bytes that were checked are the ones used."""
    with open(path, "rb") as f:
        data = f.read()
    if hashlib.sha256(data).hexdigest() != sha256:
        raise ModelFileError(os.path.basename(path))
    return io.BytesIO(data)


def matches(path, sha256) -> bool:
    """True if the file has this SHA-256."""
    with open(path, "rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest() == sha256


def hub_model(repo):
    """Folder with a checked copy of a known Hugging Face model, downloading what's
    missing. A file that doesn't match is downloaded once more, then refused."""
    from huggingface_hub import hf_hub_download
    revision, files = HUB[repo]
    for name, sha in files.items():
        path = hf_hub_download(repo, name, revision=revision)
        if not matches(path, sha):
            log.warning("%s of %s doesn't match its checksum; downloading it again", name, repo)
            path = hf_hub_download(repo, name, revision=revision, force_download=True)
            if not matches(path, sha):
                raise ModelFileError(f"{name} of {repo}")
    return os.path.dirname(path)
