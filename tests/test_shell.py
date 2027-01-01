import re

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


def test_dark_page_paper_is_soft_and_the_same_before_and_after_a_page_renders(
    client: TestClient,
) -> None:
    css = client.get("/app.css").text
    dark = re.search(r':root\[data-theme="dark"\] \{(.*?)\}', css, re.DOTALL)
    painted = re.search(r'DARK_PAGE_COLORS = \{ background: "(#\w{6})"', client.get("/theme.js").text)
    assert dark and painted
    variables = dict(re.findall(r"(--[\w-]+): (#\w{6});", dark.group(1)))

    paper = variables["--pdf-page-bg"]
    assert paper == painted.group(1)
    pane = variables["--bg-pane"]
    assert all(a >= b for a, b in zip(bytes.fromhex(paper[1:]), bytes.fromhex(pane[1:])))


def test_theme_is_set_before_the_first_paint(client: TestClient) -> None:
    key = re.search(r'STORAGE_KEY = "([^"]+)"', client.get("/theme.js").text)
    assert key
    head = client.get("/").text.split('<link rel="stylesheet"')[0]
    assert f'localStorage.getItem("{key.group(1)}")' in head
    assert "document.documentElement.dataset.theme = theme" in head
