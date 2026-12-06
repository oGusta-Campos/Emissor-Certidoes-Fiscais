"""Empacota o motor validado para inclusão no executável único."""
from pathlib import Path
import sys
from zipfile import ZIP_DEFLATED, ZipFile


def pack_engine(source: Path, output: Path) -> None:
    if not (source / "EmissorEngine.exe").is_file():
        raise ValueError("Executável do motor ausente.")
    output.parent.mkdir(parents=True, exist_ok=True)
    temporary = output.with_suffix(".tmp")
    with ZipFile(temporary, "w", ZIP_DEFLATED, compresslevel=6) as archive:
        for path in sorted(source.rglob("*")):
            relative = path.relative_to(source)
            if (path.is_symlink() or path.suffix.lower() in {".tri7cred", ".sqlite", ".db", ".log"}
                    or path.name.lower() in {"settings.json", "property-api-connection.json"}):
                raise ValueError(f"Arquivo de usuário não permitido no motor: {relative}")
            if path.is_file():
                archive.write(path, relative.as_posix())
    with ZipFile(temporary) as archive:
        if archive.testzip() is not None:
            raise ValueError("O arquivo do motor está incompleto.")
    temporary.replace(output)


if __name__ == "__main__":
    pack_engine(Path(sys.argv[1]), Path(sys.argv[2]))
