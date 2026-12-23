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
from flask_socketio import SocketIO
import hashlib
import uuid


class FlaskWelApp(Flask):
    def __init__(self, __name__, cors_allowed_origins=[]):
        super(FlaskWelApp, self).__init__(__name__)
        self.appIO = get_socketio()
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
        global socketio
        if socketio is None:
            socketio = SocketIO(self, cors_allowed_origins=cors_allowed_origins)
        self.appIO = socketio
        init_webcomponent(self)

    def runApp(self, **kwargs):
        self.appIO.run(self, **kwargs)


def init_webcomponent(app, sqlAlchemydb=None, socket_io=None):
    """Init webcomponent with external dependancies

    sqlAlchemydb store object state, and socket_io allows efficient
    communication between browser and flask's webcomponent REST API

    Args:
        app (Flask): Init webcomponent with App.config values
        sqlAlchemydb (SQLAlchemy): Your database storing webcomponent state has to be
            instanciated with SQLAlchemy(app, model_class=IndexModel).
        socket_io (SocketIO): The streaming object instance.

    """
    global socketio, db, config
    socketio = socket_io or socketio or SocketIO(app)
    db = sqlAlchemydb or db
    app.config.setdefault('WEBCOMPONENT_LIGHT_DOM', 'false')
    config = app.config


# https://flask-sqlalchemy.palletsprojects.com/en/2.x/customizing/
class IndexModel(Model):
    """Webcomponent base class with an Integer index as primary key"""
    __abstract__ = True

    # Optional developer hooks: define before_create / before_update /
    # before_delete methods on a model to mutate the item before it is
    # saved (or deleted), or return False to veto with a 403 JSON
    # error. This is where the developer's own auth/validation lives;
    # the framework imposes none. Unset (None) = current behaviour.
    before_create = None
    before_update = None
    before_delete = None
    # Optional allowlist of fields exposed by the API and component
    # (index is always included). None = all columns, as before.
    # Fields outside the list are neither returned nor writable;
    # posting them is ignored, so Item.set() round-trips still work.
    fields = None

    @classmethod
    def _fields(cls):
        columns = [c.name for c in cls.__table__.columns]
        if cls.fields is None:
            return columns
        return ['index'] + [f for f in cls.fields
                            if f != 'index' and f in columns]

    def _vetoed(self, hook_name):
        hook = getattr(self, hook_name)
        return hook is not None and hook() is False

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
            'properties': cls._fields(),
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
        return {name: getattr(self, name)
                for name in type(self)._fields()}

    def get(cls, index):
        """Return webcomponent instance value as json. HTTP GET."""
        item = db.session.query(cls).filter(cls.index == index).first()
        return item._asdict() if item else _error('Not found', 404)

    def emit_update(self):
        """emit Webcomponent.update(index) SocketIO signal"""
        socketio.emit(str(type(self).__element_name)+'.update', self.index)

    def post(cls):
        """Save webcomponent instance value from json. HTTP POST. Emit update signal"""
        data = request.get_json(silent=True)
        if not isinstance(data, dict):
            return _error('JSON object expected', 400)
        data = {k: v for k, v in data.items() if k in cls._fields()}
        existing = None
        if data.get('index') is not None:
            existing = db.session.query(cls).filter(
                cls.index == data['index']).first()
        if existing:
            # Apply only posted fields: unposted (e.g. non-allowlisted
            # or hook-set) columns keep their stored values.
            item = existing
            for key, value in data.items():
                if key != 'index':
                    setattr(item, key, value)
        else:
            item = cls(**data)
            db.session.add(item)
        hook = 'before_update' if existing else 'before_create'
        if item._vetoed(hook):
            db.session.rollback()
            return _error(f'Rejected by {hook}', 403)
        db.session.commit()
        item.emit_update()
        return jsonify(index=item.index)

    def emit_delete(self):
        """emit Webcomponent.delete(index) SocketIO signal"""
        socketio.emit(str(type(self).__element_name)+'.delete', self.index)

    def delete(cls, index):
        """Delete webcomponent instance with index index. Emit delete signal"""
        item = db.session.query(cls).filter(cls.index == index).first()
        if item is None:
            return _error('Not found', 404)
        if item._vetoed('before_delete'):
            db.session.rollback()
            return _error('Rejected by before_delete', 403)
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

def _error(message, status):
    """Consistent JSON error shape for the API routes."""
    return jsonify(error=message), status


def get_socketio():
    return socketio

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

socketio = None
db = SQLAlchemy(model_class=IndexModel)
config = None
