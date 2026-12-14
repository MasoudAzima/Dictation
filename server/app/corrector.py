"""Server-side term correction (file-driven, hot-reloaded on file change).
Format of terms file: wrong phrase=correct term  ('#' = comment)."""
import os, re, threading


def _norm(s: str) -> str:
    return s.replace("\u064a", "\u06cc").replace("\u0643", "\u06a9")  # Arabic ي/ك -> Persian ی/ک


class TermCorrector:
    def __init__(self, path: str):
        self.path = path
        self._mtime = None
        self._rules = []
        self._lock = threading.Lock()
        self._load()

    def _load(self):
        rules = []
        if os.path.exists(self.path):
            self._mtime = os.path.getmtime(self.path)
            pairs = []
            with open(self.path, encoding="utf-8") as f:
                for line in f:
                    line = line.strip()
                    if not line or line.startswith("#") or "=" not in line:
                        continue
                    a, b = line.split("=", 1)
                    a = _norm(a.strip())
                    if a:
                        pairs.append((a, b.strip()))
            pairs.sort(key=lambda p: len(p[0]), reverse=True)  # longer phrases first
            for a, b in pairs:
                pattern = re.escape(a).replace(r"\ ", r"[\s\u200c]+")  # space == ZWNJ
                rules.append((re.compile(r"(?<!\w)" + pattern + r"(?!\w)", re.IGNORECASE), b))
        self._rules = rules

    def _maybe_reload(self):
        try:
            m = os.path.getmtime(self.path) if os.path.exists(self.path) else None
        except OSError:
            return
        if m != self._mtime:
            with self._lock:
                self._load()

    def apply(self, text: str) -> str:
        self._maybe_reload()
        text = _norm(text)
        for rx, to in self._rules:
            text = rx.sub(lambda _m, t=to: t, text)
        return text
