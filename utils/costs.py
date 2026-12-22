from collections.abc import Mapping


COST_FIELDS = {
    "purchase_price", "supplier_price", "cost_price", "margin", "profit",
    "total_profit", "stock_value", "total_stock_value", "cost",
}


def redact_cost_fields(value):
    if isinstance(value, Mapping):
        return {
            key: redact_cost_fields(item)
            for key, item in value.items()
            if key not in COST_FIELDS
        }
    if isinstance(value, list):
        return [redact_cost_fields(item) for item in value]
    if isinstance(value, tuple):
        return tuple(redact_cost_fields(item) for item in value)
    return value


def for_user(value, user, module):
    if user.has_permission(module, "can_view_cost"):
        return value
    return redact_cost_fields(value)
