# Component-JS caching: no-cache + ETag revalidation by default,
# explicit WEBCOMPONENT_CACHE_MAX_AGE / WEBCOMPONENT_ETAG still honoured.
import os

import pytest

from app import WebcomponentApp, db


@pytest.fixture
def client(tmp_path):
    app = WebcomponentApp(db, str(tmp_path / "cache_test.db"))
    with app.test_client() as client:
        yield app, client
    os.remove(app.config['DB_FILE'])


def test_default_revalidates_with_etag(client):
    _, client = client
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


def test_explicit_cache_config_still_honoured(client):
    app, client = client
    app.config['WEBCOMPONENT_CACHE_MAX_AGE'] = '3600'
    app.config['WEBCOMPONENT_ETAG'] = '"pinned"'
    rv = client.get('/user.js')
    assert rv.headers['Cache-Control'] == 'public, max-age=3600'
    assert rv.headers['Etag'] == '"pinned"'
