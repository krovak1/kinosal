"""Vypíše verzi aplikace (pro sestavovací skripty)."""
import os
import re

root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
with open(os.path.join(root, "kinosal", "config.py"), encoding="utf-8") as f:
    print(re.search(r'VERSION = "(.+?)"', f.read()).group(1))
