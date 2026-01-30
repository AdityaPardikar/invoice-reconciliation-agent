"""
Pytest configuration for invoice reconciliation tests.
"""

import os
import sys
from pathlib import Path

# Add src directory to path
src_dir = Path(__file__).parent.parent / "src"
sys.path.insert(0, str(src_dir))

# Set up environment for testing
os.environ.setdefault("GOOGLE_API_KEY", "test_key_for_unit_tests")
os.environ.setdefault("GEMINI_MODEL", "gemini-2.0-flash")
