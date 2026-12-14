import os, sys, tempfile
_tmp = tempfile.mkdtemp()
os.environ["DB_PATH"] = os.path.join(_tmp, "t.db")
os.environ["PRELOAD_MODEL"] = "0"
os.environ["MAX_UPLOAD_MB"] = "1"
os.environ["DEFAULT_RATE_PER_MIN"] = "1000"
_terms = os.path.join(_tmp, "terms.txt")
open(_terms, "w", encoding="utf-8").write("آموکسی سیلین=Amoxicillin\n")
os.environ["TERMS_FILE"] = _terms
sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))
