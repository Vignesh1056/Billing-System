from database import Database


def migrate():
    statements = [
        "ALTER TABLE products ADD CONSTRAINT chk_products_stock_nonnegative CHECK (stock_quantity >= 0)",
        "ALTER TABLE products ADD CONSTRAINT chk_products_min_stock_nonnegative CHECK (min_stock >= 0)",
        "ALTER TABLE inventory ADD CONSTRAINT chk_inventory_stock_nonnegative CHECK (current_stock >= 0)",
    ]
    for statement in statements:
        try:
            Database.execute_query(statement)
            print(f"[OK] {statement}")
        except Exception as exc:
            if "Duplicate check constraint" in str(exc) or "duplicate" in str(exc).lower():
                print(f"[SKIP] Constraint already exists")
            else:
                print(f"[WARN] {statement}: {exc}")


if __name__ == "__main__":
    migrate()
