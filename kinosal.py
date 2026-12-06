#!/usr/bin/env python3
"""Kinosál – přehrávač filmů a seriálů ze Samba serveru s knihovnou z TMDB."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from kinosal.main import main  # noqa: E402

if __name__ == "__main__":
    main()
