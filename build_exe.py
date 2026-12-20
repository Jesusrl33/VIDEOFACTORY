"""Empaqueta VIDEOFACTORY como aplicación de escritorio portable para Windows.

Resultado: `dist/VIDEOFACTORY/VIDEOFACTORY.exe` con Python, dependencias y
FFmpeg/ffprobe incluidos (no requiere instalar nada en el PC de destino).

Uso:
    .\\.venv\\Scripts\\python.exe build_exe.py
    .\\.venv\\Scripts\\python.exe build_exe.py --zip     (además crea el .zip)
"""
from __future__ import annotations

import argparse
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path

from help_text import help_plain_text

ROOT = Path(__file__).resolve().parent
APP_NAME = "VIDEOFACTORY"
DIST_ROOT = ROOT / "dist"
DIST_DIR = DIST_ROOT / APP_NAME
BUILD_DIR = ROOT / "build"
WORK_DIR = BUILD_DIR / "pyinstaller"
ICON = ROOT / "assets" / "app_icon.ico"
PROFILES = ROOT / "profiles"
FONTS = ROOT / "assets" / "fonts"
WALLPAPER = ROOT / "assets" / "theme" / "aero_fondo.png"

LEEME_INTRO = """VIDEOFACTORY — Creador de vídeos (portable para Windows)
=========================================================

CÓMO EMPEZAR
1. Descomprime esta carpeta completa (si viene en .zip) en un lugar con permisos
   de escritura, por ejemplo el Escritorio o Documentos. No la ejecutes desde
   dentro del .zip ni la pongas en "Archivos de programa".
2. Haz doble clic en VIDEOFACTORY.exe.
3. Escribe el título y la narración, añade imágenes o GIF y pulsa "Generar vídeo".
4. Dentro de la app, pulsa "Ayuda" (o la tecla F1) para ver la guía completa,
   incluida la configuración de la subida a YouTube.
5. Tus vídeos quedan en la carpeta "output" que está junto a VIDEOFACTORY.exe.
   Los botones "Mis vídeos" y "Carpeta de vídeos" los abren al instante.

QUÉ INCLUYE (no hace falta instalar nada)
- Python y todas las dependencias.
- FFmpeg y ffprobe en la subcarpeta "ffmpeg".
- Perfiles "generico" (voz neutra, por defecto) y "religioso" (opcional).
- Fuente Georgia de Windows para los subtítulos.
- Fuentes D3 Globalism y fondo «Aero» del tema aero incluidos en la app.

CARPETAS QUE CREA A SU LADO
- input_scripts/  -> guiones JSON de cada vídeo (se pueden reutilizar por CLI)
- assets/         -> copia de las imágenes, GIF y música que elijas
- output/         -> vídeos MP4, subtítulos, timeline y metadata de YouTube
- cache/          -> audios TTS ya sintetizados (acelera repeticiones)
- profiles/       -> perfiles de voz y textos de YouTube (editable)

SUBIR A YOUTUBE (OPCIONAL)
- La app puede subir el vídeo a tu canal con la API oficial de YouTube.
- Solo hay que preparar una vez un ID de cliente OAuth de Google (tipo
  "Aplicación de escritorio") y pulsar "Conectar cuenta..." en la app.
- Los pasos detallados están en la Ayuda integrada (tecla F1) y en README.md.
- Los archivos youtube_client_secret.json, .youtube_token.json y .env son
  privados: no los compartas.

PRIVACIDAD
- Todo el proceso ocurre en tu PC. La app solo usa internet para la voz en la
  nube (Edge TTS u otro proveedor que elijas) y para YouTube si lo activas.
"""

LEEME = LEEME_INTRO + "\n" + "=" * 60 + "\n" + help_plain_text()
# Nota: el texto se guarda con acentos; se escribe siempre en UTF-8.


def _find_tool(name: str) -> Path | None:
    local = ROOT / "ffmpeg" / "bin" / f"{name}.exe"
    if local.is_file():
        return local
    found = shutil.which(name)
    return Path(found) if found else None


def _run_pyinstaller() -> None:
    cmd = [
        sys.executable, "-m", "PyInstaller",
        "--noconfirm",
        "--clean",
        "--windowed",
        "--onedir",
        "--name", APP_NAME,
        "--icon", str(ICON),
        "--add-data", f"{PROFILES};profiles",
        "--add-data", f"{ICON};assets",
        "--add-data", f"{FONTS};assets/fonts",
        "--add-data", f"{WALLPAPER};assets/theme",
        "--collect-all", "edge_tts",
        "--distpath", str(DIST_ROOT),
        "--workpath", str(WORK_DIR),
        "--specpath", str(BUILD_DIR),
        str(ROOT / "gui_app.py"),
    ]
    print("Ejecutando PyInstaller…")
    subprocess.run(cmd, cwd=str(ROOT), check=True)


def _copy_ffmpeg() -> None:
    bin_dir = DIST_DIR / "ffmpeg" / "bin"
    bin_dir.mkdir(parents=True, exist_ok=True)
    missing = []
    for name in ("ffmpeg", "ffprobe"):
        src = _find_tool(name)
        if src is None:
            missing.append(name)
            continue
        dst = bin_dir / f"{name}.exe"
        if not dst.is_file() or src.stat().st_size != dst.stat().st_size:
            print(f"Copiando {src.name} -> {dst}")
            shutil.copy2(src, dst)
        print(f"  {name}.exe: {dst.stat().st_size / (1024 * 1024):.1f} MB")
    if missing:
        raise SystemExit(
            "No se encontró en el PATH: " + ", ".join(missing) +
            ". Instálalos o colócalos en ffmpeg\\bin antes de empaquetar."
        )


def _zip_folder(zip_path: Path) -> None:
    print(f"Creando {zip_path.name} (puede tardar un par de minutos)…")
    if zip_path.exists():
        zip_path.unlink()
    with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=3) as zf:
        for path in sorted(DIST_DIR.rglob("*")):
            if path.is_file():
                zf.write(path, Path(APP_NAME) / path.relative_to(DIST_DIR))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Empaqueta VIDEOFACTORY para Windows")
    parser.add_argument("--skip-build", action="store_true", help="No volver a ejecutar PyInstaller")
    parser.add_argument("--zip", action="store_true", help="Crear también el .zip portable")
    parser.add_argument("--no-ffmpeg", action="store_true", help="No copiar FFmpeg/ffprobe")
    args = parser.parse_args(argv)

    if not args.skip_build:
        _run_pyinstaller()
    if not DIST_DIR.is_dir():
        raise SystemExit(f"No existe {DIST_DIR}; ejecuta el empaquetado sin --skip-build")
    if not args.no_ffmpeg:
        _copy_ffmpeg()

    leeme_dst = DIST_DIR / "LEEME.txt"
    leeme_dst.write_text(LEEME, encoding="utf-8")
    # El .env de ejemplo ayuda a configurar claves opcionales.
    env_example = ROOT / ".env.example"
    if env_example.is_file():
        shutil.copy2(env_example, DIST_DIR / ".env.example")

    total = sum(p.stat().st_size for p in DIST_DIR.rglob("*") if p.is_file())
    print(f"App empaquetada en: {DIST_DIR}")
    print(f"Tamaño total: {total / (1024 * 1024):.1f} MB")
    exe = DIST_DIR / f"{APP_NAME}.exe"
    print(f"Ejecutable: {exe}")
    if args.zip:
        _zip_folder(DIST_ROOT / f"{APP_NAME}_portable.zip")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
