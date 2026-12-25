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

    @classmethod
    def get_settings(cls, company_id=None):
        """Fetches company settings scoped by company_id when migrated."""
        existing_cols = cls._get_existing_columns()
        if company_id is None:
            try:
                from flask_login import current_user
                if current_user and getattr(current_user, "is_authenticated", False):
                    company_id = getattr(current_user, "company_id", None)
            except RuntimeError:
                pass
        if company_id and "company_id" in existing_cols:
            res = Database.fetch_one(
                "SELECT * FROM company_settings WHERE company_id = %s ORDER BY id ASC LIMIT 1",
                (int(company_id),),
            )
            if not res:
                res = Database.fetch_one("SELECT * FROM company_settings ORDER BY id ASC LIMIT 1")
        else:
            res = Database.fetch_one("SELECT * FROM company_settings ORDER BY id ASC LIMIT 1")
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

    _actual_columns_cache = None

    @classmethod
    def _get_existing_columns(cls):
        if cls._actual_columns_cache is None:
            try:
                rows = Database.fetch_all("SHOW COLUMNS FROM `company_settings`")
                cls._actual_columns_cache = {r["Field"] for r in rows if "Field" in r}
            except Exception as e:
                logger.warning(f"Could not inspect company_settings columns: {e}")
                cls._actual_columns_cache = set()
        return cls._actual_columns_cache

    @staticmethod
    def update_settings(data, company_id=None):
        """Updates the company settings (scoped by company_id and intersected with actual DB columns)."""
        existing_cols = CompanyModel._get_existing_columns()
        if company_id is None:
            try:
                from flask_login import current_user
                if current_user and getattr(current_user, "is_authenticated", False):
                    company_id = getattr(current_user, "company_id", None)
            except RuntimeError:
                pass
        if existing_cols:
            filtered = {
                k: v for k, v in data.items()
                if k in CompanyModel.ALLOWED_COLUMNS and k in existing_cols
            }
        else:
            filtered = {k: v for k, v in data.items() if k in CompanyModel.ALLOWED_COLUMNS}
        if not filtered:
            return False, "No valid settings fields provided."

        keys = list(filtered.keys())
        values = list(filtered.values())
        
        set_clause = ", ".join([f"`{k}` = %s" for k in keys])
        if company_id and "company_id" in existing_cols:
            query = f"UPDATE company_settings SET {set_clause} WHERE company_id = %s"
            values.append(int(company_id))
        else:
            query = f"UPDATE company_settings SET {set_clause} WHERE id = 1"
        
        try:
            Database.execute_query(query, tuple(values))
            return True, "Success"
        except Exception as e:
            logger.error(f"Error updating company settings: {e}")
            return False, str(e)
