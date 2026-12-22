# Component-JS caching: no-cache + content-hash ETag revalidation.
import os

import pytest

from app import WebcomponentApp, db


@pytest.fixture
def client(tmp_path):
    app = WebcomponentApp(db, str(tmp_path / "cache_test.db"))
    with app.test_client() as client:
        yield client
    os.remove(app.config['DB_FILE'])


def test_revalidates_with_etag(client):
    rv = client.get('/user.js')
    assert rv.status_code == 200
    assert rv.headers['Cache-Control'] == 'no-cache'
    etag = rv.headers['Etag']
    assert etag

    rv = client.get('/user.js', headers={'If-None-Match': etag})
    assert rv.status_code == 304
    assert rv.data == b''

    rv = client.get('/user.js', headers={'If-None-Match': '"stale"'})
    assert rv.status_code == 200
    assert b'user-item' in rv.data
