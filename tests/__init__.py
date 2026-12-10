"""Every test runs against the made-up site in tests/audit.test.toml, never a real one."""
import os
from pathlib import Path

os.environ["SEO_AUDIT_CONFIG"] = str(Path(__file__).with_name("audit.test.toml"))
