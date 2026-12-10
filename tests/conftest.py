import os
import tempfile

os.environ["JOBSIFT_DB"] = os.path.join(tempfile.mkdtemp(), "t.db")
os.environ["OLLAMA_URL"] = "http://127.0.0.1:1"
os.environ.pop("ANTHROPIC_API_KEY", None)
