"""Tenant (company & branch/location) scoping helpers."""

from flask_login import current_user

_columns_cache = {}
_default_branch_cache = {}


def clear_tenant_cache():
    _columns_cache.clear()
    _default_branch_cache.clear()


def table_has_column(table_name, col_name):
    """Cached check for whether `table_name` contains `col_name` (safe pre-migration)."""
    if table_name not in _columns_cache:
        try:
            from database import Database
            rows = Database.fetch_all(f"SHOW COLUMNS FROM `{table_name}`")
            _columns_cache[table_name] = {r["Field"] for r in rows if "Field" in r}
        except Exception:
            _columns_cache[table_name] = set()
    return col_name in _columns_cache[table_name]


def current_company_id(default=1):
    """Returns the authenticated user's company_id (never trusts raw request input)."""
    try:
        if current_user and getattr(current_user, "is_authenticated", False):
            cid = getattr(current_user, "company_id", None)
            if cid is not None and str(cid).isdigit():
                return int(cid)
    except RuntimeError:
        pass
    return default


def current_branch_id():
    """Returns the authenticated user's assigned branch_id, or None for all-branch access."""
    try:
        if current_user and getattr(current_user, "is_authenticated", False):
            bid = getattr(current_user, "branch_id", None)
            if bid is not None and str(bid).isdigit():
                return int(bid)
    except RuntimeError:
        pass
    return None


def default_branch_id_for_company(company_id):
    """Returns the Head Office (or first active) branch_id for a company."""
    cid = int(company_id)
    if cid not in _default_branch_cache:
        try:
            from database import Database
            row = Database.fetch_one(
                "SELECT id FROM branches WHERE company_id = %s AND status = 'Active' "
                "ORDER BY is_head_office DESC, id ASC LIMIT 1",
                (cid,),
            )
            _default_branch_cache[cid] = int(row["id"]) if row and row.get("id") else None
        except Exception:
            _default_branch_cache[cid] = None
    return _default_branch_cache[cid]


def resolve_branch_filter(requested_branch_id=None):
    """
    Resolves the effective branch filter for queries:
    - Branch-assigned users are ALWAYS locked to their own branch_id.
    - All-branch users (branch_id=None) may filter by a requested branch_id or view all.
    """
    assigned = current_branch_id()
    if assigned is not None:
        return assigned
    if requested_branch_id is not None and str(requested_branch_id).isdigit():
        return int(requested_branch_id)
    return None


def resolve_write_branch_id(requested_branch_id=None, default_branch_id=None):
    """Resolves the branch_id to stamp onto newly saved transactional records."""
    assigned = current_branch_id()
    if assigned is not None:
        return assigned
    if requested_branch_id is not None and str(requested_branch_id).isdigit():
        return int(requested_branch_id)
    return default_branch_id


def tenant_where_clause(alias="", company_id=None, branch_id=None, has_company_col=True, has_branch_col=False):
    """Builds parameterized (sql_snippet, params) for company_id and optional branch_id."""
    prefix = f"{alias}." if alias else ""
    parts = []
    params = []
    if has_company_col and company_id is not None:
        parts.append(f"{prefix}company_id = %s")
        params.append(int(company_id))
    if has_branch_col and branch_id is not None:
        parts.append(f"{prefix}branch_id = %s")
        params.append(int(branch_id))
    if not parts:
        return "", []
    return " AND " + " AND ".join(parts), params


def scoped_where_sql(table_name, alias="", company_id=None, branch_id=None, include_branch=False):
    """Schema-safe tenant WHERE fragment (' AND ...', params) for reads."""
    cid = company_id if company_id is not None else current_company_id()
    has_c = table_has_column(table_name, "company_id")
    has_b = include_branch and table_has_column(table_name, "branch_id")
    bid = resolve_branch_filter(branch_id) if has_b else None
    return tenant_where_clause(
        alias=alias,
        company_id=cid,
        branch_id=bid,
        has_company_col=has_c,
        has_branch_col=has_b,
    )


def stamp_insert_tenant(table_name, columns, values, company_id=None, branch_id=None, include_branch=False):
    """Appends company_id (and optional branch_id) onto INSERT column/value lists when columns exist."""
    cols = list(columns)
    vals = list(values)
    cid = company_id if company_id is not None else current_company_id()
    if table_has_column(table_name, "company_id") and "company_id" not in cols:
        cols.append("company_id")
        vals.append(int(cid))
    if include_branch and table_has_column(table_name, "branch_id") and "branch_id" not in cols:
        bid = resolve_write_branch_id(branch_id)
        if bid is None:
            bid = default_branch_id_for_company(cid)
        if bid is not None:
            cols.append("branch_id")
            vals.append(int(bid))
    return cols, vals
