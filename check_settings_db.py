from database import Database

# Get all columns in company_settings
rows = Database.fetch_all(
    'SELECT COLUMN_NAME FROM INFORMATION_SCHEMA.COLUMNS '
    'WHERE TABLE_NAME = %s AND TABLE_SCHEMA = DATABASE() '
    'ORDER BY ORDINAL_POSITION',
    ('company_settings',)
)
print("=== company_settings columns ===")
for r in rows:
    print(" ", r['COLUMN_NAME'])

# Try a test update with all the fields the route sends
test_data = {
    'company_name': 'Test',
    'invoice_layout': 'classic',
    'invoice_font': 'Inter',
    'invoice_primary_color': '#2563EB',
    'invoice_paper_size': 'A4',
}
keys = list(test_data.keys())
values = list(test_data.values())
set_clause = ", ".join([f"{k} = %s" for k in keys])
query = f"UPDATE company_settings SET {set_clause} WHERE id = 1"
print("\n=== Test UPDATE query ===")
print(query)
try:
    Database.execute_query(query, tuple(values))
    print("SUCCESS")
except Exception as e:
    print("ERROR:", e)
