import datetime
import hmac
import os
import platform
import shutil
import sys
from pathlib import Path

import bcrypt
import flask
from flask import Blueprint, abort, flash, redirect, render_template, request, session, url_for
from flask_login import current_user, login_required, login_user, logout_user

from app import limiter
from config import settings
from database import Database
from models.log_model import AuditLogModel
from routes.auth import DeveloperUser
from utils.logger import LogManager

logger = LogManager.get_logger("dev_route")
dev_bp = Blueprint("dev", __name__)


def _dev_access_allowed():
    if not settings.DEV_LOGIN_ENABLED:
        abort(404)
    if settings.DEV_ALLOWED_IPS:
        client_ip = request.remote_addr or ""
        if client_ip not in settings.DEV_ALLOWED_IPS:
            logger.warning("Blocked dev access from disallowed IP: %s", client_ip)
            abort(403)


def _verify_dev_credentials(username, password):
    if not settings.DEV_USERNAME or not settings.DEV_PASSWORD_HASH:
        return False
    user_ok = hmac.compare_digest(username or "", settings.DEV_USERNAME)
    try:
        pw_ok = bcrypt.checkpw(
            (password or "").encode("utf-8"),
            settings.DEV_PASSWORD_HASH.encode("utf-8"),
        )
    except (TypeError, ValueError):
        pw_ok = False
    return user_ok and pw_ok


def _read_log_tail(max_lines=200, level_filter="", search_term=""):
    log_path = Path(settings.BASE_DIR) / "logs" / "system.log"
    if not log_path.exists():
        return [], False
    try:
        lines = log_path.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return [], True
    level_upper = (level_filter or "").strip().upper()
    needle = (search_term or "").strip().lower()
    filtered = []
    for line in reversed(lines):
        if level_upper and level_upper not in line.upper():
            continue
        if needle and needle not in line.lower():
            continue
        filtered.append(line)
        if len(filtered) >= max_lines:
            break
    return filtered, True


def _collect_schema_info():
    tables_info = []
    try:
        rows = Database.fetch_all("SHOW FULL TABLES WHERE Table_type = 'BASE TABLE'")
        for row in rows:
            table_name = list(row.values())[0]
            cols = Database.fetch_all(f"SHOW COLUMNS FROM `{table_name}`")
            cnt_row = Database.fetch_one(f"SELECT COUNT(*) AS c FROM `{table_name}`")
            tables_info.append({
                "name": table_name,
                "columns": len(cols),
                "rows": int((cnt_row or {}).get("c", 0)),
            })
        tables_info.sort(key=lambda t: t["name"])
    except Exception as err:
        logger.warning("Dev schema inspector error: %s", err)
    return tables_info


def _folder_stats(path_str):
    p = Path(path_str)
    if not p.exists():
        return {"exists": False, "files": 0, "size_mb": 0.0}
    files = [f for f in p.rglob("*") if f.is_file()]
    total_bytes = sum(f.stat().st_size for f in files)
    return {"exists": True, "files": len(files), "size_mb": round(total_bytes / (1024 * 1024), 2)}


@dev_bp.before_request
def check_dev_gate():
    _dev_access_allowed()


@dev_bp.route("/login", methods=["GET", "POST"])
@limiter.limit("3 per minute", methods=["POST"])
def login():
    if current_user.is_authenticated and getattr(current_user, "is_developer", False):
        return redirect(url_for("dev.console"))

    configured = bool(settings.DEV_USERNAME and settings.DEV_PASSWORD_HASH)
    if request.method == "POST":
        if not configured:
            flash("Developer credentials are not configured in .env.", "danger")
            return render_template("dev_login.html", configured=configured), 503

        username = (request.form.get("username") or "").strip()
        password = request.form.get("password") or ""
        if _verify_dev_credentials(username, password):
            session.clear()
            session.permanent = True
            session["is_dev_session"] = True
            session["dev_login_at"] = datetime.datetime.now().isoformat()
            dev_user = DeveloperUser(settings.DEV_USERNAME)
            login_user(dev_user, remember=False)
            AuditLogModel.log_action(
                None, settings.DEV_USERNAME, "Developer diagnostics login", actor_type="developer"
            )
            return redirect(url_for("dev.console"))

        AuditLogModel.log_action(
            None, username or "unknown", "Failed developer login attempt", actor_type="developer"
        )
        flash("Invalid developer credentials.", "danger")

    return render_template("dev_login.html", configured=configured)


@dev_bp.route("/logout", methods=["POST", "GET"])
@login_required
def logout():
    if getattr(current_user, "is_developer", False):
        AuditLogModel.log_action(
            None, current_user.username, "Developer diagnostics logout", actor_type="developer"
        )
    logout_user()
    session.clear()
    return redirect(url_for("dev.login"))


@dev_bp.route("/")
@dev_bp.route("/console")
@login_required
def console():
    if not getattr(current_user, "is_developer", False):
        abort(403)

    # Enforce short developer session lifetime
    login_at_raw = session.get("dev_login_at")
    if login_at_raw:
        try:
            login_at = datetime.datetime.fromisoformat(login_at_raw)
            if (datetime.datetime.now() - login_at).total_seconds() > settings.DEV_SESSION_MINUTES * 60:
                logout_user()
                session.clear()
                flash("Developer session expired. Please sign in again.", "warning")
                return redirect(url_for("dev.login"))
        except ValueError:
            pass

    tab = (request.args.get("tab") or "health").strip()
    if tab not in ("health", "logs", "schema", "security"):
        tab = "health"

    log_level = (request.args.get("level") or "").strip()
    log_search = (request.args.get("q") or "").strip()

    db_online = Database.check_connection()
    disk = shutil.disk_usage(settings.BASE_DIR)

    # Safe boolean-only env status (NO secret values ever exposed!)
    env_flags = [
        {"key": "DB_HOST", "status": "Configured" if settings.DB_HOST else "Missing"},
        {"key": "DB_PASSWORD", "status": "Configured" if settings.DB_PASSWORD else "Empty"},
        {"key": "SECRET_KEY", "status": "Custom" if settings.SECRET_KEY != "fallback_dev_secret_key_if_env_missing" else "Default (Change!)"},
        {"key": "RAZORPAY_KEYS", "status": "Configured" if (settings.RAZORPAY_KEY_ID and settings.RAZORPAY_KEY_SECRET) else "Missing"},
        {"key": "DEV_ALLOWED_IPS", "status": f"{len(settings.DEV_ALLOWED_IPS)} IP(s)" if settings.DEV_ALLOWED_IPS else "Any (Unrestricted)"},
        {"key": "FLASK_ENV", "status": os.environ.get("FLASK_ENV", "development")},
    ]

    health = {
        "python": sys.version.split()[0],
        "flask": flask.__version__,
        "os": f"{platform.system()} {platform.release()}",
        "db_online": db_online,
        "db_name": settings.DB_NAME,
        "disk_free_gb": round(disk.free / (1024 ** 3), 2),
        "disk_total_gb": round(disk.total / (1024 ** 3), 2),
        "backups": _folder_stats(settings.BACKUPS_DIR),
        "uploads": _folder_stats(os.path.join(settings.BASE_DIR, "uploads")),
        "logs_dir": _folder_stats(os.path.join(settings.BASE_DIR, "logs")),
        "session_limit_min": settings.DEV_SESSION_MINUTES,
        "env_flags": env_flags,
    }

    log_lines, log_exists = _read_log_tail(200, log_level, log_search) if tab == "logs" else ([], True)
    schema_tables = _collect_schema_info() if tab == "schema" else []
    recent_security = []
    if tab == "security":
        recent_security = AuditLogModel.get_filtered_logs(keyword="Failed", limit=100)

    AuditLogModel.log_action(
        None, current_user.username, f"Viewed developer console ({tab})", actor_type="developer"
    )

    return render_template(
        "dev_console.html",
        active_tab=tab,
        health=health,
        log_lines=log_lines,
        log_exists=log_exists,
        log_level=log_level,
        log_search=log_search,
        schema_tables=schema_tables,
        recent_security=recent_security,
        now=datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
    )
