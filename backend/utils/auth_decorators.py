from functools import wraps
from flask import jsonify, request
from flask_jwt_extended import get_jwt_identity
from models import db, User


def admin_required():
    """Decorator to require admin access. Must be used together with @jwt_required() above it."""
    def wrapper(fn):
        @wraps(fn)
        def decorator(*args, **kwargs):
            user_id = get_jwt_identity()
            user = db.session.get(User, user_id)

            # is_super_admin implies is_admin-level access too - previously a
            # true super admin without the is_admin flag set would be wrongly
            # rejected here (found during the 2026-10-13 RBAC audit).
            if not user or not (user.is_admin or getattr(user, 'is_super_admin', False)):
                return jsonify({'error': 'Admin access required'}), 403

            return fn(*args, **kwargs)
        return decorator
    return wrapper


def require_super_admin():
    """Decorator restricting a route to true super admins only (is_super_admin flag) -
    not is_admin, and not any RBAC role/permission, no matter how it's named.

    Used for the System Settings module (user/role/permission management, backups,
    data export, company config): owner-level requested this be developer/owner-only,
    separate from the per-module RBAC system everything else uses. Must be used
    together with @jwt_required() above it."""
    def wrapper(fn):
        @wraps(fn)
        def decorator(*args, **kwargs):
            user_id = get_jwt_identity()
            user = db.session.get(User, user_id)

            if not user or not getattr(user, 'is_super_admin', False):
                return jsonify({'error': 'Super Admin access required'}), 403

            return fn(*args, **kwargs)
        return decorator
    return wrapper


def _get_user_permissions(user):
    """Collect the set of 'module.action' permission names granted to a user via their active roles."""
    perms = set()
    for user_role in user.roles:
        if user_role.role and user_role.role.is_active:
            for role_perm in user_role.role.permissions:
                if role_perm.permission and role_perm.permission.is_active:
                    perms.add(role_perm.permission.name)
    return perms


def has_permission(name):
    """Does the current JWT user hold this permission? Super admin always does."""
    user = db.session.get(User, get_jwt_identity())
    if not user:
        return False
    return bool(getattr(user, 'is_super_admin', False)) or name in _get_user_permissions(user)


def require_permission(*permission_names):
    """Decorator to require one of the given 'module.action' permissions (e.g. 'finance.approve').
    Only Super Admin always passes. Must be used together with @jwt_required() above it.
    Multiple names are OR'd — pass any one of them to allow the request through.

    is_admin intentionally does NOT bypass this check (see models/user.py's column
    comment: "Staff Admin (Admin Produksi, Admin Gudang)" - it was meant to be a
    department-scoped admin flag, not a global RBAC bypass). Before 2026-10-13 it
    bypassed every permission check app-wide, which let a department manager with
    is_admin=true (no is_super_admin) silently access every module regardless of
    their actual role's permissions - confirmed in production for one real user.
    is_admin users now go through the normal role/permission check below like
    everyone else; grant them the right RBAC role/permissions for their scope
    instead of flipping this flag."""
    def wrapper(fn):
        @wraps(fn)
        def decorator(*args, **kwargs):
            user_id = get_jwt_identity()
            user = db.session.get(User, user_id)

            if not user:
                return jsonify({'error': 'User not found'}), 404

            if getattr(user, 'is_super_admin', False):
                return fn(*args, **kwargs)

            user_perms = _get_user_permissions(user)
            from utils.akses import di_luar_jam, model_baru, nama_submenu, periksa
            if di_luar_jam(user):
                return jsonify({'error': 'Di luar jam akses grup Anda'}), 403
            if not periksa(user, any(p in user_perms for p in permission_names)):
                if model_baru(user):
                    menu = nama_submenu(request.method, request.url_rule.rule) if request.url_rule else []
                    return jsonify({
                        'error': 'Grup Anda belum punya hak untuk ini'
                                 + (f": {', '.join(menu[:3])}" if menu else '')
                                 + '. Minta admin mencentangnya di Akses Grup.',
                        'required_permission': permission_names[0] if len(permission_names) == 1 else list(permission_names)
                    }), 403
                # Izin yang kurang DISEBUT di pesannya. "Permission denied"
                # saja membuat yang kena buntu: tidak tahu harus minta apa ke
                # admin, dan admin tidak tahu harus memberi apa (gudang
                # 2026-12-12, layar cuma menampilkan "Permission denied").
                perlu = ' atau '.join(permission_names)
                return jsonify({
                    'error': f'Akun Anda belum punya izin {perlu}. '
                             f'Minta admin menambahkannya ke peran Anda.',
                    'required_permission': permission_names[0] if len(permission_names) == 1 else list(permission_names)
                }), 403

            return fn(*args, **kwargs)
        # Dibaca Beranda Pemilik > Izin ditolak untuk menyebut izin yang kurang.
        decorator._izin_diperlukan = tuple(permission_names)
        return decorator
    return wrapper
