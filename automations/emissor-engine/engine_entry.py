"""PyInstaller entrypoint; Rust starts this console-subsystem binary hidden."""
from certidoes_app.hub_engine import main

if __name__ == "__main__":
    raise SystemExit(main())
