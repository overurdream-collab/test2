"""Deterministic source generator. The analytics product must not import this module."""
from __future__ import annotations

from bisect import bisect_right
from collections import Counter
from datetime import date, timedelta
from hashlib import sha256
import json
from pathlib import Path
import random
import time
import resource

START = date(2023, 1, 1)
END = date(2025, 12, 31)
DAYS = (END - START).days + 1
SPLITS = {"development": ("D", 84573), "validation": ("V", 19679647), "holdout": ("H", 238590283)}
PROVIDER_SPECIALTIES = ("hospital", "clinic", "lab", "pharmacy")
SERVICE_GROUPS = ("primary", "chronic", "emergency", "inpatient", "maternity", "lab")
SCENARIOS = (
    "inflated_invoice", "service_fragmentation", "duplicate_claim",
    "repeated_test", "repeated_dispensing", "ceiling_overrun", "tariff_conflict",
    "individual_frequency", "family_frequency", "relationship_concentration",
    "provider_switching", "unit_price_shift", "provider_processing_outlier",
    "insurer_processing_outlier", "missing_document", "contradictory_money",
    "legitimate_high_cost", "legitimate_chronic",
)
CONTROLS = frozenset(("legitimate_high_cost", "legitimate_chronic"))
ROUTINE_BY_TYPE = {
    "hospital": ("emergency", "inpatient", "maternity", "chronic", "lab"),
    "clinic": ("primary", "chronic", "maternity"),
    "lab": ("lab",),
    "pharmacy": ("medication",),
}


def _minor(bp: int, base: int) -> int:
    """Round nonnegative laboratory minor units; fictional tariff contract only."""
    return (base * bp + 5000) // 10000


def _iso(day: int) -> str:
    return (START + timedelta(days=day)).isoformat()


def _write(path: Path, rows) -> str:
    digest = sha256()
    with path.open("xb") as out:
        for row in rows:
            line = (json.dumps(row, sort_keys=True, separators=(",", ":"), allow_nan=False) + "\n").encode()
            digest.update(line)
            out.write(line)
    return digest.hexdigest()


def make_catalogs(split: str) -> dict[str, list[dict]]:
    pfx, seed = SPLITS[split]
    rng = random.Random(seed)
    key = lambda kind, n: f"{pfx}-{kind}-{n:05d}"
    families, people, providers, insurers, contracts, services = [], [], [], [], [], []
    for i in range(1000):
        home_region = f"R{rng.randrange(1, 8)}"
        family_id = key("F", i)
        active_from = rng.choice([0] * 8 + [rng.randrange(1, 730)])
        active_until = rng.choice([DAYS - 1] * 10 + [rng.randrange(max(active_from, 729), DAYS)])
        insurer_id = key("I", i % 3)
        families.append({"family_id": family_id, "region": home_region, "insurer_id": insurer_id})
        for pos in range(5):
            age = (rng.randint(24, 60) if pos < 2 else rng.randint(0, 24))
            chronic = rng.random() < (0.27 if age >= 40 else 0.08)
            people.append({
                "beneficiary_id": key("B", 5 * i + pos), "family_id": family_id,
                "relationship": ("employee", "partner", "child", "child", "child")[pos],
                "age_at_start": age, "region": home_region, "chronic": chronic,
                "enrolled_from": _iso(active_from), "enrolled_to": _iso(active_until),
                "eligible_from_day": active_from, "eligible_to_day": active_until,
                "insurer_id": insurer_id, "tenant_id": key("ORG", 0),
            })
    for i in range(3):
        insurers.append({"insurer_id": key("I", i), "profile": ("commercial", "commercial", "self_funded_administrator")[i]})
    for i in range(50):
        specialty = PROVIDER_SPECIALTIES[i % 4]
        provider_id, contract_id = key("P", i), key("C", i)
        insurer_ids = [key("I", j) for j in range(3) if (i + j) % 7 != 0]
        providers.append({
            "provider_id": provider_id, "specialty": specialty,
            "region": f"R{i % 7 + 1}", "contract_id": contract_id,
            "intake_channels": ["portal", "scan"] if i % 4 else ["portal", "scan", "batch"],
        })
        contracts.append({
            "contract_id": contract_id, "provider_id": provider_id,
            "insurer_ids": insurer_ids, "scope": "fictional_lab_only",
            "versions": [{"year": year, "version_id": f"{contract_id}-{year}",
                          "tariff_bp": rng.randint(9200, 10500) + (year - 2023) * (140 + i % 13 * 13)}
                         for year in (2023, 2024, 2025)],
            "ceiling_minor": 260000 + (i % 10) * 5500,
            "copay_bp": (0, 500, 1000, 2000)[i % 4],
            "preapproval_for": ["inpatient"] if specialty == "hospital" else [],
            "exclusions": [] if i % 5 else ["chronic"],
            "policy_source_id": f"{contract_id}-SYNTHETIC-TERMS",
        })
    for i in range(1000):
        group = SERVICE_GROUPS[i % len(SERVICE_GROUPS)]
        bases = {"primary": 3200, "chronic": 7200, "emergency": 24000,
                 "inpatient": 42000, "maternity": 29000, "lab": 3900}
        services.append({"service_code": key("S", i), "service_category": group, "drug": False,
                         "base_minor": bases[group] + (i % 29) * 110})
    for i in range(2000):
        services.append({"service_code": key("M", i), "service_category": "medication", "drug": True,
                         "base_minor": 950 + (i % 80) * 110})
    finance = []
    for year in range(2023, 2026):
        for month in range(1, 13):
            for i, insurer in enumerate(insurers):
                cohort = sum(
                    x["insurer_id"] == insurer["insurer_id"] and x["enrolled_from"] <= f"{year}-{month:02d}-01" <= x["enrolled_to"]
                    for x in people
                )
                finance.append({
                    "month": f"{year}-{month:02d}", "insurer_id": insurer["insurer_id"],
                    "tenant_id": key("ORG", 0), "currency": "YER", "covered_people_at_month_start": cohort,
                    "paid_premium_minor": (None if i == 2 else cohort * (11000 + (year - 2023) * 1200 + i * 800)),
                    "admin_fee_minor": (cohort * 400 if i == 2 else None),
                    "source_id": f"{pfx}-FIN-{year}-{month:02d}-I{i}",
                })
    return {"families": families, "beneficiaries": people, "providers": providers,
            "insurers": insurers, "contracts": contracts, "catalog": services, "insurance_months": finance}


class Generator:
    """Build case mixes across dates, families, networks and contract versions."""

    def __init__(self, split: str, count: int):
        if split not in SPLITS or not 100 <= count <= 100_000:
            raise ValueError("supported split and 100–100000 claims required")
        self.count = count
        self.split = split
        self.pfx, seed = SPLITS[split]
        self.rng = random.Random(seed + 13)
        self.catalogs = make_catalogs(split)
        self.people = self.catalogs["beneficiaries"]
        self.providers = self.catalogs["providers"]
        self.contracts = {c["provider_id"]: c for c in self.catalogs["contracts"]}
        groups = SERVICE_GROUPS + ("medication",)
        self.services = {g: [s for s in self.catalogs["catalog"] if s["service_category"] == g] for g in groups}
        self.by_group_region = {
            (g, region): [p for p in self.providers if g in ROUTINE_BY_TYPE[p["specialty"]] and p["region"] == region]
            for g in groups for region in {p["region"] for p in self.providers}
        }
        self.by_group = {g: [p for p in self.providers if g in ROUTINE_BY_TYPE[p["specialty"]]] for g in groups}
        for g, r in self.by_group_region:
            if not self.by_group_region[g, r]:
                self.by_group_region[g, r] = self.by_group[g]
        acc = 0
        self.day_weights = []
        for day in range(DAYS):
            d = START + timedelta(days=day)
            acc += 100 + 10 * (d.year - 2023) + (25 if d.month in (1, 2, 11, 12) else 0) + (8 if d.weekday() < 5 else -8)
            self.day_weights.append(acc)

    def _key(self, kind: str, n: int) -> str:
        return f"{self.pfx}-{kind}-{n:08x}"

    def _claim(self, serial: int, *, day=None, member=None, category=None, site=None,
               service=None, legitimate_high=False, document_quality=None):
        r = self.rng
        if day is None:
            day = bisect_right(self.day_weights, r.randrange(self.day_weights[-1]))
        if member is None:
            member = r.choice(self.people)
            while not member["eligible_from_day"] <= day <= member["eligible_to_day"]:
                member = r.choice(self.people)
        age = member["age_at_start"] + (START + timedelta(days=day)).year - START.year
        if category is None:
            seasonal_day = (START + timedelta(days=day)).month in (1, 2, 11, 12)
            weights = [27, 18 if member["chronic"] else 5, 7 + int(seasonal_day) * 2, 3,
                       4 if member["relationship"] == "partner" and 19 <= age <= 44 else 0, 15, 28]
            category = r.choices(SERVICE_GROUPS + ("medication",), weights)[0]
        if site is None:
            sites = self.by_group_region[category, member["region"]] if r.random() < 0.82 else self.by_group[category]
            site = r.choice(sites)
        if service is None:
            service = r.choice(self.services[category])
        contract = self.contracts[site["provider_id"]]
        current = contract["versions"][(START + timedelta(days=day)).year - START.year]
        network = "maternity" if category == "maternity" else (
            "network" if member["insurer_id"] in contract["insurer_ids"] else "primary")
        currency = "USD" if network == "primary" and site["region"] in ("R1", "R4") else "YER"
        base = service["base_minor"] if currency == "YER" else max(1, service["base_minor"] // 28)
        tariff = _minor(current["tariff_bp"], base)
        units = (4 if legitimate_high else r.choices([1, 2, 3, 4], [82, 12, 5, 1])[0]) if category in ("inpatient", "medication") else 1
        billed = units * tariff
        ceiling = contract["ceiling_minor"] if currency == "YER" else contract["ceiling_minor"] // 28
        copay = _minor(contract["copay_bp"], min(ceiling, billed))
        authorization = ("granted" if r.random() < 0.94 else "pending") if category in contract["preapproval_for"] else "not_required"
        excluded = category in contract["exclusions"]
        state = "rejected" if excluded else "pending" if authorization == "pending" or r.random() < 0.02 else "approved"
        allowed = (min(ceiling, billed) - copay if state == "approved" else 0 if state == "rejected" else None)
        document = document_quality or r.choices(["verified", "verified_scan", "incomplete"], [62, 36, 2])[0]
        settlement = "settled" if allowed and r.random() < 0.88 else "outstanding" if allowed else "not_payable"
        paid = allowed if settlement == "settled" else None
        adjustment = int(paid // 8) if paid and r.random() < 0.008 else None
        processing = min(55, 1 + int(r.expovariate(0.12)))
        cohort = "documented_complex" if legitimate_high else ("chronic" if member["chronic"] else "routine")
        diagnosis = {"emergency": "acute", "inpatient": "complex_admission", "maternity": "maternal_episode",
                     "chronic": "longitudinal", "medication": "maintenance" if member["chronic"] else "acute",
                     "lab": "diagnostic", "primary": "routine"}[category]
        return {
            "claim_id": self._key("CLAIM", serial), "tenant_id": member["tenant_id"],
            "source_id": self._key("DOC", serial), "service_date": _iso(day),
            "beneficiary_id": member["beneficiary_id"], "family_id": member["family_id"],
            "insurer_id": member["insurer_id"], "provider_id": site["provider_id"],
            "region": member["region"], "contract_id": contract["contract_id"], "contract_version": current["version_id"],
            "policy_source_id": contract["policy_source_id"], "network_class": network,
            "service_category": category, "service_code": service["service_code"], "diagnosis_group": diagnosis,
            "documented_case_complexity": cohort, "authorization_state": authorization,
            "document_quality": document, "units": units, "currency": currency,
            "unit_tariff_minor": tariff, "ceiling_minor": ceiling, "copay_bp": contract["copay_bp"],
            "billed_minor": billed, "allowed_minor": allowed, "paid_minor": paid, "recovered_minor": adjustment,
            "settlement_state": settlement, "state": state, "appealed": state == "rejected" and r.random() < 0.16,
            "decision_days": processing, "settlement_days": processing + r.randint(5, 35) if paid else None,
        }

    def _episode(self, kind, ids):
        r = self.rng
        # Disjoint dates and entity namespaces per split; holdout concentrates near its own time tail.
        anchor = r.randrange(735 if self.split == "holdout" else 30, DAYS - 65)
        member = r.choice(self.people)
        while not member["eligible_from_day"] <= anchor <= anchor + 45 <= member["eligible_to_day"]:
            member = r.choice(self.people)
        n = len(ids)
        category = {"repeated_test": "lab", "repeated_dispensing": "medication",
                    "service_fragmentation": "inpatient", "legitimate_high_cost": "inpatient",
                    "legitimate_chronic": "medication"}.get(kind, "primary")
        item = r.choice(self.services[category])
        providers = self.by_group[category]
        site = r.choice(providers)
        sibling_offset = 5 * (int(member["beneficiary_id"].split("-")[-1]) // 5)
        site_ring = r.sample(providers, k=min(n, len(providers)))
        rows = []
        implicated = []
        for pos, serial in enumerate(ids):
            day = anchor + (pos * 17 if kind == "legitimate_chronic" else pos)
            if kind in ("service_fragmentation", "duplicate_claim"):
                day = anchor
            actor = self.people[sibling_offset + pos] if kind in ("family_frequency", "relationship_concentration") else member
            episode_site = site_ring[pos % len(site_ring)] if kind == "provider_switching" else site
            row = self._claim(serial, day=day, member=actor, category=category,
                              service=(self.services[category][(self.services[category].index(item) + pos) % len(self.services[category])]
                                       if kind == "service_fragmentation" else item), site=episode_site,
                              legitimate_high=kind == "legitimate_high_cost",
                              document_quality="verified")
            if kind == "inflated_invoice":
                row["billed_minor"] = row["unit_tariff_minor"] * r.randint(5, 10)
            elif kind == "duplicate_claim" and pos:
                row = {**rows[0], "claim_id": row["claim_id"]}
            elif kind == "service_fragmentation" and pos:
                row["source_id"] = rows[0]["source_id"]
            elif kind == "ceiling_overrun":
                row["billed_minor"] = row["ceiling_minor"] + r.randrange(4, 3000)
            elif kind == "tariff_conflict":
                row["unit_tariff_minor"] = _minor(r.randint(14500, 17900), row["unit_tariff_minor"])
                row["billed_minor"] = row["units"] * row["unit_tariff_minor"]
            elif kind == "unit_price_shift" and pos == n - 1:
                row["billed_minor"] = _minor(r.randint(14500, 21900), row["billed_minor"])
            elif kind == "provider_processing_outlier":
                row["decision_days"] = r.randrange(75, 111)
                row["settlement_days"] = row["decision_days"] + 8 if row["paid_minor"] else None
            elif kind == "insurer_processing_outlier":
                row["settlement_days"] = r.randrange(120, 180) if row["paid_minor"] else None
                if not row["paid_minor"]:
                    # Paid status in this scenario, not a general accounting instruction.
                    row.update(state="approved", allowed_minor=row["billed_minor"], paid_minor=row["billed_minor"],
                               recovered_minor=None, settlement_state="settled", settlement_days=r.randrange(120, 180))
            elif kind == "missing_document":
                row["document_quality"] = "missing"
            elif kind == "contradictory_money":
                row.update(paid_minor=row["billed_minor"] * 2, settlement_state="settled")
            rows.append(row)
            if kind not in ("duplicate_claim", "unit_price_shift") or pos == n - 1:
                implicated.append(row["claim_id"])
        return rows, {"case_id": rows[0]["claim_id"], "scenario": kind,
                      "review_expected": kind not in CONTROLS,
                      "anchors": implicated, "context": [row["claim_id"] for row in rows]}

    def build(self):
        r = self.rng
        serials = list(range(self.count))
        r.shuffle(serials)
        observations, truth, cursor = [], [], 0
        per_type = max(1, self.count // (1500 if self.split == "holdout" else 1900))
        for _ in range(per_type):
            for kind in SCENARIOS:
                width = (3 if kind in ("service_fragmentation", "repeated_test", "repeated_dispensing",
                                      "individual_frequency", "family_frequency", "relationship_concentration",
                                      "provider_switching", "unit_price_shift", "legitimate_chronic")
                         else 2 if kind == "duplicate_claim" else 1)
                episode, labels = self._episode(kind, serials[cursor:cursor + width])
                cursor += width
                observations.extend(episode)
                truth.append(labels)
        observations.extend(self._claim(serial) for serial in serials[cursor:])
        # IDs and output order do not distinguish injected observations from routine claims.
        self.rng.shuffle(observations)
        return observations, truth


def generate(output: Path, truth_dir: Path, split: str, count: int) -> dict:
    output, truth_dir = output.resolve(), truth_dir.resolve()
    if output == truth_dir or output in truth_dir.parents or truth_dir in output.parents:
        raise ValueError("observations and label roots must be disjoint")
    if output.exists() or truth_dir.exists():
        raise FileExistsError("always use two fresh output directories")
    started, cpu = time.perf_counter(), time.process_time()
    g = Generator(split, count)
    rows, truth = g.build()
    output.mkdir(parents=True, mode=0o750, exist_ok=False)
    truth_dir.mkdir(parents=True, mode=0o700, exist_ok=False)
    files = {name + ".jsonl": _write(output / (name + ".jsonl"), recs) for name, recs in g.catalogs.items()}
    files["claims.jsonl"] = _write(output / "claims.jsonl", rows)
    truth_hash = _write(truth_dir / "truth.jsonl", truth)
    manifest = {
        "schema": "mcias-pilot-iii-observations-v1", "synthetic": True,
        "split": split, "first_possible_service_date": START.isoformat(), "last_possible_service_date": END.isoformat(),
        "claim_count": len(rows), "catalog_counts": {name: len(recs) for name, recs in g.catalogs.items()},
        "sha256": files, "currencies": sorted({x["currency"] for x in rows}),
    }
    _write(output / "manifest.json", [manifest])
    _write(truth_dir / "manifest.json", [{
        "schema": "mcias-pilot-iii-ground-truth-v1", "split": split, "claim_sha256": files["claims.jsonl"],
        "truth_sha256": truth_hash, "per_scenario_cases": dict(sorted(Counter(x["scenario"] for x in truth).items())),
    }])
    return {"manifest": manifest, "measurement": {
        "elapsed_s": round(time.perf_counter() - started, 4), "cpu_s": round(time.process_time() - cpu, 4),
        "peak_rss_kib_linux": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
        "observation_bytes": sum(p.stat().st_size for p in output.iterdir()),
    }}
