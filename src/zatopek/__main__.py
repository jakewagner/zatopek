"""Lets Zatopek be started as ``python -m zatopek``, which is how it is started on Windows."""
import sys

from .cli import main

sys.exit(main())
