"""Ground truth about the *installed* Azure SDK, independent of the search index."""
import inspect
from importlib import import_module

from ..catalog import PACKAGES


def inspect_symbol(symbol: str) -> dict:
    """Resolve 'Class' or 'Class.method' against the installed azure.identity / azure.storage.blob packages."""
    head, _, method = symbol.strip().partition(".")
    for namespace in PACKAGES:
        cls = getattr(import_module(namespace), head, None)
        if cls is None:
            continue
        target = getattr(cls, method, None) if method else cls
        if target is None:
            return {"symbol": symbol, "exists": False, "reason": f"{head} exists in {namespace} but has no member {method!r}"}
        try:
            signature = str(inspect.signature(target))
        except (TypeError, ValueError):
            signature = "(...)"
        doc = inspect.getdoc(target) or ""
        return {"symbol": symbol, "exists": True, "module": namespace, "signature": signature,
                "kind": "class" if inspect.isclass(target) else "function",
                "deprecated": "deprecated" in doc[:240].lower()}
    return {"symbol": symbol, "exists": False, "reason": "no such class in the installed packages"}


def describe(info: dict) -> str:
    if not info["exists"]:
        return f"NOT FOUND: {info['symbol']} ({info['reason']})"
    flag = " DEPRECATED" if info["deprecated"] else ""
    return f"VERIFIED: {info['symbol']}{info['signature']} in {info['module']} ({info['kind']}){flag}"
