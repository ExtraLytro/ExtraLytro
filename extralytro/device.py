"""Pick a torch device across the user's hardware: NVIDIA (CUDA), AMD (DirectML),
or CPU. Lazy torch import so the rest of the package stays torch-free.

Priority for 'auto': CUDA (the Pascal servers, Linux) -> DirectML (the Radeon
9070XT on Windows, needs `pip install torch-directml`) -> CPU.

    from extralytro.device import get_device
    dev = get_device()            # auto
    dev = get_device("cuda")      # force, errors if unavailable
"""
from __future__ import annotations


def get_device(prefer: str = "auto"):
    import torch
    prefer = (prefer or "auto").lower()

    if prefer in ("auto", "cuda") and torch.cuda.is_available():
        return torch.device("cuda")
    if prefer == "cuda":
        raise RuntimeError("CUDA requested but not available (need a CUDA torch "
                           "build + NVIDIA GPU)")

    if prefer in ("auto", "directml"):
        try:
            import torch_directml  # AMD/Windows
            if torch_directml.is_available():
                return torch_directml.device()
        except Exception:
            if prefer == "directml":
                raise RuntimeError("DirectML requested but torch_directml is not "
                                   "installed/available (pip install torch-directml)")

    return torch.device("cpu")


def describe(device=None) -> str:
    """Human-readable line about the selected device (for logging)."""
    import torch
    if device is None:
        device = get_device()
    t = str(getattr(device, "type", device))
    if t == "cuda":
        try:
            i = device.index or 0
            name = torch.cuda.get_device_name(i)
            cap = torch.cuda.get_device_capability(i)
            return f"CUDA: {name} (sm_{cap[0]}{cap[1]})"
        except Exception:
            return "CUDA device"
    if "privateuse" in t or "dml" in t:            # DirectML shows as privateuseone
        return "DirectML (AMD/Windows)"
    return "CPU"
