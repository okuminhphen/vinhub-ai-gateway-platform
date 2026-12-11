"""Browser regression for Routing Policy draft saves, using a local dashboard and mock API.

Run with Python Playwright installed and a built dashboard running on loopback:
    python client/tests/routing-policy-history.browser.py http://127.0.0.1:3013 --channel msedge
"""

import argparse
from pathlib import Path
from urllib.parse import urlparse

from playwright.sync_api import expect, sync_playwright


def check_draft_history(base_url, channel, screenshots):
    model_ids = ["mini", "flash", "flagship"]
    models = [
        {"id": model_id, "model_name": name, "display_name": name, "enabled": True}
        for model_id, name in zip(model_ids, ["GPT-4o mini", "Gemini 3.5 Flash-Lite", "GPT-5.4"], strict=True)
    ]
    app = {"id": "support", "name": "Support Desk", "status": "active"}
    policy = {
        "id": "routing-support", "name": "Support routing", "scope": "shared",
        "application_id": None, "version": "policy_v12", "status": "active",
        "config_hash": "1234567890abcdef", "published_at": "2026-12-10T00:00:00Z",
        "rules": [], "fallback_on": ["timeout"], "constraints": {},
        "smart_routing": {"strategy": "balanced", "allowed_model_ids": model_ids},
    }
    older = {**policy, "version": "policy_v11", "status": "superseded", "published_at": None}
    versions = [policy, older]
    assignments = [{"application_id": app["id"], "policy_id": policy["id"], "version": policy["version"]}]
    url = f"/admin/routing-policies/{policy['id']}"
    requests = []

    def mock_api(route):
        request = route.request
        path = urlparse(request.url).path.removeprefix("/api/v1")
        requests.append((request.method, path))
        if request.method == "PATCH" and path == url:
            saved = {
                **policy, **request.post_data_json, "version": "policy_v13", "status": "draft",
                "application_id": None, "published_at": None, "config_hash": "abcdef1234567890",
            }
            versions.insert(0, saved)
            route.fulfill(json=saved)
            return

        responses = {
            "/auth/me": {"id": "preview", "email": "admin@example.test", "role": "platform_admin"},
            "/applications": [app],
            "/models": {"items": models},
            "/admin/models": {"items": models},
            "/admin/providers": {"items": []},
            "/admin/routing-policies": {
                "items": versions[:1], "active_versions": assignments,
                "runtime_limits": {
                    "max_cost_usd": "0.50", "max_input_tokens": 20_000,
                    "request_timeout_ms": 60_000, "attempt_timeout_ms": 30_000,
                },
            },
            "/admin/routing-policies/activations": {"items": []},
            f"{url}/versions": {"items": versions},
        }
        if request.method != "GET" or path not in responses:
            route.fulfill(status=404, json={})
            return
        route.fulfill(json=responses[path])

    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(channel=channel)
        context = browser.new_context(viewport={"width": 1440, "height": 1050}, color_scheme="light")
        context.add_init_script("""
            sessionStorage.setItem("p135.f02.token", "mock-admin");
            localStorage.setItem("p135.dashboard.language", "en");
            localStorage.setItem("p135.onboarding.preview.tourSeen", "1");
            const fetchFromApp = window.fetch.bind(window);
            window.fetch = (input, options) => {
                if (typeof input === "string" && input.includes("/api/v1/")) {
                    const url = new URL(input);
                    return fetchFromApp(url.pathname + url.search, options);
                }
                return fetchFromApp(input, options);
            };
        """)
        context.route("**/api/v1/**", mock_api)
        page = context.new_page()
        page.goto(f"{base_url.rstrip('/')}/routing-policy", wait_until="domcontentloaded")

        toggle = page.get_by_role("button", name="Version history", exact=True)
        toggle.click()
        history = page.get_by_role("region", name="Version history", exact=True)
        expect(history.get_by_text("policy_v12", exact=True)).to_be_visible()
        page.get_by_role("button", name="Create draft version", exact=True).click()
        page.get_by_role("button", name="Save draft", exact=True).click()
        expect(history.get_by_role("listitem").first).to_contain_text("policy_v13")
        expect(history.get_by_role("listitem").first).to_contain_text("Draft")
        expect(history.get_by_text("1 app using this version")).to_be_visible()
        patch = requests.index(("PATCH", url))
        assert ("GET", f"{url}/versions") in requests[patch + 1:]
        assert not any(method == "POST" for method, _ in requests)

        if screenshots:
            page.evaluate("window.scrollTo({top: 0, behavior: 'instant'})")
            page.screenshot(path=screenshots / "routing-policy-versions-desktop.png", animations="disabled")

        page.set_viewport_size({"width": 390, "height": 1000})
        expect(history.get_by_role("button", name="Apply").first).to_be_visible()
        assert page.evaluate("document.documentElement.scrollWidth === innerWidth")
        assert history.evaluate("(section) => section.scrollWidth <= section.clientWidth")
        if screenshots:
            page.screenshot(path=screenshots / "routing-policy-versions-mobile.png", full_page=True, animations="disabled")

        history.get_by_role("button", name="Close history").press("Enter")
        expect(history).to_have_count(0)
        expect(toggle).to_have_attribute("aria-expanded", "false")
        expect(toggle).to_be_focused()
        toggle.press("Enter")
        expect(history.get_by_text("policy_v13", exact=True)).to_be_visible()
        browser.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("base_url")
    parser.add_argument("--channel")
    parser.add_argument("--screenshots", type=Path)
    args = parser.parse_args()
    if urlparse(args.base_url).hostname not in {"localhost", "127.0.0.1", "::1"}:
        parser.error("Use a loopback dashboard URL for this test.")
    if args.screenshots:
        args.screenshots.mkdir(parents=True, exist_ok=True)
    check_draft_history(args.base_url, args.channel, args.screenshots)
    print("Routing Policy browser regression passed.")
