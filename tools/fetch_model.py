"""Download a faster-whisper model once, into the cache used by the service.

Resumable: re-running continues an interrupted download. Use this on a machine
that has internet, then copy the cache folder to the offline server.

  python tools/fetch_model.py                    # large-v3 into %HF_HOME%
  python tools/fetch_model.py --model medium
  python tools/fetch_model.py --cache D:\\model-cache

NOTE: huggingface_hub >= 2.x downloads large files through the "Xet" backend by
default. On some networks that path stalls forever (0 bytes written), so Xet is
disabled here unless --xet is passed.
"""
import argparse
import os


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--model", default=os.getenv("WHISPER_MODEL", "large-v3"))
    ap.add_argument("--cache", default=None, help="cache dir (default: HF_HOME / HF default)")
    ap.add_argument("--xet", action="store_true", help="allow the Xet transfer backend")
    a = ap.parse_args()

    if a.cache:
        os.environ["HF_HOME"] = a.cache
    if not a.xet:
        os.environ["HF_HUB_DISABLE_XET"] = "1"
    os.environ.setdefault("HF_HUB_DISABLE_SYMLINKS_WARNING", "1")

    from faster_whisper.utils import download_model

    path = download_model(a.model, cache_dir=a.cache)
    print("model ready:", path)


if __name__ == "__main__":
    main()
