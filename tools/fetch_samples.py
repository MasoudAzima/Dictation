"""Fetch a few public Persian speech samples (FLEURS fa_ir) for smoke tests / WER.

Source: https://huggingface.co/datasets/MohammadGholizadeh/fleurs-farsi
License of the audio: CC-BY-4.0 (FLEURS, Google) - keep ATTRIBUTION.txt alongside.

The audio is read speech, 16 kHz mono, already in the format the API expects.

  python tools/fetch_samples.py --count 6 --out samples
"""
import argparse
import json
import os
import urllib.parse
import urllib.request

DATASET = "MohammadGholizadeh/fleurs-farsi"
ROWS_API = "https://datasets-server.huggingface.co/rows"


def fetch_rows(split, offset, length):
    q = urllib.parse.urlencode(
        {"dataset": DATASET, "config": "default", "split": split,
         "offset": offset, "length": length}
    )
    with urllib.request.urlopen(f"{ROWS_API}?{q}", timeout=60) as r:
        return json.load(r)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--count", type=int, default=6)
    ap.add_argument("--split", default="dev")
    ap.add_argument("--offset", type=int, default=0)
    ap.add_argument("--out", default="samples")
    a = ap.parse_args()

    os.makedirs(a.out, exist_ok=True)
    rows = fetch_rows(a.split, a.offset, a.count)
    manifest = []
    for i, item in enumerate(rows.get("rows", []), start=a.offset):
        row = item["row"]
        audio = row["audio"]
        src = audio[0]["src"] if isinstance(audio, list) else audio["src"]
        name = f"fleurs_fa_{a.split}_{i:05d}.wav"
        path = os.path.join(a.out, name)
        urllib.request.urlretrieve(src, path)
        manifest.append({"file": name, "reference": row.get("transcription", "")})
        print(f"{name}  {os.path.getsize(path) // 1024} KB")

    with open(os.path.join(a.out, "manifest.jsonl"), "w", encoding="utf-8") as f:
        for m in manifest:
            f.write(json.dumps(m, ensure_ascii=False) + "\n")

    attr = os.path.join(a.out, "ATTRIBUTION.txt")
    if not os.path.exists(attr):
        with open(attr, "w", encoding="utf-8") as f:
            f.write(
                "fleurs_fa_*.wav come from the FLEURS fa_ir corpus "
                "(Google), distributed via\n"
                f"https://huggingface.co/datasets/{DATASET}\n"
                "License: CC-BY-4.0. Used here only as a local smoke-test / WER "
                "sample; no patient data.\n"
            )
    print("manifest:", os.path.join(a.out, "manifest.jsonl"))


if __name__ == "__main__":
    main()
