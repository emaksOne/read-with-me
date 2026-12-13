from fastapi.testclient import TestClient


def test_root_serves_three_pane_shell(client: TestClient) -> None:
    response = client.get("/")

    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/html")
    html = response.text
    assert 'id="library"' in html
    assert 'id="viewer"' in html
    assert 'id="chat"' in html


def test_serves_reply_rendering_assets(client: TestClient) -> None:
    scripts = [
        "/markdown.js",
        "/vendor/marked/marked.esm.js",
        "/vendor/dompurify/purify.es.mjs",
        "/vendor/katex/katex.mjs",
        "/vendor/highlight/highlight.min.js",
    ]
    for path in scripts:
        response = client.get(path)
        assert response.status_code == 200, path
        assert "javascript" in response.headers["content-type"], path

    html = client.get("/").text
    for stylesheet in [
        "/vendor/katex/katex.min.css",
        "/vendor/highlight/github.min.css",
        "/vendor/highlight/github-dark.min.css",
    ]:
        assert stylesheet in html
        assert client.get(stylesheet).status_code == 200, stylesheet

    assert client.get("/vendor/katex/fonts/KaTeX_Main-Regular.woff2").status_code == 200
