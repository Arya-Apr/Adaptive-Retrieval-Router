import os
import tempfile

# Embedded Qdrant locks its storage folder to one process; keep tests off the dev server's folder.
os.environ.setdefault("QDRANT_PATH", tempfile.mkdtemp(prefix="atlas-qdrant-test-"))
