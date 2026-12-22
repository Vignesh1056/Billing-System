from functools import wraps
from flask import abort, request, redirect, url_for
from flask_login import current_user

def permission_required(module, action='can_view'):
    """
    Decorator to restrict access based on the user's RBAC permissions.
    Checks if the user has the required action permission for a given module.
    """
    def decorator(f):
        @wraps(f)
        def decorated_function(*args, **kwargs):
            if not current_user.is_authenticated:
                return redirect(url_for('auth.login', next=request.url))
            
            from utils.rbac import route_permission
            policy = route_permission(request.endpoint, request.method, request.view_args)
            if policy is None:
                policy = (module, action)
            if not current_user.has_permission(*policy):
                abort(403)
            return f(*args, **kwargs)
        return decorated_function
    return decorator
