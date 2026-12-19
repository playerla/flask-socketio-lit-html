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
from flask_socketio import SocketIO
import time


class FlaskWelApp(Flask):
    def __init__(self, __name__, cors_allowed_origins=None, database_uri=None):
        super(FlaskWelApp, self).__init__(__name__)
        if database_uri is not None:
            self.config['SQLALCHEMY_DATABASE_URI'] = database_uri
        # Default to an in-memory database, as before. Applications that
        # need persistence pass database_uri or use init_webcomponent()
        # with their own Flask app and SQLAlchemy instance.
        self.config.setdefault(
            'SQLALCHEMY_DATABASE_URI', 'sqlite:///:memory:')
        db.init_app(self)
        with self.app_context():
            db.create_all()
        global socketio
        socketio = SocketIO(
            self, cors_allowed_origins=cors_allowed_origins or [])
        self.appIO = socketio
        init_webcomponent(self, socket_io=socketio)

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
    app.config.setdefault('WEBCOMPONENT_CACHE_MAX_AGE', '3600')
    app.config.setdefault('WEBCOMPONENT_ETAG', '"'+str(time.time())+'"')
    config = app.config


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
        template_is_default = template is None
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
            'template_is_default': template_is_default,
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
                column_type = sa.ForeignKey(base.index)
                break
        else:
            column_type = sa.Integer
        return sa.Column(column_type, primary_key=True)

    def webcomponent(**env):
        """Send the webcomponent.js dependancies"""
        return _cached_template(env['template'], **env)

    # https://stackoverflow.com/a/11884806
    def _asdict(self):
        return {c.name: getattr(self, c.name) for c in self.__table__.columns}

    def get(cls, index):
        """Return webcomponent instance value as json. HTTP GET."""
        item = db.session.query(cls).filter(cls.index == index).first()
        return item._asdict() if item else ("Not found", 404)

    def emit_update(self):
        """emit Webcomponent.update(index) SocketIO signal"""
        if socketio is not None:
            socketio.emit(
                str(type(self).__element_name)+'.update', self.index)

    def post(cls):
        """Save webcomponent instance value from json. HTTP POST. Emit update signal"""
        payload = request.get_json(silent=True)
        if not isinstance(payload, dict):
            return jsonify(error='expected a JSON object'), 400
        # Only model columns are accepted; unknown keys are ignored so a
        # client payload cannot set arbitrary attributes on the model.
        # Authentication and authorization remain the application's job:
        # protect these routes in your app (e.g. with Flask-Login or a
        # blueprint before_request hook) if they must not be public.
        columns = {c.name for c in cls.__table__.columns}
        values = {k: v for k, v in payload.items() if k in columns}
        item = db.session.merge(cls(**values))
        db.session.commit()
        item.emit_update()
        return jsonify(index=item.index)

    def emit_delete(self):
        """emit Webcomponent.delete(index) SocketIO signal"""
        if socketio is not None:
            socketio.emit(
                str(type(self).__element_name)+'.delete', self.index)

    def delete(cls, index):
        """Delete webcomponent instance with index index. Emit delete signal"""
        item = db.session.query(cls).filter(cls.index == index).first()
        if item is None:
            return jsonify(error='not found'), 404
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

def get_socketio():
    global socketio
    return socketio

def _cached_template(template_file, **env):
    from flask import current_app
    app_config = config if config is not None else current_app.config
    etag = app_config.get('WEBCOMPONENT_ETAG')
    if etag and request.headers.get('If-None-Match') == etag:
        return Response(status=304)
    headers = {
        'Content-Type': "text/javascript; charset=utf-8",
        'Cache-Control': "public, max-age=" + str(
            app_config.get('WEBCOMPONENT_CACHE_MAX_AGE', '3600')),
    }
    if etag:
        headers['Etag'] = etag
    from jinja2 import TemplateNotFound
    try:
        return render_template(template_file, **env), headers
    except TemplateNotFound:
        # Zero-config path for backend developers: with no custom
        # <classname>.html template, serve the base component as-is.
        # An explicitly named template that is missing still errors.
        if env.get('template_is_default'):
            return render_template('webcomponent_base.js', **env), headers
        raise

socketio = None
db = SQLAlchemy(model_class=IndexModel)
config = None
