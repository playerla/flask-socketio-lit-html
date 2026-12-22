# Component-JS caching: no-cache + content-hash ETag by default,
# explicit WEBCOMPONENT_CACHE_MAX_AGE / WEBCOMPONENT_ETAG still honoured.
import hashlib
import os

import pytest

from app import WebcomponentApp, db


@pytest.fixture
def client(tmp_path):
    app = WebcomponentApp(db, str(tmp_path / "cache_test.db"))
    with app.test_client() as client:
        yield app, client
    os.remove(app.config['DB_FILE'])


def test_default_no_cache_and_hash_etag(client):
    _, client = client
    rv = client.get('/user.js')
    assert rv.status_code == 200
    assert rv.headers['Cache-Control'] == 'no-cache'
    expected = '"' + hashlib.sha256(rv.data).hexdigest() + '"'
    assert rv.headers['Etag'] == expected


def test_etag_stable_and_per_component(client):
    _, client = client
    first = client.get('/user.js')
    second = client.get('/user.js')
    assert first.headers['Etag'] == second.headers['Etag']
    car = client.get('/car.js')
    assert car.headers['Etag'] != first.headers['Etag']


def test_if_none_match_returns_304(client):
    _, client = client
    etag = client.get('/user.js').headers['Etag']
    rv = client.get('/user.js', headers={'If-None-Match': etag})
    assert rv.status_code == 304
    assert rv.data == b''
    assert rv.headers['Etag'] == etag
    assert rv.headers['Cache-Control'] == 'no-cache'


def test_stale_etag_returns_200(client):
    _, client = client
    rv = client.get('/user.js', headers={'If-None-Match': '"stale"'})
    assert rv.status_code == 200
    assert b'user-item' in rv.data


def test_explicit_max_age_still_honoured(client):
    app, client = client
    app.config['WEBCOMPONENT_CACHE_MAX_AGE'] = '3600'
    rv = client.get('/user.js')
    assert rv.headers['Cache-Control'] == 'public, max-age=3600'


def test_explicit_etag_still_honoured(client):
    app, client = client
    app.config['WEBCOMPONENT_ETAG'] = '"pinned"'
    rv = client.get('/user.js')
    assert rv.headers['Etag'] == '"pinned"'
    rv = client.get('/user.js', headers={'If-None-Match': '"pinned"'})
    assert rv.status_code == 304
