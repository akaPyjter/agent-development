def test_start_page_lists_tasks(client):
    page = client.get("/")
    assert page.status_code == 200
    assert "Buy milk" in page.text
