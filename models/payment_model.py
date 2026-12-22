from database import Database
from utils.logger import LogManager

logger = LogManager.get_logger("payment_model")

class PaymentModel:
    @staticmethod
    def add_payment(sale_id, amount, payment_mode, transaction_id=None, status='Completed'):
        query = """
            INSERT INTO payments (sale_id, amount, payment_mode, transaction_id, status)
            VALUES (%s, %s, %s, %s, %s)
        """
        try:
            return Database.execute_query(query, (sale_id, amount, payment_mode, transaction_id, status))
        except Exception as e:
            logger.error(f"Error adding payment: {e}")
            return None

    @staticmethod
    def get_payments_by_sale(sale_id):
        query = "SELECT * FROM payments WHERE sale_id = %s ORDER BY payment_date DESC"
        return Database.fetch_all(query, (sale_id,))
