"""Known AI models only open when their checksum matches; custom ones need an opt-in.
No network, torch or transformers: fakes stand in for them.

    .venv/Scripts/python tests/test_modelfiles.py
"""
import hashlib
import logging
import os
import sys
import tempfile
import types
from contextlib import contextmanager
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from extralytro import modelfiles as M
from extralytro import monodepth, superres

SMALL = monodepth.MODELS["small"]


def _sha(data):
    return hashlib.sha256(data).hexdigest()


def _raises(exc, fn, *a, **kw):
    try:
        fn(*a, **kw)
    except exc as e:
        return e
    raise AssertionError(f"expected {exc.__name__}")


@contextmanager
def _warnings():
    """Collects what the package logs."""
    seen = []
    h = logging.Handler()
    h.emit = lambda r: seen.append(r.getMessage())
    M.log.addHandler(h)
    try:
        yield seen
    finally:
        M.log.removeHandler(h)


@contextmanager
def _fake_ai(root, served=()):
    """Fake torch, transformers and huggingface_hub. `served`: what each download of the
    weights returns, in order. Yields the calls made to them."""
    calls = types.SimpleNamespace(downloads=[], pipelines=[], loads=[])
    served = list(served)

    def hf_hub_download(repo, name, revision=None, force_download=False):
        calls.downloads.append((name, revision, force_download))
        path = os.path.join(root, name)
        with open(path, "wb") as f:
            f.write(b"{}" if name == "config.json" else served.pop(0))
        return path

    def load(src, **kw):
        assert kw["weights_only"] is True
        calls.loads.append(src if isinstance(src, str) else src.read())
        return {"state_dict": {}}

    hub = types.ModuleType("huggingface_hub")
    hub.hf_hub_download = hf_hub_download
    torch = types.ModuleType("torch")
    torch.load = load
    torch.cuda = types.SimpleNamespace(is_available=lambda: False)
    tf = types.ModuleType("transformers")
    tf.pipeline = lambda task, **kw: calls.pipelines.append(kw) or "pipe"
    distg = types.ModuleType("model.SR.DistgSSR")
    distg.get_model = lambda args: mock.MagicMock()
    fakes = {"huggingface_hub": hub, "torch": torch, "transformers": tf,
             "model": types.ModuleType("model"), "model.SR": types.ModuleType("model.SR"),
             "model.SR.DistgSSR": distg}
    known = {SMALL: ("abc123", {"config.json": _sha(b"{}"),
                                "model.safetensors": _sha(b"good")})}
    with mock.patch.dict(sys.modules, fakes), mock.patch.dict(M.HUB, known), \
            mock.patch.object(superres, "_MODELS", root), \
            mock.patch.object(superres, "_net_cache", {}), \
            mock.patch.object(sys, "path", list(sys.path)), \
            mock.patch.dict(M.DISTGSSR, {"DistgSSR_2xSR_5x5.pth.tar": _sha(b"good")}):
        yield calls


def _write(root, name, data):
    path = os.path.join(root, name)
    with open(path, "wb") as f:
        f.write(data)
    return path


def test_known_depth_model_is_checked_and_pinned():
    with tempfile.TemporaryDirectory() as d, _fake_ai(d, [b"good"]) as calls:
        monodepth.DepthAnythingV2()._load()
        assert calls.downloads == [("config.json", "abc123", False),
                                   ("model.safetensors", "abc123", False)]
        [kw] = calls.pipelines
        assert kw["model"] == d and kw["model_kwargs"] == {"use_safetensors": True}


def test_damaged_depth_model_is_downloaded_once_more():
    with tempfile.TemporaryDirectory() as d, _fake_ai(d, [b"damaged", b"good"]) as calls:
        monodepth.DepthAnythingV2()._load()
        assert calls.downloads[-1] == ("model.safetensors", "abc123", True)
        assert len(calls.pipelines) == 1


def test_tampered_depth_model_is_refused():
    # opting in to custom models doesn't switch off the check of a known one
    for allow in (False, True):
        with tempfile.TemporaryDirectory() as d, _fake_ai(d, [b"evil", b"evil"]) as calls:
            est = monodepth.DepthAnythingV2(allow_custom=allow)
            _raises(M.ModelFileError, est._load)
            assert calls.pipelines == [] and len(calls.downloads) == 3


def test_custom_depth_model_needs_opt_in():
    with tempfile.TemporaryDirectory() as d, _fake_ai(d) as calls:
        e = _raises(ValueError, monodepth.DepthAnythingV2("me/my-model")._load)
        assert "allow_custom=True" in str(e) and calls.pipelines == []

        with _warnings() as seen:
            monodepth.DepthAnythingV2("me/my-model", allow_custom=True)._load()
        assert calls.pipelines[0]["model"] == "me/my-model"
        assert any("UNCHECKED" in s and "me/my-model" in s for s in seen)


def test_known_weights_are_checked():
    with tempfile.TemporaryDirectory() as d, _fake_ai(d) as calls:
        _write(d, "DistgSSR_2xSR_5x5.pth.tar", b"good")
        superres._load_net(2, "cpu")
        assert calls.loads == [b"good"]          # the checked bytes, not the path


def test_tampered_weights_are_refused():
    with tempfile.TemporaryDirectory() as d, _fake_ai(d) as calls:
        _write(d, "DistgSSR_2xSR_5x5.pth.tar", b"evil")
        for allow in (False, True):
            _raises(M.ModelFileError, superres._load_net, 2, "cpu", allow_custom=allow)
        assert calls.loads == [] and superres._net_cache == {}


def test_custom_weights_need_opt_in():
    with tempfile.TemporaryDirectory() as d, _fake_ai(d) as calls:
        mine = _write(d, "mine.pth.tar", b"mine")
        _write(d, "DistgSSR_2xSR_5x5.pth.tar", b"good")
        superres._load_net(2, "cpu")             # cached: must not bypass the opt-in
        e = _raises(ValueError, superres._load_net, 2, "cpu", mine)
        assert "allow_custom=True" in str(e) and calls.loads == [b"good"]

        with _warnings() as seen:
            net = superres._load_net(2, "cpu", mine, allow_custom=True)
        assert calls.loads == [b"good", mine]
        assert any("UNCHECKED" in s and mine in s for s in seen)
        assert superres._load_net(2, "cpu") is not net   # known weights stay separate


def test_unpublished_scale_is_explained():
    assert "x3" in str(_raises(ValueError, superres._open_weights, 3))


def test_every_known_model_has_checksums():
    assert set(monodepth.MODELS.values()) == set(M.HUB)
    for revision, files in M.HUB.values():
        assert len(revision) == 40
        assert {"config.json", "model.safetensors"} <= set(files)
        assert all(len(sha) == 64 for sha in files.values())
    for scale in (2, 4):
        assert len(M.DISTGSSR[os.path.basename(superres._weights_path(scale))]) == 64


if __name__ == "__main__":
    fns = [v for k, v in sorted(globals().items()) if k.startswith("test_")]
    for fn in fns:
        fn()
        print("PASS", fn.__name__)
    print("\nall", len(fns), "tests passed")
