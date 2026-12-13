from fastapi.testclient import TestClient


def test_root_serves_three_pane_shell(client: TestClient) -> None:
    response = client.get("/")

    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/html")
    html = response.text
    assert 'id="library"' in html
    assert 'id="viewer"' in html
    assert 'id="chat"' in html


def test_shell_has_pane_toggles_and_dividers(client: TestClient) -> None:
    html = client.get("/").text

    for element_id in ("toggle-library", "toggle-chat", "library-resizer", "chat-resizer"):
        assert f'id="{element_id}"' in html
    assert client.get("/layout.js").status_code == 200
