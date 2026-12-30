"""Check final release artifacts without launching the application."""
import sys
from pathlib import Path
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[1]
NOTICES = ("LICENSE", "THIRD_PARTY_NOTICES.txt")
MAC_RESOURCES = "Paradox Localization Translator.app/Contents/Resources/"


def check_notices(artifact: Path) -> None:
    if artifact.suffix == ".zip":
        with ZipFile(artifact) as archive:
            contents = {name: archive.read(MAC_RESOURCES + name) for name in NOTICES}
    else:
        from PyInstaller.archive.readers import CArchiveReader

        archive = CArchiveReader(str(artifact))
        contents = {name: archive.extract(name) for name in NOTICES}

    for name, data in contents.items():
        if not data or data != (ROOT / name).read_bytes():
            raise ValueError(f"{artifact}: empty or incorrect {name}")


if __name__ == "__main__":
    check_notices(Path(sys.argv[1]))
