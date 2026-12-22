from database import Database
from utils.logger import LogManager

logger = LogManager.get_logger("company_model")

class CompanyModel:
    @staticmethod
    def get_settings():
        """Fetches the global company settings."""
        query = "SELECT * FROM company_settings ORDER BY id ASC LIMIT 1"
        res = Database.fetch_one(query)
        # If somehow empty, return a default dict to avoid NoneType errors
        if not res:
            return {
                'company_name': 'Company Name',
                'store_name': 'Main Store',
                'currency_symbol': '₹',
                'logo_path': None,
                'employee_prefix': 'EMP'
            }
        
        # Ensure employee_prefix is always present even if DB is old but row exists
        if res and 'employee_prefix' not in res:
            res['employee_prefix'] = 'EMP'
        elif res and not res.get('employee_prefix'):
            res['employee_prefix'] = 'EMP'
        
        if res and res.get('theme_colors'):
            import json
            try:
                if isinstance(res['theme_colors'], str):
                    res['theme_colors'] = json.loads(res['theme_colors'])
            except:
                pass
        return res

    @staticmethod
    def update_settings(data):
        """Updates the company settings (assumes ID 1 exists)."""
        # Build the update query dynamically based on dict keys
        keys = list(data.keys())
        values = list(data.values())
        
        set_clause = ", ".join([f"{k} = %s" for k in keys])
        query = f"UPDATE company_settings SET {set_clause} WHERE id = 1"
        
        try:
            Database.execute_query(query, tuple(values))
            return True, "Success"
        except Exception as e:
            logger.error(f"Error updating company settings: {e}")
            return False, str(e)
