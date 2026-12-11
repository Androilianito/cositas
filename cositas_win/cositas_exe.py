"""Punto de entrada para PyInstaller (genera cositas.exe)."""
import sys

from cositas.__main__ import main

if __name__ == "__main__":
    sys.exit(main())
