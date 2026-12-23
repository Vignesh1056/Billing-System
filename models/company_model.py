from database import Database
from utils.logger import LogManager

logger = LogManager.get_logger("company_model")

class CompanyModel:
    ALLOWED_COLUMNS = frozenset({
        'company_name', 'tagline', 'owner_name', 'timezone', 'store_name',
        'gst_number', 'pan_number', 'address', 'city', 'state', 'country',
        'pincode', 'phone', 'mobile', 'email', 'website', 'whatsapp_number',
        'invoice_prefix', 'invoice_footer', 'currency_symbol', 'currency_name',
        'bank_details', 'upi_id', 'social_links', 'invoice_layout',
        'invoice_font', 'invoice_primary_color', 'invoice_paper_size',
        'gst_enabled', 'discount_enabled', 'dark_mode_default',
        'payment_methods_enabled', 'theme_colors', 'logo_path',
        'favicon_path', 'qr_code_path', 'employee_prefix',
    })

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
            except (TypeError, ValueError):
                pass
        return res

    @staticmethod
    def update_settings(data):
        """Updates the company settings (assumes ID 1 exists)."""
        filtered = {k: v for k, v in data.items() if k in CompanyModel.ALLOWED_COLUMNS}
        if not filtered:
            return False, "No valid settings fields provided."

        keys = list(filtered.keys())
        values = list(filtered.values())
        
        set_clause = ", ".join([f"`{k}` = %s" for k in keys])
        query = f"UPDATE company_settings SET {set_clause} WHERE id = 1"
        
        try:
            Database.execute_query(query, tuple(values))
            return True, "Success"
        except Exception as e:
            logger.error(f"Error updating company settings: {e}")
            return False, str(e)
