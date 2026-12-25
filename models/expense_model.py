from database import Database
from utils.tenant import scoped_where_sql, stamp_insert_tenant

class ExpenseModel:
    """Manages shop overhead expenses and grouping expense categories."""

    # Expense Categories
    @staticmethod
    def get_categories():
        """Fetches all expense category definitions within the current company."""
        tc, tp = scoped_where_sql("expense_categories")
        return Database.fetch_all(f"SELECT * FROM expense_categories WHERE 1=1{tc} ORDER BY name ASC", tuple(tp))

    @staticmethod
    def add_category(name, description=""):
        """Adds a category to categorize shop expenses."""
        cols, vals = stamp_insert_tenant("expense_categories", ["name", "description"], [name, description])
        return Database.execute_query(f"INSERT INTO expense_categories ({', '.join(f'`{c}`' for c in cols)}) VALUES ({', '.join(['%s'] * len(cols))})", tuple(vals))

    @staticmethod
    def delete_category(category_id):
        """Removes a categorizing label."""
        query = "DELETE FROM expense_categories WHERE id = %s"
        return Database.execute_query(query, (category_id,)) >= 0

    # Expenses CRUD
    @staticmethod
    def create_expense(category_id, amount, description, expense_date, created_by):
        """Records an expense transaction stamped with company & branch."""
        cols, vals = stamp_insert_tenant(
            "expenses",
            ["category_id", "amount", "description", "expense_date", "created_by"],
            [category_id, amount, description, expense_date, created_by],
            include_branch=True,
        )
        return Database.execute_query(
            f"INSERT INTO expenses ({', '.join(f'`{c}`' for c in cols)}) VALUES ({', '.join(['%s'] * len(cols))})",
            tuple(vals),
        )

    @staticmethod
    def get_all_expenses(search_term=None, category_id=None, start_date=None, end_date=None):
        """Fetches expense receipts scoped by company & branch."""
        tc, tp = scoped_where_sql("expenses", alias="e", include_branch=True)
        query = f"""
            SELECT e.*, ec.name as category_name, u.username as staff_name
            FROM expenses e
            LEFT JOIN expense_categories ec ON e.category_id = ec.id
            LEFT JOIN users u ON e.created_by = u.id
            WHERE 1=1{tc}
        """
        params = list(tp)
        if search_term:
            query += " AND e.description LIKE %s"
            params.append(f"%{search_term}%")
            
        if category_id:
            query += " AND e.category_id = %s"
            params.append(category_id)
            
        if start_date and end_date:
            query += " AND e.expense_date BETWEEN %s AND %s"
            params.extend([start_date, end_date])
            
        query += " ORDER BY e.expense_date DESC"
        return Database.fetch_all(query, tuple(params))

    @staticmethod
    def delete_expense(expense_id):
        """Deletes an expense receipt."""
        query = "DELETE FROM expenses WHERE id = %s"
        return Database.execute_query(query, (expense_id,)) >= 0
