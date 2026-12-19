"""Characterization tests for the revived (Step 0) stack.

These pin the public behaviour backend developers rely on:
model -> blueprint with REST endpoints + generated Lit component,
live-update emits, and the FlaskWelApp convenience app.
"""

import pytest

from app import WebcomponentApp, db
from flask_socketio_lit_html.webcomponent_base import FlaskWelApp
from flask_socketio_lit_html.webcomponent_base import db as default_db


class Model(default_db.Model):
    """Minimal webcomponent model on the default db."""


class App(FlaskWelApp):
    def __init__(self):
        super().__init__(__name__)
        self.register_blueprint(Model.configure_blueprint())
        self.add_url_rule('/', view_func=lambda: "App loaded")


@pytest.fixture
def client(tmp_path):
    app = WebcomponentApp(db, str(tmp_path / "app_test.db"))
    app.config.update(TESTING=True)
    with app.test_client() as test_client:
        yield test_client


@pytest.fixture
def default_client():
    app = App()
    app.config.update(TESTING=True)
    with app.test_client() as test_client:
        yield test_client


def test_app_init_default_client(default_client):
    rv = default_client.get('/')
    assert b'App loaded' in rv.data


def test_app_init(client):
    rv = client.get('/')
    assert rv.status_code == 200
    assert b'user 2' in rv.data


def test_post_and_get_user(client):
    new_user_response = client.post('/user', json=dict(
        username="user1",
        email="user1@example.com",
    ))
    assert new_user_response.status_code == 200
    assert new_user_response.get_json() == {"index": 1}

    user1_response = client.get('/user/1')
    assert user1_response.get_json()["email"] == "user1@example.com"
    assert user1_response.get_json()["username"] == "user1"


def test_post_ignores_unknown_keys(client):
    response = client.post('/user', json=dict(
        username="user1",
        email="user1@example.com",
        is_admin=True,
    ))
    assert response.status_code == 200
    assert "is_admin" not in client.get('/user/1').get_json()


def test_post_requires_json_object(client):
    response = client.post('/user', data="not json",
                           content_type="application/json")
    assert response.status_code == 400


def test_delete_user(client):
    client.post('/user', json=dict(
        username="user1",
        email="user1@example.com",
    ))
    delete_response = client.delete('/user/1')
    assert delete_response.status_code == 200
    assert client.get('/user/1').status_code == 404


def test_delete_missing_user_is_404(client):
    assert client.delete('/user/999').status_code == 404


def test_all_and_dump(client):
    client.post('/user', json=dict(username="a", email="a@example.com"))
    client.post('/user', json=dict(username="b", email="b@example.com"))
    assert client.get('/user/all').get_json() == {"items": [1, 2]}
    dump = client.get('/user/dump').get_json()
    assert [item["username"] for item in dump["items"]] == ["a", "b"]


def test_default_webcomponent_js_without_template(default_client):
    # No model.html template exists: the base component is served.
    webcomponent = default_client.get('/model.js')
    assert webcomponent.status_code == 200
    assert b'model-item' in webcomponent.data


def test_webcomponent_js(client):
    webcomponent = client.get('/user.js')
    assert webcomponent.status_code == 200
    assert b'user-item' in webcomponent.data
    assert webcomponent.mimetype == "text/javascript"
