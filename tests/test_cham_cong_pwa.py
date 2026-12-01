"""App Chấm công SV cài được như app (PWA): manifest, icon riêng, service worker."""
import json

from fastapi.testclient import TestClient

from app.main import app

c = TestClient(app)


def test_manifest_va_icon():
    r = c.get("/cham-cong/manifest.webmanifest")
    assert r.status_code == 200 and "manifest" in r.headers["content-type"]
    m = json.loads(r.content)
    assert m["scope"] == "/cham-cong" and m["start_url"].startswith("/cham-cong")
    assert m["short_name"] == "Chấm công SV"
    for ic in m["icons"]:
        ri = c.get(ic["src"])
        assert ri.status_code == 200 and ri.headers["content-type"] == "image/png"
    assert {"any", "maskable"} <= {ic["purpose"] for ic in m["icons"]}
    for ten in ("apple-touch-icon.png", "favicon.png"):
        assert c.get(f"/cham-cong/{ten}").status_code == 200


def test_service_worker_va_tep_la():
    r = c.get("/cham-cong-sw.js")
    assert r.status_code == 200 and "javascript" in r.headers["content-type"]
    assert "cham-cong-sv-" in r.text
    assert c.get("/cham-cong/khong-co.png").status_code == 404
