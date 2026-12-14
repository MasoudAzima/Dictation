"""WER evaluation.
Usage: python evaluate.py refs.txt hyps.txt
Both files: one utterance per line, same order. Use only de-identified test data.
pip install jiwer
"""
import sys, re
import jiwer

def norm(s: str) -> str:
    s = s.replace("ي", "ی").replace("ك", "ک").replace("\u200c", " ")
    s = re.sub(r"[.,!?؟،؛:()\"'«»]", " ", s)
    return re.sub(r"\s+", " ", s).strip().lower()

refs = [norm(l) for l in open(sys.argv[1], encoding="utf-8") if l.strip()]
hyps = [norm(l) for l in open(sys.argv[2], encoding="utf-8") if l.strip()]
assert len(refs) == len(hyps), "line counts differ"
print(f"utterances: {len(refs)}")
print(f"WER: {jiwer.wer(refs, hyps):.3f}")
print(f"CER: {jiwer.cer(refs, hyps):.3f}")
