"""Offline browser checks for the portfolio fixture."""
import pytest

from tools.portfolio_repair import BUTTON, NEW, OLD, verify


@pytest.mark.final1_browser_acceptance
def test_portfolio_locator_repair():
    api = pytest.importorskip("playwright.sync_api")
    from pathlib import Path

    with api.sync_playwright() as pw:
        if not Path(pw.chromium.executable_path).exists():
            pytest.skip("Install Chromium for browser acceptance")
        browser = pw.chromium.launch()
        try:
            page = browser.new_page(offline=True)
            assert verify(page)["status"] == "REVIEW_REQUIRED"
            assert page.title() == "pending"
            for bad in (BUTTON * 2, "", BUTTON.replace("Pay", "Cancel")):
                assert verify(page, True, bad)["status"] == "BLOCKED"
            assert verify(page, True, '<button id="pay-v1">Pay</button>')[
                "status"
            ] == "BASELINE_NOT_REPRODUCED"
            failure = verify(page, True, BUTTON.replace("accepted", "declined"))
            assert failure["status"] == "RETEST_FAILED" and failure["active"] == OLD
            passed = verify(page, True)
            assert passed["status"] == "FIX_VERIFIED" and passed["active"] == NEW
        finally:
            browser.close()
