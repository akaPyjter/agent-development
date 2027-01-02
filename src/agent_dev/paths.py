"""Locations inside this repository."""

from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[2]
EXAMPLES_DIR = PROJECT_ROOT / "examples"
SKILLS_DIR = Path(__file__).resolve().parent / "skills"  # the plugin with the agents' skills
