import hashlib
import json
import shutil
import sys
import tempfile
import zipfile
from pathlib import Path

project = Path(__file__).resolve().parent
source = Path(sys.argv[1])
resources = project / "JU109 Studio.app/Contents/Resources"
groups = json.loads((project / "bibliotecas.json").read_text(encoding="utf8"))
for group in groups:
    with tempfile.TemporaryFile() as archive:
        for name, expected in group:
            path = source / name
            if not path.is_file():
                sys.exit(f"Falta {path}")
            with path.open("rb") as part:
                if hashlib.file_digest(part, "sha256").hexdigest() != expected:
                    sys.exit(f"Descarga incompleta: {name}")
                part.seek(0)
                shutil.copyfileobj(part, archive)
        with zipfile.ZipFile(archive) as sounds:
            sounds.extractall(resources)
print("Bibliotecas instaladas.")
