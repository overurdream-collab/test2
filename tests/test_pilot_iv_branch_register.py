import csv
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path

spec = spec_from_file_location(
    "branch_register", Path(__file__).resolve().parents[1] / "scripts/build_pilot_iv_branch_register.py"
)
register = module_from_spec(spec)
spec.loader.exec_module(register)


def init(repo):
    repo.mkdir()
    register.git(repo, "init", "-q", "-b", "main")
    register.git(repo, "config", "user.name", "Synthetic")
    register.git(repo, "config", "user.email", "synthetic@example.invalid")


def commit(repo, message):
    register.git(repo, "add", "-A")
    register.git(repo, "commit", "-qm", message)
    return register.git(repo, "rev-parse", "HEAD").strip()


def set_ref(repo, name, sha):
    register.git(repo, "update-ref", f"refs/remotes/origin/{name}", sha)


def read(path):
    with path.open(encoding="utf-8") as fh:
        return list(csv.DictReader(fh, delimiter="\t"))


def test_register_covers_all_remote_variants_and_deleted_history(tmp_path):
    test2, mic, out = (tmp_path / name for name in ("test2", "mic", "out"))
    init(test2)
    init(mic)
    (test2 / "shared.py").write_text("canonical\n")
    base = commit(test2, "anchor")
    set_ref(test2, "main", base)
    register.git(test2, "symbolic-ref", "refs/remotes/origin/HEAD", "refs/remotes/origin/main")
    (test2 / "escaped.py").write_text("historical intermediate\n")
    first = commit(test2, "first")
    (test2 / "escaped.py").unlink()
    (test2 / "shared.py").write_text("branch\n")
    head = commit(test2, "second")
    set_ref(test2, "historical", head)
    (mic / "shared.py").write_text("canonical\n")
    (mic / "net_audit.py").write_text("review only\n")
    set_ref(mic, "laptop", commit(mic, "laptop"))
    register.build(test2, mic, base, out)

    refs = read(out / "PILOT_IV_BRANCH_REFS.tsv")
    assert {(r["repo"], r["branch"]) for r in refs} == {
        ("test2", "main"), ("test2", "historical"), ("MIC_1st", "laptop"),
    }
    files = read(out / "PILOT_IV_FILE_REGISTER.tsv")
    assert {r["decision"] for r in files if r["path"] == "shared.py"} == {
        "موجودة بالفعل", "إعادة تطوير",
    }
    assert next(r for r in files if r["path"] == "net_audit.py")["roadmap"] == "A12/A14"
    history = read(out / "PILOT_IV_HISTORY.tsv")
    assert {(r["commit"], r["change"]) for r in history if r["path"] == "escaped.py"} == {
        (first, "A"), (head, "D"),
    }
