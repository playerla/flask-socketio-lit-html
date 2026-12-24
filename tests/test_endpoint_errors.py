import os

import pytest

from app import WebcomponentApp, db


@pytest.fixture
def client():
    app = WebcomponentApp(db, "app_test.db")
    with app.test_client() as client:
        yield client
    os.remove(app.config['DB_FILE'])


def test_generated_endpoints_return_json_errors(client):
    # Missing item: JSON 404, not plain text (get) or a crash (delete).
    for response in (client.get('/user/999'),
                     client.delete('/user/999')):
        assert response.status_code == 404
        assert response.get_json() == {"error": "Not found"}

    # No JSON body: JSON 400, not a crash.
    response = client.post('/user', data="not json")
    assert response.status_code == 400
    assert response.get_json() == {"error": "Expected a JSON body"}
