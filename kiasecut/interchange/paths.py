"""Media paths in the 交換專案 formats: file:// URLs and plain paths, relative ones read against the file's folder."""
import os
import re
from urllib.parse import quote, unquote, urlparse

WINDOWS = re.compile(r"^/?[A-Za-z]:[/\\]")


def to_url(path):
    """file:// URL of a path (absolute; a Windows path keeps its drive: file:///C:/...)."""
    path = os.path.abspath(path).replace("\\", "/") if not WINDOWS.match(path) else path.replace("\\", "/")
    if not path.startswith("/"):
        path = "/" + path
    return "file://" + quote(path, safe="/:")


def from_url(url, base=""):
    """A path from a file:// URL or a path as a format wrote it; relative ones against base (the file's folder)."""
    url = (url or "").strip()
    if not url:
        return ""
    if url.lower().startswith("file:"):
        u = urlparse(url)
        path = unquote(u.path)
        if u.netloc and u.netloc not in ("localhost",):      # (file://server/share/x: a network path)
            path = "//" + u.netloc + path
        if WINDOWS.match(path):
            path = path.lstrip("/")
        return path if os.sep == "/" or not WINDOWS.match(path) else path.replace("/", "\\")
    path = url.replace("\\", "/") if os.sep == "/" else url
    if not os.path.isabs(path) and not WINDOWS.match(path) and base:
        path = os.path.normpath(os.path.join(base, path))
    return path


def stem(path):
    return os.path.splitext(os.path.basename(path or ""))[0]
