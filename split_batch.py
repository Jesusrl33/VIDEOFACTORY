import json
import re
from pathlib import Path


def slugify(text: str) -> str:
    text = text.lower()
    text = re.sub(r"[áàäâ]", "a", text)
    text = re.sub(r"[éèëê]", "e", text)
    text = re.sub(r"[íìïî]", "i", text)
    text = re.sub(r"[óòöô]", "o", text)
    text = re.sub(r"[úùüû]", "u", text)
    text = re.sub(r"[^a-z0-9]+", "_", text).strip("_")
    return text[:45]


def split_file(batch_file: Path):
    raw = json.loads(batch_file.read_text(encoding="utf-8"))
    if not isinstance(raw, list):
        print(f"Saltado (no es un array): {batch_file}")
        return

    out_dir = Path("input_scripts")
    out_dir.mkdir(parents=True, exist_ok=True)

    for idx, item in enumerate(raw, start=1):
        title_slug = slugify(item.get("title", f"video_{idx}"))
        target = out_dir / f"{idx:02d}_{title_slug}.json"
        target.write_text(json.dumps(item, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"Creado: {target}")


if __name__ == "__main__":
    # Guarda el array de Claude en un archivo temporal, por ejemplo lote_claude.json
    lote = Path("lote_claude.json")
    if lote.exists():
        split_file(lote)
    else:
        print("Guarda primero el array de Claude en 'lote_claude.json' y vuelve a ejecutar.")