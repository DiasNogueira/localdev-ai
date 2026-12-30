#!/usr/bin/env python3
"""Ponto de entrada do LocalDev AI. Veja o README.md.

  celular (Termux):  python3 localdev.py servidor
  PC:                python3 localdev.py config --host IP_DO_CELULAR
                     python3 localdev.py
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from localdev.cli import main

if __name__ == "__main__":
    sys.exit(main())
