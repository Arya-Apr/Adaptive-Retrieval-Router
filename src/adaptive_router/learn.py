"""Microsoft Learn is now one of three documentation sources (see docs.py). These names are kept so existing imports keep working."""
from .docs import DocsUnavailable as LearnUnavailable  # noqa: F401
from .docs import LearnDocs as Learn  # noqa: F401

ENDPOINT = Learn.endpoint
TOOL = Learn.TOOL
FETCH_TOOL = Learn.FETCH_TOOL
