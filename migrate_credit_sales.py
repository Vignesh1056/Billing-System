import mysql.connector

from database import Database
from utils.logger import LogManager


logger = LogManager.get_logger("migrate_credit_sales")

KNOWN_PAYMENT_METHODS = (
    'Credit Sale', 'Cash', 'UPI', 'Credit Card', 'Debit Card',
    'Card', 'Cheque', 'Bank Transfer', 'Multiple', 'Razorpay'
)


def run_migration():
    if not Database.initialize():
        raise RuntimeError("Could not initialize the database connection pool.")

    conn = Database.get_connection()
    cursor = conn.cursor()
    try:
        cursor.execute("SHOW COLUMNS FROM sales LIKE %s", ('is_credit_sale',))
        if not cursor.fetchone():
            cursor.execute(
                "ALTER TABLE sales ADD COLUMN is_credit_sale TINYINT(1) NOT NULL DEFAULT 0"
            )
            logger.info("Added sales.is_credit_sale.")

        cursor.execute("SHOW COLUMNS FROM sales LIKE %s", ('credit_due_date',))
        if not cursor.fetchone():
            cursor.execute("ALTER TABLE sales ADD COLUMN credit_due_date DATE NULL")
            logger.info("Added sales.credit_due_date.")

        cursor.execute("SHOW COLUMNS FROM payments LIKE %s", ('idempotency_key',))
        if not cursor.fetchone():
            cursor.execute(
                "ALTER TABLE payments ADD COLUMN idempotency_key VARCHAR(64) NULL"
            )
            logger.info("Added payments.idempotency_key.")

        cursor.execute(
            "SHOW INDEX FROM payments WHERE Key_name = %s",
            ('uq_payments_idempotency_key',)
        )
        if not cursor.fetchone():
            cursor.execute(
                "ALTER TABLE payments ADD UNIQUE KEY uq_payments_idempotency_key (idempotency_key)"
            )
            logger.info("Added unique payment idempotency index.")

        method_placeholders = ', '.join(['%s'] * len(KNOWN_PAYMENT_METHODS))
        cursor.execute(f"""
            UPDATE sales s
            JOIN (
                SELECT sale_id, SUM(total_paid) AS amount_paid
                FROM payments
                WHERE sale_id IS NOT NULL
                  AND purchase_id IS NULL
                  AND UPPER(COALESCE(payment_status, '')) NOT IN
                      ('FAILED', 'CANCELLED', 'VOID', 'REFUNDED')
                GROUP BY sale_id
            ) paid ON paid.sale_id = s.id
            SET s.is_credit_sale = 1,
                s.credit_due_date = COALESCE(
                    s.credit_due_date,
                    DATE_ADD(DATE(s.sale_date), INTERVAL 30 DAY)
                )
            WHERE s.is_credit_sale = 0
              AND s.customer_id IS NOT NULL
              AND s.payment_status IN ('UNPAID', 'PARTIALLY PAID', 'PARTIAL')
              AND s.grand_total - paid.amount_paid > 0.01
              AND EXISTS (
                  SELECT 1 FROM payments known_payment
                  WHERE known_payment.sale_id = s.id
                    AND known_payment.purchase_id IS NULL
                    AND known_payment.payment_method IN ({method_placeholders})
              )
              AND NOT EXISTS (
                  SELECT 1 FROM payments unknown_payment
                  WHERE unknown_payment.sale_id = s.id
                    AND unknown_payment.purchase_id IS NULL
                    AND (unknown_payment.payment_method IS NULL
                         OR unknown_payment.payment_method NOT IN ({method_placeholders}))
              )
        """, KNOWN_PAYMENT_METHODS + KNOWN_PAYMENT_METHODS)

        conn.commit()
        logger.info("Credit sales migration completed.")
        print("Credit sales migration complete.")
    except Exception:
        conn.rollback()
        raise
    finally:
        cursor.close()
        conn.close()


if __name__ == '__main__':
    run_migration()
