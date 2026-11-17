import glob
import gzip
import os
import shutil
import sqlite3

import pytest

FIXTURES = os.path.join(os.path.dirname(__file__), "fixtures")


@pytest.fixture(scope="session")
def csv_files(tmp_path_factory):
    d = tmp_path_factory.mktemp("csv")
    paths = []
    for gz in sorted(glob.glob(os.path.join(FIXTURES, "sba_sample_*.csv.gz"))):
        out = d / os.path.basename(gz)[:-3]
        with gzip.open(gz, "rb") as src, open(out, "wb") as dst:
            shutil.copyfileobj(src, dst)
        paths.append(str(out))
    return paths


@pytest.fixture(scope="session")
def cache(csv_files, tmp_path_factory):
    """A data folder holding a database built from the sample, as `sba-scout build` leaves it."""
    from sbascout.cli import main

    d = tmp_path_factory.mktemp("cache")
    assert main(["--cache", str(d), "build", *csv_files]) == 0
    return str(d)


@pytest.fixture()
def con(cache):
    c = sqlite3.connect(os.path.join(cache, "loans.sqlite"))
    c.row_factory = sqlite3.Row
    yield c
    c.close()
