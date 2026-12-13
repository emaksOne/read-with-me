from fastapi.testclient import TestClient


def test_root_serves_three_pane_shell(client: TestClient) -> None:
    response = client.get("/")

    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/html")
    html = response.text
    assert 'id="library"' in html
    assert 'id="viewer"' in html
    assert 'id="chat"' in html
