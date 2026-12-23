"""Standalone locator repair on an owned, in-memory checkout fixture."""
import argparse
import json

OLD = "#pay-v1"
NEW = '[data-testid="submit-order"]'
BUTTON = '<button data-testid="submit-order" onclick="document.title=\'accepted\'">Pay</button>'


def verify(page, approve=False, markup=BUTTON):
    page.set_content("<title>pending</title>" + markup)
    result = {"before": OLD, "candidate": NEW, "active": OLD}
    if page.locator(OLD).count():
        return dict(result, status="BASELINE_NOT_REPRODUCED")
    target = page.locator(NEW)
    if target.count() != 1 or not target.and_(
        page.get_by_role("button", name="Pay", exact=True)
    ).count():
        return dict(result, status="BLOCKED")
    if not approve:
        return dict(result, status="REVIEW_REQUIRED")
    if page.title() != "pending":
        return dict(result, status="BLOCKED")
    target.click(timeout=2000)
    if page.title() != "accepted":
        return dict(result, status="RETEST_FAILED")
    return dict(result, active=NEW, status="FIX_VERIFIED")


def main():
    from playwright.sync_api import sync_playwright

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--approve", action="store_true", help="Try this fixture only")
    args = parser.parse_args()
    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        try:
            result = verify(browser.new_page(offline=True), args.approve)
        finally:
            browser.close()
    print(json.dumps(result, indent=2))
    return int(result["status"] != ("FIX_VERIFIED" if args.approve else "REVIEW_REQUIRED"))


if __name__ == "__main__":
    raise SystemExit(main())
