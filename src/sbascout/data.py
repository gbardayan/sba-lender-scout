"""Download SBA's 7(a) and 504 loan files and load them into a local SQLite database.

Source: the "7(a) & 504 FOIA" dataset on data.sba.gov, one row per approved loan from
FY1991 on, refreshed quarterly. Borrower names and street addresses are never stored:
nothing here needs them, and many borrowers are sole proprietors.
"""

from __future__ import annotations

import csv
import os
import re
import sqlite3
import urllib.request
from typing import Dict, Iterable, Iterator, List, Optional, Tuple

DATASET_PAGE = "https://data.sba.gov/dataset/7a-504-foia"
CACHE = os.path.expanduser(os.environ.get("SBASCOUT_CACHE", "~/.cache/sba-lender-scout"))
DB_NAME = "loans.sqlite"

# Files used by default: FY2010 on. Earlier files can be added with --since.
FILE_PATTERN = re.compile(r'href="(https://data\.sba\.gov/[^"]+/FOIA_(7a|504)_FY(\d{4})_(?:FY\d{4}|Present)_asof_(\d{6})\.csv)"')

STATUS = {
    "P I F": "paid",
    "PIF": "paid",
    "CHGOFF": "charged_off",
    "EXEMPT": "active",  # disbursed and outstanding; SBA withholds the detail under FOIA exemption 4
    "CANCLD": "cancelled",
    "COMMIT": "undisbursed",
    "NOT FUNDED": "undisbursed",
    "CLOSED": "closed",
}

COLUMNS = [
    ("program", "TEXT"),  # 7a or 504
    ("lender_key", "TEXT"),
    ("lender_name", "TEXT"),
    ("lender_city", "TEXT"),
    ("lender_state", "TEXT"),
    ("location_id", "TEXT"),
    ("third_party_lender", "TEXT"),  # 504: the bank holding the first lien
    ("approval_date", "TEXT"),
    ("approval_fy", "INTEGER"),
    ("disbursed_date", "TEXT"),
    ("amount", "REAL"),
    ("guaranteed", "REAL"),
    ("third_party_amount", "REAL"),
    ("method", "TEXT"),
    ("express", "INTEGER"),
    ("delegated", "INTEGER"),  # PLP / ALP / PCLP: the lender approves without SBA review
    ("rate", "REAL"),
    ("fixed_rate", "INTEGER"),
    ("term_months", "REAL"),
    ("revolver", "INTEGER"),
    ("naics", "TEXT"),
    ("naics_desc", "TEXT"),
    ("franchise_code", "TEXT"),
    ("franchise_name", "TEXT"),
    ("project_state", "TEXT"),
    ("project_county", "TEXT"),
    ("borr_city", "TEXT"),
    ("borr_state", "TEXT"),
    ("borr_zip", "TEXT"),
    ("business_type", "TEXT"),
    ("business_age", "TEXT"),
    ("age_group", "TEXT"),
    ("status", "TEXT"),
    ("paid_date", "TEXT"),
    ("chargeoff_date", "TEXT"),
    ("chargeoff_amount", "REAL"),
    ("jobs", "REAL"),
    ("collateral", "INTEGER"),
    ("sold_secondary", "INTEGER"),
    ("as_of", "TEXT"),
]


def age_group(raw: str) -> str:
    """The business-age categories changed in FY2020; map both sets onto one."""
    s = (raw or "").lower()
    if not s or s == "unanswered":
        return "unknown"
    if "startup" in s:
        return "startup"
    if "change of ownership" in s:
        return "ownership_change"
    if "new" in s or "less than 1 year" in s or "2 years or less" in s:
        return "new"
    return "existing"


def lender_key(fdic: str, ncua: str, name: str) -> str:
    if fdic and fdic.strip():
        return f"FDIC:{int(fdic)}"
    if ncua and ncua.strip():
        return f"NCUA:{int(ncua)}"
    return "NAME:" + re.sub(r"[^a-z0-9]+", " ", (name or "").lower()).strip()


def _num(s: str) -> Optional[float]:
    try:
        return float(s) if s not in ("", None) else None
    except ValueError:
        return None


def _flag(s: str) -> Optional[int]:
    s = (s or "").strip().upper()
    return 1 if s in ("Y", "1") else 0 if s in ("N", "0") else None


def normalize(row: Dict[str, str]) -> Dict[str, object]:
    program = (row.get("Program") or "").strip().upper().replace("7A", "7a")
    is504 = program == "504"
    name = (row.get("CDC_Name") if is504 else row.get("BankName")) or ""
    method = (row.get("ProcessingMethod") or "").strip()
    zip5 = re.sub(r"\D", "", row.get("BorrZip") or "")[:5]
    return {
        "program": program,
        "lender_key": lender_key(
            "" if is504 else row.get("BankFDICNumber", ""), "" if is504 else row.get("BankNCUANumber", ""), name
        ),
        "lender_name": name.strip(),
        "lender_city": ((row.get("CDC_City") if is504 else row.get("BankCity")) or "").strip(),
        "lender_state": ((row.get("CDC_State") if is504 else row.get("BankState")) or "").strip(),
        "location_id": (row.get("LocationID") or "").strip(),
        "third_party_lender": (row.get("ThirdPartyLender_Name") or "").strip() if is504 else "",
        "approval_date": row.get("ApprovalDate") or None,
        "approval_fy": int(row["ApprovalFY"]) if (row.get("ApprovalFY") or "").isdigit() else None,
        "disbursed_date": row.get("FirstDisbursementDate") or None,
        "amount": _num(row.get("GrossApproval")),
        "guaranteed": _num(row.get("SBAGuaranteedApproval")),
        "third_party_amount": _num(row.get("ThirdPartyDollars")),
        "method": method,
        "express": int("express" in method.lower()),
        "delegated": int(bool(re.search(r"preferred lender|accredited lender|premier certified", method, re.I))),
        "rate": _num(row.get("InitialInterestRate")),
        "fixed_rate": {"F": 1, "V": 0}.get((row.get("FixedorVariableInterestInd") or "").strip().upper()),
        "term_months": _num(row.get("TermInMonths")),
        "revolver": _flag(row.get("RevolverStatus", "")),
        "naics": (row.get("NaicsCode") or "").strip(),
        "naics_desc": (row.get("NaicsDescription") or "").strip(),
        "franchise_code": (row.get("FranchiseCode") or "").strip(),
        "franchise_name": (row.get("FranchiseName") or "").strip(),
        "project_state": (row.get("ProjectState") or "").strip().upper(),
        "project_county": (row.get("ProjectCounty") or "").strip().upper(),
        "borr_city": (row.get("BorrCity") or "").strip().upper(),
        "borr_state": (row.get("BorrState") or "").strip().upper(),
        "borr_zip": zip5,
        "business_type": (row.get("BusinessType") or "").strip(),
        "business_age": (row.get("BusinessAge") or "").strip(),
        "age_group": age_group(row.get("BusinessAge", "")),
        "status": STATUS.get((row.get("LoanStatus") or "").strip(), "unknown"),
        "paid_date": row.get("PaidInFullDate") or None,
        "chargeoff_date": row.get("ChargeOffDate") or None,
        "chargeoff_amount": _num(row.get("GrossChargeOffAmount")),
        "jobs": _num(row.get("JobsSupported")),
        "collateral": _flag(row.get("CollateralInd", "")),
        "sold_secondary": _flag(row.get("SoldSecMrktInd", "")),
        "as_of": row.get("AsOfDate") or None,
    }


def read_csv(path: str) -> Iterator[Dict[str, object]]:
    with open(path, newline="", encoding="utf-8", errors="replace") as fh:
        for row in csv.DictReader(fh):
            yield normalize(row)


def file_links(page_html: str, since: int = 2010) -> List[Tuple[str, str, int, str]]:
    """(url, program, first FY, as-of yymmdd) for each loan file on the dataset page, newest as-of only."""
    found = [(u, p, int(fy), asof) for u, p, fy, asof in FILE_PATTERN.findall(page_html)]
    if not found:
        return []
    latest = max(f[3] for f in found)
    return sorted({f for f in found if f[3] == latest and f[2] >= since - 9 and _covers(f[0], since)})


def _covers(url: str, since: int) -> bool:
    m = re.search(r"FY(\d{4})_(FY(\d{4})|Present)", url)
    return bool(m) and (m.group(2) == "Present" or int(m.group(3)) >= since)


def fetch(dest: str = CACHE, since: int = 2010) -> List[str]:
    os.makedirs(dest, exist_ok=True)
    with urllib.request.urlopen(DATASET_PAGE, timeout=60) as r:
        links = file_links(r.read().decode("utf-8", "replace"), since)
    if not links:
        raise RuntimeError(f"no loan files found on {DATASET_PAGE}; the page layout may have changed")
    paths = []
    for url, *_ in links:
        path = os.path.join(dest, url.rsplit("/", 1)[1])
        if not os.path.exists(path):
            urllib.request.urlretrieve(url, path + ".part")
            os.replace(path + ".part", path)
        paths.append(path)
    return paths


def build(csv_paths: Iterable[str], db_path: str) -> int:
    """Load the CSV files into a fresh SQLite database. Returns the number of loans."""
    tmp = db_path + ".building"
    if os.path.exists(tmp):
        os.remove(tmp)
    con = sqlite3.connect(tmp)
    cols = ", ".join(f"{c} {t}" for c, t in COLUMNS)
    con.execute(f"CREATE TABLE loans (id INTEGER PRIMARY KEY, {cols})")
    insert = f"INSERT INTO loans ({', '.join(c for c, _ in COLUMNS)}) VALUES ({', '.join('?' for _ in COLUMNS)})"
    n = 0
    for path in csv_paths:
        batch = []
        for rec in read_csv(path):
            batch.append(tuple(rec[c] for c, _ in COLUMNS))
            if len(batch) >= 20000:
                con.executemany(insert, batch)
                n += len(batch)
                batch = []
        con.executemany(insert, batch)
        n += len(batch)
    for idx in ("program, project_state, approval_fy", "lender_key", "naics", "approval_fy", "franchise_name"):
        con.execute(f"CREATE INDEX ix_{re.sub(r'[^a-z]+', '_', idx)} ON loans ({idx})")
    con.execute("CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT)")
    as_of = con.execute("SELECT max(as_of) FROM loans").fetchone()[0]
    con.executemany(
        "INSERT INTO meta VALUES (?, ?)", [("as_of", as_of), ("files", "; ".join(os.path.basename(p) for p in csv_paths))]
    )
    con.commit()
    con.close()
    os.replace(tmp, db_path)
    return n


def connect(cache: str = CACHE) -> sqlite3.Connection:
    path = os.path.join(cache, DB_NAME)
    if not os.path.exists(path):
        raise SystemExit(f"no database in {cache}; run `sba-scout fetch` first")
    con = sqlite3.connect(path)
    con.row_factory = sqlite3.Row
    return con


def as_of(con: sqlite3.Connection) -> str:
    return con.execute("SELECT value FROM meta WHERE key = 'as_of'").fetchone()[0]
