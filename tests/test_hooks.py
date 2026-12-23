# Phase 1: developer hooks, field allowlist, JSON errors.
import pytest
from flask import Flask
from flask_socketio import SocketIO
from flask_sqlalchemy import SQLAlchemy

from flask_socketio_lit_html.webcomponent_base import (
    IndexModel, init_webcomponent)

db = SQLAlchemy(model_class=IndexModel)


class Note(db.Model):
    title = db.Column(db.String(80))
    secret = db.Column(db.String(80))

    fields = ('title',)  # secret is neither exposed nor writable

    def before_create(self):
        self.title = self.title.upper()  # hooks may mutate

    def before_update(self):
        return self.title != 'veto'  # False vetoes

    def before_delete(self):
        return self.title != 'KEEP'


@pytest.fixture
def client():
    app = Flask(__name__)
    app.config['SQLALCHEMY_DATABASE_URI'] = 'sqlite://'
    db.init_app(app)
    init_webcomponent(app, db, SocketIO(app))
    app.register_blueprint(Note.configure_blueprint())
    with app.app_context():
        db.create_all()
    with app.test_client() as client:
        yield client


def test_hooks_and_allowlist(client):
    rv = client.post('/note', json={'title': 'hi', 'secret': 'x',
                                    'bogus': 1})
    assert rv.status_code == 200
    # Mutated by before_create; secret not exposed.
    assert client.get('/note/1').get_json() == {'index': 1, 'title': 'HI'}

    rv = client.post('/note', json={'index': 1, 'title': 'veto'})
    assert rv.status_code == 403
    assert rv.get_json() == {'error': 'Rejected by before_update'}
    assert client.get('/note/1').get_json()['title'] == 'HI'

    assert client.post('/note', json={'index': 1,
                                      'title': 'KEEP'}).status_code == 200
    rv = client.delete('/note/1')
    assert rv.status_code == 403
    assert rv.get_json() == {'error': 'Rejected by before_delete'}
    assert client.get('/note/1').status_code == 200


def test_json_errors(client):
    for rv, status in [(client.get('/note/99'), 404),
                       (client.delete('/note/99'), 404),
                       (client.post('/note', data='nope'), 400),
                       (client.post('/note', json=['not', 'a', 'dict']), 400)]:
        assert rv.status_code == status
        assert set(rv.get_json()) == {'error'}
