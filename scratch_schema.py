from database import Database

def dump_schema():
    tables = Database.fetch_all('SHOW TABLES')
    for t in tables:
        table_name = list(t.values())[0]
        if table_name in ['sales', 'payments', 'sale_items', 'products', 'customers']:
            print(f'\n--- Table: {table_name} ---')
            columns = Database.fetch_all(f'DESCRIBE {table_name}')
            for c in columns:
                print(f"{c['Field']} ({c['Type']})")

if __name__ == '__main__':
    dump_schema()
