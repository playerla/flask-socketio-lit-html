# flask-socketio-lit-html

[![PyPI](https://img.shields.io/pypi/v/flask-socketio-lit-html)](https://pypi.org/project/flask-socketio-lit-html/)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE.txt)

Map a Python backend to web components, without writing JavaScript: a
SQLAlchemy model becomes a live Lit element, with generated REST endpoints
and Socket.IO updates when data changes. For backend developers who don't
need a full frontend during beta — a modern multi-device SPA is a separate
frontend job. Proof of concept, alpha. The framework is agnostic from
server logic: no auth, no business rules; those are yours (below).

```sh
pip install flask-socketio-lit-html
```

## Example

```python
from flask import render_template
from flask_socketio_lit_html.webcomponent_base import FlaskWelApp, db

class Todo(db.Model):
    todo = db.Column(db.String(80))

class TodoApp(FlaskWelApp):
    def __init__(self):
        super().__init__(__name__)
        self.register_blueprint(Todo.configure_blueprint())
        self.add_url_rule('/', 'index', lambda: render_template('app.html'))

app = TodoApp()
```

Defaults from the class name: API at `/todo`, element `<todo-item>`,
template `templates/todo.html`:

```jinja
{% extends "webcomponent_base.js" %}
{% block render %}${this.todo}{% endblock %}
{% block form %}
<form onsubmit="return false;">
  <input id="todo"><button @click="${this.add_event}">Add</button>
</form>
{% endblock %}
```

Page (`templates/app.html`): load the component, then use the elements —
`<ul-todo-item>` lists all, `<form-todo-item>` is the add form,
`<todo-item index=1>` shows one. Open pages update live (`todo.update` /
`todo.delete` Socket.IO events); data is cached in `sessionStorage`.

```html
<script src="{{ url_for('todo-item.static', filename='socketio-4.1.2.js') }}"></script>
<script src="{{ url_for('todo-item.static', filename='element.js') }}"></script>
<script type="module" src="{{ url_for('todo-item.webcomponent') }}"></script>
<ul-todo-item></ul-todo-item><form-todo-item></form-todo-item>
```

Generated endpoints for base `/todo`: `GET /todo/<index>`, `POST /todo`
(create/update, JSON), `DELETE /todo/<index>`, `GET /todo/all`,
`GET /todo/dump`, `GET /todo.js`. Missing item → JSON 404, non-JSON
POST → JSON 400.

## Server logic is yours

Override `get`, `post` or `delete` on the model for auth, validation, …:

```python
    def delete(cls, index):
        # your checks here
        return super().delete(cls, index)
```

Or serve the API yourself, same scheme, component only:
`Todo.configure_blueprint(external_url='/api/todo')` (see `apiBluePrint`
in [app.py](app.py)).

Examples: [flask-wel-todoapp](https://github.com/playerla/flask-wel-todoapp)
(live: https://flask-wel-todoapp.onrender.com) and [app.py](app.py) here.

## Development

```sh
pip install -e '.[dev]' && pytest
cd tests && npm ci && npm test   # TestCafe browser tests
```

Pull requests welcome. MIT license.
