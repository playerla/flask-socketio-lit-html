"""Create simple statefull lit-html webcomponent backed with Sqlalchemy.

    Example:
        >>> # ... Init flask app and webcomponent extension ...
        >>> class User(db.Moel):
        >>>     username = db.Column(db.String(80), nullable=False)
        >>> # ... Flask app and extensions setup ...
        in html template: <user-item index=1></user-item>
"""
from flask import render_template, request, jsonify, Blueprint, Flask, Response
from flask_sqlalchemy import SQLAlchemy
from flask_sqlalchemy.model import Model
import sqlalchemy as sa
from sqlalchemy.orm import declared_attr
from sqlalchemy.pool import QueuePool
import hashlib
import queue
import threading
import uuid


class FlaskWelApp(Flask):
    def __init__(self, __name__):
        super(FlaskWelApp, self).__init__(__name__)
        # Default to an in-memory database. Shared-cache (not plain
        # :memory:, whose StaticPool shares one connection across
        # threads and corrupts under a threaded server): each thread
        # gets its own connection to the same in-memory database.
        # Unique name so separate apps in one process stay isolated.
        if 'SQLALCHEMY_DATABASE_URI' not in self.config:
            self.config['SQLALCHEMY_DATABASE_URI'] = (
                f'sqlite:///file:wel-{uuid.uuid4().hex}'
                '?mode=memory&cache=shared&uri=true')
            # Explicit pool: keeps a connection (and thus the
            # in-memory database) alive, one per concurrent thread.
            self.config.setdefault('SQLALCHEMY_ENGINE_OPTIONS',
                                   {'poolclass': QueuePool,
                                    'connect_args':
                                        {'check_same_thread': False}})
        db.init_app(self)
        with self.app_context():
            db.create_all()
        init_webcomponent(self)

    def runApp(self, **kwargs):
        # Threaded: each SSE stream holds its request thread while open.
        kwargs.setdefault('threaded', True)
        self.run(**kwargs)


# One SSE stream per app, shared by every model: a page with several
# components opens a single EventSource, and event names
# (<element>.update/.delete) carry the model, as Socket.IO rooms did not.
# Transport is server -> browser only; writes stay REST, so no socket
# library is needed. Each subscriber gets a queue; publishing never
# blocks the writer on a slow browser. Queues are unbounded: events
# are tiny (an index) and a dead client is dropped at the next
# heartbeat write, so at tens of users this cannot grow meaningfully.
# Subscribers live in this process: run one worker (see README/PR);
# scaling the DB/API out is the developer's side.
_subscribers = set()
_subscribers_lock = threading.Lock()


def _publish(event, index):
    with _subscribers_lock:
        subscribers = list(_subscribers)
    for subscriber in subscribers:
        subscriber.put((event, index))


def _events():
    subscriber = queue.Queue()
    with _subscribers_lock:
        _subscribers.add(subscriber)
    try:
        yield ': connected\n\n'
        while True:
            try:
                event, index = subscriber.get(timeout=30)
            except queue.Empty:
                # Heartbeat comment: keeps proxies from closing the
                # idle stream and lets dead clients surface on write.
                yield ': heartbeat\n\n'
            else:
                yield f'event: {event}\ndata: {index}\n\n'
    finally:
        with _subscribers_lock:
            _subscribers.discard(subscriber)


def init_webcomponent(app, sqlAlchemydb=None):
    """Init webcomponent with external dependancies

    Args:
        app (Flask): Init webcomponent with App.config values
        sqlAlchemydb (SQLAlchemy): Your database storing webcomponent state has to be
            instanciated with SQLAlchemy(app, model_class=IndexModel).

    Registers the shared SSE stream at /webcomponent-events.

    App code can listen too, e.g. to refresh a table:
        const events = new EventSource("/webcomponent-events");
        events.addEventListener("todo.update", e => { ... });
    e.data is the item index. Components already share one stream
    per page; an app listener opening its own is fine at this scale.
    """
    global db, config
    db = sqlAlchemydb or db
    app.config.setdefault('WEBCOMPONENT_LIGHT_DOM', 'false')
    config = app.config
    if 'webcomponent_events' not in app.view_functions:
        app.add_url_rule('/webcomponent-events',
                         endpoint='webcomponent_events',
                         view_func=lambda: Response(
                             _events(), mimetype='text/event-stream',
                             headers={'Cache-Control': 'no-cache',
                                      # Disable proxy buffering (nginx).
                                      'X-Accel-Buffering': 'no'}))


# https://flask-sqlalchemy.palletsprojects.com/en/2.x/customizing/
class IndexModel(Model):
    """Webcomponent base class with an Integer index as primary key"""
    __abstract__ = True

    @classmethod
    def configure_blueprint(cls, base_url=None, component_name=None, template=None, external_url=None):
        """ Configure element

        Configure the element with convenient default values.

        Args:
            base_url (String): API endpoint for the component. Default to /classname
            component_name (String): the registered html tag name. Default to classname (lowercase)
            template (String): Template name for the webcomponents. Default to classname.html
            external_url (String): External url for the API. Same Resource Scheme required. Default to internal ``base_url``

        Returns blueprint for flask

        """
        cls.__element_name = cls.__name__.lower()
        if base_url is None:
            base_url = '/'+cls.__element_name
        if component_name is None:
            component_name = cls.__element_name+'-item'
        if template is None:
            template = cls.__element_name+'.html'
        blueprint = Blueprint(component_name, __name__,
                              template_folder='webcomponent_templates',
                              static_folder='webcomponents_static')
        environment = {
            # Variable for the webcomponent_base.js
            'ioupdate': cls.__element_name+'.update',
            'iodelete': cls.__element_name+'.delete',
            'component_name': component_name,
            'base_url': external_url or base_url,
            'properties': [c.name for c in cls.__table__.columns],
            'template': template,
        }
        blueprint.add_url_rule(base_url+'.js', view_func=cls.webcomponent, defaults=environment)
        if not external_url:
            blueprint.add_url_rule(base_url+'/<int:index>', view_func=cls.get,
                                defaults={'cls': cls})
            blueprint.add_url_rule(base_url, view_func=cls.post,
                                defaults={'cls': cls}, methods=['POST'])
            blueprint.add_url_rule(base_url+'/<int:index>', view_func=cls.delete,
                                defaults={'cls': cls}, methods=['DELETE'])
            blueprint.add_url_rule(base_url+'/all', view_func=cls.get_all,
                                defaults={'cls': cls})
            blueprint.add_url_rule(base_url+'/dump', view_func=cls.dump,
                                defaults={'cls': cls})
        return blueprint

    @declared_attr
    def index(cls):
        """Define the index primary key"""
        for base in cls.__mro__[1:-1]:
            if getattr(base, '__table__', None) is not None:
                type = sa.ForeignKey(base.index)
                break
        else:
            type = sa.Integer
        return sa.Column(type, primary_key=True)

    def webcomponent(**env):
        """Send the webcomponent.js dependancies"""
        return _cached_template(env['template'], **env)

    # https://stackoverflow.com/a/11884806
    def _asdict(self):
        return {c.name: getattr(self, c.name) for c in self.__table__.columns}

    def get(cls, index):
        """Return webcomponent instance value as json. HTTP GET."""
        item = db.session.query(cls).filter(cls.index == index).first()
        return item._asdict() if item else (jsonify(error="Not found"), 404)

    def emit_update(self):
        """Publish <element>.update(index) to SSE subscribers"""
        _publish(str(type(self).__element_name)+'.update', self.index)

    def post(cls):
        """Save webcomponent instance value from json. HTTP POST. Emit update signal"""
        data = request.get_json(silent=True)
        if data is None:
            return jsonify(error="Expected a JSON body"), 400
        item = db.session.merge(cls(**data))
        db.session.commit()
        item.emit_update()
        return jsonify(index=item.index)

    def emit_delete(self):
        """Publish <element>.delete(index) to SSE subscribers"""
        _publish(str(type(self).__element_name)+'.delete', self.index)

    def delete(cls, index):
        """Delete webcomponent instance with index index. Emit delete signal"""
        import sys
        print('cls', cls)
        item = db.session.query(cls).filter(cls.index == index).first()
        if item is None:
            return jsonify(error="Not found"), 404
        db.session.delete(item)
        db.session.commit()
        item.emit_delete()
        return jsonify(index=index)

    def get_all(cls):
        """Return all index as `{'items': [list of indexes]}`"""
        return {'items': [columns[0] for columns in db.session.query(cls.index).all()]}

    def dump(cls):
        """Return all index as `{'items': [list of item]}`"""
        return {'items': [item._asdict() for item in db.session.query(cls).all()]}

def _cached_template(template_file, **env):
    body = render_template(template_file, **env)
    # Opinionated caching: no-cache + content-hash ETag. Browsers may
    # store the component but must revalidate, so template changes show
    # up on the next page load (304 when unchanged). No config knobs.
    etag = '"'+hashlib.sha256(body.encode('utf-8')).hexdigest()+'"'
    headers = {
        'Cache-Control': 'no-cache',
        'Etag': etag,
    }
    if request.headers.get('If-None-Match') == etag:
        return Response(status=304, headers=headers)
    headers['Content-Type'] = "text/javascript; charset=utf-8"
    return body, headers

db = SQLAlchemy(model_class=IndexModel)
config = None
