"""Build tests/fixtures/sba_sample_*.csv.gz from SBA's loan files.

Every Vermont loan and a seeded 10% of Indiana loans, in SBA's own column layout, with the
borrower name and street address blanked. SBA publishes these files under FOIA.

    python tools/make_fixture.py ~/.cache/sba-lender-scout
"""

import csv
import glob
import gzip
import os
import random
import sys

src = os.path.expanduser(sys.argv[1] if len(sys.argv) > 1 else "~/.cache/sba-lender-scout")
out_dir = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "tests", "fixtures")
rng = random.Random(20261118)
for path in sorted(glob.glob(os.path.join(src, "FOIA_*.csv"))):
    name = os.path.basename(path).split("_asof_")[0]
    kept = 0
    with (
        open(path, newline="", encoding="utf-8", errors="replace") as fh,
        gzip.open(os.path.join(out_dir, f"sba_sample_{name}.csv.gz"), "wt", encoding="utf-8", newline="") as out,
    ):
        r = csv.DictReader(fh)
        w = csv.DictWriter(out, fieldnames=r.fieldnames, quoting=csv.QUOTE_ALL)
        w.writeheader()
        for row in r:
            st = row.get("ProjectState", "")
            if st == "VT" or (st == "IN" and rng.random() < 0.10):
                row["BorrName"] = ""
                row["BorrStreet"] = ""
                w.writerow(row)
                kept += 1
    print(name, kept)
