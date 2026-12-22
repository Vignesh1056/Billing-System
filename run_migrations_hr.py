import mysql.connector
from config import settings


def ensure_unique_index(cursor, table, index_name, columns):
    cursor.execute("SHOW INDEX FROM `{}`".format(table))
    indexes = {}
    for row in cursor.fetchall():
        if row[2] not in indexes:
            indexes[row[2]] = []
        indexes[row[2]].append((row[3], row[4], row[1]))

    for index_columns in indexes.values():
        ordered = [column for _, column, _ in sorted(index_columns)]
        if ordered == columns and all(non_unique == 0 for _, _, non_unique in index_columns):
            return

    column_sql = ", ".join("`{}`".format(column) for column in columns)
    cursor.execute(
        "SELECT 1 FROM `{}` WHERE {} GROUP BY {} HAVING COUNT(*) > 1 LIMIT 1".format(
            table,
            " AND ".join("`{}` IS NOT NULL".format(column) for column in columns),
            column_sql
        )
    )
    if cursor.fetchone():
        raise RuntimeError(
            "Cannot add {}: existing duplicate rows must be resolved first.".format(index_name)
        )

    cursor.execute(
        "ALTER TABLE `{}` ADD UNIQUE KEY `{}` ({})".format(table, index_name, column_sql)
    )
    print("Added unique index {} on {}.".format(index_name, table))


def run_migration():
    conn = None
    cursor = None
    try:
        conn = mysql.connector.connect(
            host=settings.DB_HOST,
            user=settings.DB_USER,
            password=settings.DB_PASSWORD,
            port=settings.DB_PORT,
            database=settings.DB_NAME
        )
        cursor = conn.cursor()
        ensure_unique_index(cursor, "employees", "employee_id", ["employee_id"])
        ensure_unique_index(cursor, "attendance", "employee_date", ["employee_id", "date"])
        ensure_unique_index(cursor, "payroll", "employee_pay_period", ["employee_id", "year", "month"])
        cursor.execute("UPDATE payroll SET status = 'Pending' WHERE status = 'Unpaid'")
        conn.commit()
        print("HR migration complete.")
    except Exception as e:
        if conn:
            conn.rollback()
        print("HR migration failed: {}".format(e))
        raise
    finally:
        if cursor:
            cursor.close()
        if conn:
            conn.close()


if __name__ == "__main__":
    run_migration()
