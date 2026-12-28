"""Shared Windows client and model downloader settings."""
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def load_defaults() -> None:
    """Lightweight .env loader (no extra dependency) checking repo root and client dir."""
    for env_path in (ROOT / ".env", ROOT / "client" / ".env"):
        if not env_path.is_file():
            continue
        try:
            for raw_line in env_path.read_text(encoding="utf-8-sig").splitlines():
                line = raw_line.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                k, v = line.split("=", 1)
                k = k.strip()
                v = v.strip().strip('"').strip("'")
                if k and k not in os.environ:
                    os.environ[k] = v
        except (OSError, UnicodeError):
            continue


def resolve_models_dir() -> Path:
    """Resolve relative paths from the checkout, even when launched from the tray."""
    value = os.environ.get("QWENDIVE_MODELS_DIR") or "client/models"
    return ROOT / Path(value).expanduser()


def choice(name: str, default: str, allowed: tuple[str, ...]) -> str:
    value = (os.environ.get(name) or default).strip().lower()
    if value not in allowed:
        raise ValueError(f"{name}={value!r} must be one of {', '.join(allowed)}")
    return value


load_defaults()
# Language of answers, speech output and on-screen text recognition.
LANG = choice("QWENDIVE_LANG", "zh", ("zh", "ja"))
# Speech recognition may differ from the answer language.
ASR_LANG = choice("QWENDIVE_ASR_LANG", LANG, ("zh", "en", "ja", "ko", "yue", "auto"))
MODELS_DIR = resolve_models_dir()
SENSEVOICE_DIR = MODELS_DIR / "sense-voice-int8"
