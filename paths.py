"""Rutas de datos de VIDEOFACTORY (ejecución normal y app empaquetada)."""
from __future__ import annotations

import os
import shutil
import sys
from pathlib import Path

SEED_FOLDERS = ("profiles", "assets", "input_scripts")


def bundle_dir() -> Path:
    """Carpeta de recursos incluidos en el ejecutable (o la del repo en desarrollo)."""
    if getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS"):
        return Path(sys._MEIPASS).resolve()  # type: ignore[attr-defined]
    return Path(__file__).resolve().parent


def data_dir() -> Path:
    """Carpeta de trabajo del usuario: junto al .exe si está empaquetado; si no, el repo."""
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent


def ensure_user_data() -> Path:
    """Prepara carpetas de trabajo y, en modo empaquetado, copia los datos iniciales."""
    target = data_dir()
    source = bundle_dir()
    if target != source:
        for folder in SEED_FOLDERS:
            src = source / folder
            dst = target / folder
            if src.is_dir() and not dst.exists():
                shutil.copytree(
                    src, dst,
                    ignore=shutil.ignore_patterns("__pycache__", "*.pyc", "*.pyo"),
                )
    for folder in ("input_scripts", "output", "cache"):
        (target / folder).mkdir(parents=True, exist_ok=True)
    return target


def find_ffmpeg_dir() -> Path | None:
    """Busca una carpeta local con ffmpeg y ffprobe (junto al .exe o en el paquete)."""
    candidates: list[Path] = []
    for root in (data_dir(), bundle_dir()):
        candidates.extend((root / "ffmpeg" / "bin", root / "ffmpeg", root / "bin"))
    seen: set[Path] = set()
    for folder in candidates:
        try:
            key = folder.resolve()
        except OSError:
            continue
        if key in seen or not key.is_dir():
            continue
        seen.add(key)
        if shutil.which("ffmpeg", path=str(key)) and shutil.which("ffprobe", path=str(key)):
            return key
    return None


def ensure_ffmpeg_on_path() -> Path | None:
    """Añade al PATH la carpeta local de FFmpeg para que todo el pipeline la use."""
    folder = find_ffmpeg_dir()
    if folder is None:
        return None
    current = os.environ.get("PATH", "")
    parts = [p for p in current.split(os.pathsep) if p]
    if str(folder) not in parts:
        os.environ["PATH"] = str(folder) + os.pathsep + current
    return folder
