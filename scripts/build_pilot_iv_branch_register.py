"""Inventory reachable remote branch tips and unintegrated commits without opening blobs."""
import argparse
import csv
from pathlib import Path
import re
import subprocess
from collections import defaultdict


def git(repo, *args):
    return subprocess.check_output(["git", "-C", str(repo), *args]).decode("utf-8")


def tree(repo, ref):
    for row in git(repo, "ls-tree", "-r", "-z", ref).split("\0"):
        if not row:
            continue
        meta, path = row.split("\t", 1)
        mode, kind, oid = meta.split()
        yield path, mode, kind, oid


def refs(repo):
    for line in git(repo, "for-each-ref", "--format=%(refname)%09%(objectname)%09%(objecttype)%09%(symref)",
                    "refs/remotes/origin").splitlines():
        name, sha, kind, symref = line.split("\t")
        if not symref and kind == "commit":
            yield name.removeprefix("refs/remotes/origin/"), sha


# First matching rule wins. Decisions apply to the old file/version, not to a whole branch.
RULES = [
    (r"^alembic/versions/", "F01", "غير متوافقة", "لا تنقل أرقام الترحيلات أو المخطط القديم؛ التصميم على رأس test2 فقط."),
    (r"^alembic/env\.py$", "F01", "إعادة تطوير", "اعزل حارس هدف الترحيل عن الشجرة القديمة واختبر العمليات المتوافقة."),
    (r"(^|/)LICENSE|THIRD_PARTY_NOTICES", "C03", "محجوبة بانتظار اعتماد", "حدود الرخصة للأصل والملحقات لا تنتقل مع الكود؛ راجع الحقوق ومسار التوزيع."),
    (r"contract_(harness|ai|evidence)|contract-intelligence|harness2", "A15", "محجوبة بانتظار اعتماد", "لا تعتمد استخراج القواعد أو تنشّط العقود قبل نتائج القبول والمراجعة."),
    (r"net_audit|phase1_rules|claim_reference|invoice", "A12/A14", "إعادة تطوير", "استفد من إثبات المصدر؛ NET وتعديل المبالغ محجوبان بلا سياسة موقعة."),
    (r"executive[_-]kpi|dashboard|result_service|result_routes", "A31–A37", "إعادة تطوير", "انقل تجربة العرض فقط بعد مطابقة G7 وصلاحيات G8، لا مجاميع من النتائج الأولية."),
    (r"beneficiar|famil[yies]|provider|insur|institution_workspace|registry", "F03/A33/A34", "إعادة تطوير", "كيانات مؤرخة، فصل المؤسسة، وعدم استخدامها في نتائج الصرف تلقائياً."),
    (r"rbac|permission|access_routes|group_lifecycle|user_lifecycle|denial|audit_writer", "F02/A16", "إعادة تطوير", "نقل انتقائي بعد اختبار عزل المؤسسة وتدقيق التفويض ودون توسيع أدوار قائمة."),
    (r"governance_g6|transaction_lock|reaudit", "A14/A16", "إعادة تطوير", "أغلق تزامن الإنشاء على G6 الموجود مع الحفاظ على سجل المراجعة."),
    (r"laptop|windows|offline|release|preflight_g9|restore", "C01/C02", "إعادة تطوير", "استخدم مساراً ذا إصدارات مثبتة دون تنزيل أو مشاركة حجوم البيانات."),
    (r"batch|normaliz|ingest|map(ping)?_and|preflight|tariff_import|triage", "F03/F04/A11", "إعادة تطوير", "قيّم المحاذاة وأخطاء الصفوف دون إسقاط الأصل أو افتراض عملة أو صيغة تاريخ."),
    (r"document_reader|ocr|mdia|paddle", "F04", "محجوبة بانتظار اعتماد", "احتفظ بـMDIA المستقل؛ لا تستبدله بمسار تجريبي ولا تتجاوز بوابة 300."),
    (r"^docs/(screenshots|evidence)/|(^|/)HANDOFF|^\.github/workflows/", "E0/E4", "متقادمة", "دليل أو مسار تاريخي ليس جزءاً من الحزمة النشطة؛ استخرج قيود الاختبار دون استبدال CI الحالي."),
    (r"^tests/", "E0", "إعادة تطوير", "استعد الانحدار المفيد مع عقد test2 الحالي؛ تكرار نفس الاختبار لا يثبت وظيفة جديدة."),
    (r"^docs/|\.md$", "E0", "إعادة تطوير", "مرجع تاريخي مدقق عند تطبيق الفجوة؛ لا يحل محل الخطة أو حالة المشروع الحالية."),
]


def decision(path, blob, current):
    if current.get(path) == blob:
        return "E0", "موجودة بالفعل", "النسخة مطابقة في نفس المسار والوضع في المرجع."
    for expr, scope, verdict, reason in RULES:
        if re.search(expr, path, flags=re.I):
            return scope, verdict, reason
    return "E0", "إعادة تطوير", "قارن سلوك النسخة التاريخية بمرجع test2؛ لا تنقل الملف كاملاً قبل إثبات فرق مطلوب."


def write(out, header, rows):
    with out.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.writer(fh, delimiter="\t", lineterminator="\n")
        writer.writerow(header)
        writer.writerows(rows)


def build(test2, mic, baseline, out):
    out.mkdir(parents=True, exist_ok=True)
    baseline = git(test2, "rev-parse", "--verify", baseline + "^{commit}").strip()
    current = {p: (m, k, h) for p, m, k, h in tree(test2, baseline)}
    occurrences = defaultdict(set)
    branches = []
    histories = defaultdict(set)
    for name, repo in (("test2", test2), ("MIC_1st", mic)):
        for ref, sha in refs(repo):
            entries = list(tree(repo, sha))
            label = f"{name}:{ref}"
            for row in entries:
                occurrences[row].add(label)
            only = git(repo, "rev-list", sha, "--not", baseline).splitlines() if name == "test2" else []
            for commit in only:
                histories[commit].add(label)
            branches.append((name, ref, sha, git(repo, "rev-parse", sha + "^{tree}").strip(),
                             len(entries), len(only) if name == "test2" else "n/a"))
    paths = [(p, m, k, h, *decision(p, (m, k, h), current), ";".join(sorted(occurrences[p, m, k, h])))
             for p, m, k, h in sorted(occurrences)]
    commits = []
    for sha, sources in sorted(histories.items()):
        subject = git(test2, "show", "-s", "--format=%s", sha).rstrip()
        # First-parent delta records file additions/changes/removals, even if no tip contains them.
        files = git(test2, "diff-tree", "--root", "-m", "-r", "--no-commit-id", "--name-status", "--no-renames",
                    "--first-parent", sha).splitlines()
        for line in sorted(set(files)):
            status, sep, path = line.partition("\t")
            if not sep:
                raise ValueError(f"unexpected diff-tree output: {status}")
            # Mark removed/modified historical versions by policy family, not as current copies.
            area, verdict, reason = decision(path, None if path in current else ("", "", ""), current)
            commits.append((sha, subject, status, path, area, verdict, reason, ";".join(sorted(sources))))
    write(out / "PILOT_IV_BRANCH_REFS.tsv", ("repo", "branch", "commit", "tree", "paths", "test2_only_commits"),
          sorted(branches))
    write(out / "PILOT_IV_FILE_REGISTER.tsv", ("path", "mode", "kind", "object", "roadmap", "decision", "reason", "branches"),
          paths)
    write(out / "PILOT_IV_HISTORY.tsv", ("commit", "subject", "change", "path", "roadmap", "decision", "reason", "branches"),
          commits)
    print(f"baseline={baseline} branches={len(branches)} versions={len(paths)} "
          f"test2_only_commits={len(histories)} change_rows={len(commits)}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--test2", type=Path, default=Path("."))
    parser.add_argument("--mic", type=Path, required=True)
    parser.add_argument("--baseline", required=True)
    parser.add_argument("--out", required=True, type=Path)
    args = parser.parse_args()
    build(args.test2, args.mic, args.baseline, args.out)
