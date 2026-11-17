"""The dataset page still lists the loan files.   pytest -m network"""

import urllib.request

import pytest

from sbascout.data import DATASET_PAGE, file_links


@pytest.mark.network
def test_dataset_page_lists_loan_files():
    with urllib.request.urlopen(DATASET_PAGE, timeout=60) as r:
        links = file_links(r.read().decode("utf-8", "replace"), since=2010)
    programs = {link[1] for link in links}
    assert programs == {"7a", "504"} and len(links) >= 3
