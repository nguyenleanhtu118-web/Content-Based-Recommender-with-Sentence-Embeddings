"""Integration tests for FastAPI endpoints, auto-evaluation, and web check links."""

from fastapi.testclient import TestClient

from src.api.app import create_app


def test_status_includes_populated_metrics() -> None:
    app = create_app()
    client = TestClient(app)

    resp = client.get("/api/status")
    assert resp.status_code == 200
    data = resp.json()
    assert data["catalog_size"] >= 36
    assert data["metrics_available"] is True
    assert "test_warm" in data["metrics_summary"]
    assert "test_cold_start" in data["metrics_summary"]

    eval_resp = client.post("/api/evaluate")
    assert eval_resp.status_code == 200
    assert eval_resp.json()["metrics_available"] is True


def test_every_recommended_article_has_web_check_url() -> None:
    app = create_app()
    client = TestClient(app)

    users = client.get("/api/users").json()
    assert len(users) > 0

    rec_resp = client.post(
        "/api/recommend",
        json={"user_id": users[0]["user_id"], "top_k": 6, "model_type": "transformer", "mmr_lambda": 0.7},
    )
    assert rec_resp.status_code == 200
    items = rec_resp.json()["items"]
    assert len(items) == 6
    for item in items:
        assert item["web_check_url"].startswith(("http://", "https://"))

    detail_resp = client.get(f"/api/article/{items[0]['news_id']}?fetch_web=false")
    assert detail_resp.status_code == 200
    detail = detail_resp.json()
    assert detail["article"]["web_check_url"].startswith(("http://", "https://"))


def test_item_cold_start_and_slides_route() -> None:
    app = create_app()
    client = TestClient(app)

    add_resp = client.post(
        "/api/items",
        json={
            "title": "Pin natri-ion thương mại hóa cho lưu trữ lưới điện",
            "abstract": "Công nghệ pin chi phí thấp giúp ổn định nguồn điện mặt trời.",
            "category": "khoa học",
            "url": "https://vnexpress.net/example",
        },
    )
    assert add_resp.status_code == 200
    created = add_resp.json()
    assert created["has_direct_url"] is True
    assert created["url"] == "https://vnexpress.net/example"

    slides_resp = client.get("/slides")
    assert slides_resp.status_code == 200
