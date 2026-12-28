import json
from unittest.mock import patch

from fastapi.testclient import TestClient
from demo import web


def test_snapshot_render_and_city_counts():
    with patch.object(web, "generation_model", return_value="test-model"):
        response = TestClient(web.app).get("/")
    assert response.status_code == 200
    assert 'id="quality-panel"' in response.text
    assert "Эта оценка не относится к локальной Qwen3.5-4B" in response.text
    data = json.loads(response.text.split('id="demo-data">')[1].split('</script>')[0])
    assert data["cards"]
    assert all(c["destination_country"] == "France" for c in data["cards"])
    assert len({c["case_id"] for c in data["cards"]}) == len(data["cards"])
    for city, stats in data["stats"].items():
        assert stats["cases"] == sum(city == "Все города" or (c["filing_city"] or "Не указан") == city for c in data["cards"])


def test_web_search_uses_current_snapshot():
    with patch.object(web.france, "search_cases", return_value=[{"case_id": "123", "text": "test"}]) as search:
        response = TestClient(web.app).post("/api/ask", json={"question": "Покажи кейсы", "kind": "cases"})
    assert response.status_code == 200
    assert response.json()["rows"][0]["case_id"] == "123"
    assert search.call_args.kwargs == {"archive_only": False}


def test_request_validation_and_health():
    client = TestClient(web.app)
    assert client.post("/api/ask", json={"question": "", "kind": "cases"}).status_code == 422
    with patch.object(web, "generation_model", return_value="test-model"):
        assert client.get("/health").json()["status"] == "ok"


def test_quality_report_links_resolve():
    client = TestClient(web.app)
    for report in web.REPORTS:
        response = client.get(f"/quality/{report}")
        assert response.status_code == 200
        assert response.text.strip()
    assert client.get("/quality/not-a-report").status_code == 404
