from database import Database

class ExpenseModel:
    """Manages shop overhead expenses and grouping expense categories."""

    # Expense Categories
    @staticmethod
    def get_categories():
        """Fetches all expense category definitions."""
        query = "SELECT * FROM expense_categories ORDER BY name ASC"
        return Database.fetch_all(query)

    @staticmethod
    def add_category(name, description=""):
        """Adds a category to categorize shop expenses."""
        query = "INSERT INTO expense_categories (name, description) VALUES (%s, %s)"
        try:
            return Database.execute_query(query, (name, description))
        except Exception as e:
            raise e

    @staticmethod
    def delete_category(category_id):
        """Removes a categorizing label."""
        query = "DELETE FROM expense_categories WHERE id = %s"
        return Database.execute_query(query, (category_id,)) >= 0

    # Expenses CRUD
    @staticmethod
    def create_expense(category_id, amount, description, expense_date, created_by):
        """Records an expense transaction."""
        query = """
            INSERT INTO expenses (category_id, amount, description, expense_date, created_by)
            VALUES (%s, %s, %s, %s, %s)
        """
        try:
            return Database.execute_query(query, (category_id, amount, description, expense_date, created_by))
        except Exception as e:
            raise e

    @staticmethod
    def get_all_expenses(search_term=None, category_id=None, start_date=None, end_date=None):
        """Fetches expense receipts based on search filters."""
        query = """
            SELECT e.*, ec.name as category_name, u.username as staff_name
            FROM expenses e
            LEFT JOIN expense_categories ec ON e.category_id = ec.id
            LEFT JOIN users u ON e.created_by = u.id
            WHERE 1=1
        """
        params = []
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
