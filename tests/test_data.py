from sbascout.data import age_group, file_links, lender_key, normalize

ROW_7A = {
    "AsOfDate": "2026-09-30",
    "Program": " 7A",
    "LocationID": "0026378",
    "BorrName": "Jane Doe",
    "BorrStreet": "1 Main St",
    "BorrCity": "Littleton",
    "BorrState": "CO",
    "BorrZip": "80130-1234",
    "BankName": "Sunflower Bank National Association",
    "BankFDICNumber": "04767",
    "BankNCUANumber": "",
    "BankCity": "Dallas",
    "BankState": "TX",
    "GrossApproval": "1188000.0",
    "SBAGuaranteedApproval": "891000.0",
    "ApprovalDate": "2019-10-01",
    "ApprovalFY": "2020",
    "FirstDisbursementDate": "2019-10-31",
    "ProcessingMethod": "Preferred Lenders Program",
    "InitialInterestRate": "4.89",
    "FixedorVariableInterestInd": "F",
    "TermInMonths": "120.0",
    "NaicsCode": "454111",
    "NaicsDescription": "Electronic Shopping",
    "FranchiseCode": "",
    "FranchiseName": "",
    "ProjectCounty": "Douglas",
    "ProjectState": "co",
    "BusinessType": "CORPORATION",
    "BusinessAge": "Change of Ownership",
    "LoanStatus": "P I F",
    "PaidInFullDate": "2021-08-31",
    "ChargeOffDate": "",
    "GrossChargeOffAmount": "0.0",
    "RevolverStatus": "N",
    "JobsSupported": "2.0",
    "CollateralInd": "Y",
    "SoldSecMrktInd": "",
}


def test_normalize_7a_row_drops_borrower_identity():
    r = normalize(ROW_7A)
    assert r["program"] == "7a" and r["lender_key"] == "FDIC:4767" and r["status"] == "paid"
    assert r["delegated"] == 1 and r["express"] == 0 and r["fixed_rate"] == 1 and r["borr_zip"] == "80130"
    assert r["project_state"] == "CO" and r["project_county"] == "DOUGLAS" and r["age_group"] == "ownership_change"
    assert "BorrName" not in r and "Jane Doe" not in map(str, r.values()) and "1 Main St" not in map(str, r.values())


def test_normalize_504_row():
    row = {
        "Program": "504",
        "CDC_Name": "Indiana Statewide CDC",
        "CDC_City": "Indianapolis",
        "CDC_State": "IN",
        "ThirdPartyLender_Name": "First Bank",
        "ThirdPartyDollars": "500000",
        "GrossApproval": "400000",
        "ApprovalFY": "2015",
        "ApprovalDate": "2015-03-01",
        "ProcessingMethod": "Accredited Lenders Program",
        "LoanStatus": "NOT FUNDED",
        "BusinessAge": "",
    }
    r = normalize(row)
    assert r["program"] == "504" and r["lender_key"] == "NAME:indiana statewide cdc" and r["delegated"] == 1
    assert r["status"] == "undisbursed" and r["third_party_lender"] == "First Bank" and r["age_group"] == "unknown"


def test_business_age_categories_from_both_eras():
    assert age_group("Startup, Loan Funds will Open Business") == "startup"
    assert age_group("New, Less than 1 Year old") == "new"
    assert age_group("New Business or 2 years or less") == "new"
    assert age_group("Existing, 5 or more years") == "existing"
    assert age_group("Less than 3 years old but at least 2") == "existing"
    assert age_group("Unanswered") == "unknown"


def test_lender_keys():
    assert lender_key("", "67390", "Georgia's Own Credit Union") == "NCUA:67390"
    assert lender_key("", "", "Readycap Lending, LLC") == "NAME:readycap lending llc"


def test_file_links_keeps_latest_files_covering_the_years():
    base = "https://data.sba.gov/sites/default/files/uploaded_resources/"
    page = "".join(
        f'<a href="{base}{f}">x</a>'
        for f in [
            "FOIA_7a_FY2010_FY2019_asof_260630.csv",
            "FOIA_7a_FY2010_FY2019_asof_260930.csv",
            "FOIA_7a_FY2020_Present_asof_260930.csv",
            "FOIA_7a_FY2000_FY2009_asof_260930.csv",
            "FOIA_504_FY2010_Present_asof_260930.csv",
            "FOIA_504_FY1991_FY2009_asof_260930.csv",
        ]
    )
    links = file_links(page, since=2010)
    assert [link[0].rsplit("/", 1)[1] for link in links] == [
        "FOIA_504_FY2010_Present_asof_260930.csv",
        "FOIA_7a_FY2010_FY2019_asof_260930.csv",
        "FOIA_7a_FY2020_Present_asof_260930.csv",
    ]
    assert len(file_links(page, since=2000)) == 5


def test_build_counts_and_strips_names(con):
    n = con.execute("SELECT count(*) FROM loans").fetchone()[0]
    assert n == 6114
    cols = [r[1] for r in con.execute("PRAGMA table_info(loans)")]
    assert "borr_name" not in cols and "borr_street" not in cols
    assert con.execute("SELECT value FROM meta WHERE key = 'as_of'").fetchone()[0] == "2026-09-30"
