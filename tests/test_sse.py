import os

import pytest

from app import WebcomponentApp, db


@pytest.fixture
def client():
    app = WebcomponentApp(db, "app_test.db")
    with app.test_client() as client:
        yield client
    os.remove(app.config['DB_FILE'])


def test_sse_stream_receives_update_event(client):
    stream = client.get('/webcomponent-events', buffered=False)
    assert stream.mimetype == 'text/event-stream'
    chunks = stream.iter_encoded()
    assert next(chunks) == b': connected\n\n'

    client.post('/user', json=dict(username="user1",
                                   email="user1@example.com"))
    assert next(chunks) == b'event: user.update\ndata: 1\n\n'
    stream.close()
