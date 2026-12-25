from decimal import Decimal

import mysql.connector

from database import Database
from utils.tenant import scoped_where_sql, stamp_insert_tenant


class CreditSalesModel:
    """Queries verified credit invoices and records customer collections."""

    PAYMENT_METHODS = (
        'Credit Sale', 'Cash', 'UPI', 'Credit Card', 'Debit Card',
        'Card', 'Cheque', 'Bank Transfer', 'Multiple', 'Razorpay'
    )
    _METHOD_PLACEHOLDERS = ', '.join(['%s'] * len(PAYMENT_METHODS))
    _PAYMENT_TOTALS_JOIN = """
        LEFT JOIN (
            SELECT sale_id, SUM(total_paid) AS amount_paid
            FROM payments
            WHERE sale_id IS NOT NULL
              AND purchase_id IS NULL
              AND UPPER(COALESCE(payment_status, '')) NOT IN ('FAILED', 'CANCELLED', 'VOID', 'REFUNDED')
            GROUP BY sale_id
        ) payment_totals ON payment_totals.sale_id = s.id
    """
    _VERIFIED_CREDIT_WHERE = f"""
        WHERE s.is_credit_sale = 1
          AND s.status <> 'Voided'
          AND s.customer_id IS NOT NULL
          AND EXISTS (
              SELECT 1 FROM payments known_payment
              WHERE known_payment.sale_id = s.id
                AND known_payment.purchase_id IS NULL
                AND known_payment.payment_method IN ({_METHOD_PLACEHOLDERS})
          )
          AND NOT EXISTS (
              SELECT 1 FROM payments unknown_payment
              WHERE unknown_payment.sale_id = s.id
                AND unknown_payment.purchase_id IS NULL
                AND (unknown_payment.payment_method IS NULL
                     OR unknown_payment.payment_method NOT IN ({_METHOD_PLACEHOLDERS}))
          )
    """
    _INVOICE_STATUS = """
        CASE
            WHEN COALESCE(payment_totals.amount_paid, 0) <= 0.01 THEN 'UNPAID'
            ELSE 'PARTIAL'
        END
    """

    @classmethod
    def _base_params(cls):
        return cls.PAYMENT_METHODS + cls.PAYMENT_METHODS

    @classmethod
    def get_credit_sales(cls, search=None, start_date=None, end_date=None,
                         payment_status=None, overdue=False):
        query = """
            SELECT s.id, s.invoice_number, s.sale_date AS invoice_date,
                   s.credit_due_date AS due_date, c.name AS customer_name,
                   c.phone AS customer_phone, s.grand_total AS total_amount,
                   COALESCE(payment_totals.amount_paid, 0) AS amount_paid,
                   GREATEST(s.grand_total - COALESCE(payment_totals.amount_paid, 0), 0) AS balance_due,
                   {status_expression} AS credit_status,
                   (
                       SELECT receipt_payment.id
                       FROM payments receipt_payment
                       WHERE receipt_payment.sale_id = s.id
                         AND receipt_payment.purchase_id IS NULL
                         AND receipt_payment.total_paid > 0
                         AND UPPER(COALESCE(receipt_payment.payment_status, '')) NOT IN
                             ('FAILED', 'CANCELLED', 'VOID', 'REFUNDED')
                       ORDER BY receipt_payment.payment_date DESC, receipt_payment.id DESC
                       LIMIT 1
                   ) AS latest_payment_id
            FROM sales s
            JOIN customers c ON c.id = s.customer_id
            {payment_totals_join}
            {verified_credit_where}
        """.format(
            status_expression=cls._INVOICE_STATUS,
            payment_totals_join=cls._PAYMENT_TOTALS_JOIN,
            verified_credit_where=cls._VERIFIED_CREDIT_WHERE
        )
        query += " AND s.grand_total - COALESCE(payment_totals.amount_paid, 0) > 0.01"
        params = list(cls._base_params())
        tc, tp = scoped_where_sql("sales", alias="s", include_branch=True)
        query += tc
        params.extend(tp)

        if search:
            query += " AND (s.invoice_number LIKE %s OR c.name LIKE %s OR c.phone LIKE %s)"
            pattern = f"%{search.strip()}%"
            params.extend([pattern, pattern, pattern])
        if start_date:
            query += " AND DATE(s.sale_date) >= %s"
            params.append(start_date)
        if end_date:
            query += " AND DATE(s.sale_date) <= %s"
            params.append(end_date)
        if payment_status in ('UNPAID', 'PARTIAL'):
            query += f" AND ({cls._INVOICE_STATUS}) = %s"
            params.append(payment_status)
        elif payment_status == 'PAID':
            query += " AND 1 = 0"
        if overdue:
            query += " AND s.credit_due_date < CURDATE()"

        query += " ORDER BY s.sale_date DESC, s.id DESC"
        return Database.fetch_all(query, tuple(params))

    @classmethod
    def get_summary(cls):
        query = """
            SELECT COALESCE(SUM(s.grand_total), 0) AS total_credit_sales,
                   COALESCE(SUM(payment_totals.amount_paid), 0) AS total_amount_collected,
                   COALESCE(SUM(GREATEST(s.grand_total - COALESCE(payment_totals.amount_paid, 0), 0)), 0)
                       AS total_outstanding_balance,
                   COUNT(*) AS pending_invoices,
                   COALESCE(SUM(CASE WHEN s.credit_due_date < CURDATE() THEN 1 ELSE 0 END), 0)
                       AS overdue_invoices
            FROM sales s
            JOIN customers c ON c.id = s.customer_id
            {payment_totals_join}
            {verified_credit_where}
        """.format(
            payment_totals_join=cls._PAYMENT_TOTALS_JOIN,
            verified_credit_where=cls._VERIFIED_CREDIT_WHERE
        )
        query += " AND s.grand_total - COALESCE(payment_totals.amount_paid, 0) > 0.01"
        tc, tp = scoped_where_sql("sales", alias="s", include_branch=True)
        query += tc
        return Database.fetch_one(query, tuple(cls._base_params()) + tuple(tp)) or {
            'total_credit_sales': 0,
            'total_amount_collected': 0,
            'total_outstanding_balance': 0,
            'pending_invoices': 0,
            'overdue_invoices': 0
        }

    @classmethod
    def get_credit_invoice(cls, sale_id, outstanding_only=False):
        query = """
            SELECT s.id, s.invoice_number, s.sale_date AS invoice_date,
                   s.credit_due_date AS due_date, s.customer_id,
                   c.name AS customer_name, c.phone AS customer_phone,
                   s.grand_total AS total_amount,
                   COALESCE(payment_totals.amount_paid, 0) AS amount_paid,
                   GREATEST(s.grand_total - COALESCE(payment_totals.amount_paid, 0), 0) AS balance_due,
                   {status_expression} AS credit_status
            FROM sales s
            JOIN customers c ON c.id = s.customer_id
            {payment_totals_join}
            {verified_credit_where}
        """.format(
            status_expression=cls._INVOICE_STATUS,
            payment_totals_join=cls._PAYMENT_TOTALS_JOIN,
            verified_credit_where=cls._VERIFIED_CREDIT_WHERE
        )
        params = list(cls._base_params())
        tc, tp = scoped_where_sql("sales", alias="s", include_branch=True)
        query += tc
        params.extend(tp)
        query += " AND s.id = %s"
        params.append(sale_id)
        if outstanding_only:
            query += " AND s.grand_total - COALESCE(payment_totals.amount_paid, 0) > 0.01"
        return Database.fetch_one(query, tuple(params))

    @classmethod
    def get_payment_history(cls, sale_id):
        invoice = cls.get_credit_invoice(sale_id)
        if not invoice:
            return None, []
        query = """
            SELECT id, payment_method, cash_amount, upi_amount, credit_card_amount,
                   debit_card_amount, cheque_amount, bank_transfer_amount,
                   total_paid, payment_status, payment_date
            FROM payments
            WHERE sale_id = %s AND purchase_id IS NULL
            ORDER BY payment_date ASC, id ASC
        """
        return invoice, Database.fetch_all(query, (sale_id,))

    @classmethod
    def get_receipt_payment(cls, payment_id):
        query = """
            SELECT p.id, p.payment_method, p.total_paid, p.payment_date,
                   s.id AS sale_id, s.invoice_number, c.name AS customer_name,
                   c.phone AS customer_phone
            FROM payments p
            JOIN sales s ON s.id = p.sale_id
            JOIN customers c ON c.id = s.customer_id
            WHERE p.id = %s
              AND p.purchase_id IS NULL
              AND s.is_credit_sale = 1
              AND s.status <> 'Voided'
              AND p.total_paid > 0
              AND UPPER(COALESCE(p.payment_status, '')) NOT IN
                  ('FAILED', 'CANCELLED', 'VOID', 'REFUNDED')
        """
        payment = Database.fetch_one(query, (payment_id,))
        if not payment:
            return None

        methods_sql = ', '.join(['%s'] * len(cls.PAYMENT_METHODS))
        verification_query = f"""
            SELECT 1
            FROM payments p
            WHERE p.sale_id = %s
              AND p.payment_method IN ({methods_sql})
              AND NOT EXISTS (
                  SELECT 1 FROM payments unknown_payment
                  WHERE unknown_payment.sale_id = p.sale_id
                    AND unknown_payment.purchase_id IS NULL
                    AND (unknown_payment.payment_method IS NULL
                         OR unknown_payment.payment_method NOT IN ({methods_sql}))
              )
            LIMIT 1
        """
        verification_params = (payment['sale_id'],) + cls._base_params()
        return payment if Database.fetch_one(verification_query, verification_params) else None

    @classmethod
    def collect_payment(cls, sale_id, amount, payment_method, idempotency_key):
        payment_columns = {
            'Cash': 'cash_amount',
            'UPI': 'upi_amount',
            'Card': 'credit_card_amount',
            'Bank Transfer': 'bank_transfer_amount'
        }
        if payment_method not in payment_columns:
            return False, "Select a valid payment method."

        amount = Decimal(amount).quantize(Decimal('0.01'))
        if not amount.is_finite() or amount <= 0:
            return False, "Payment amount must be greater than zero."

        conn = None
        cursor = None
        try:
            conn = Database.get_connection()
            conn.autocommit = False
            cursor = conn.cursor(dictionary=True)

            stc, stp = scoped_where_sql("sales", include_branch=True)
            cursor.execute(f"""
                SELECT id, invoice_number, customer_id, grand_total, is_credit_sale, status
                FROM sales
                WHERE id = %s{stc}
                FOR UPDATE
            """, (sale_id, *stp))
            sale = cursor.fetchone()
            if (not sale or sale['status'] == 'Voided'
                    or not sale['is_credit_sale'] or not sale['customer_id']):
                conn.rollback()
                return False, "This is not a verified customer credit invoice."

            cursor.execute(
                "SELECT id FROM payments WHERE idempotency_key = %s LIMIT 1",
                (idempotency_key,)
            )
            if cursor.fetchone():
                conn.rollback()
                return False, "This payment was already submitted."

            cursor.execute("""
                SELECT COALESCE(SUM(total_paid), 0) AS amount_paid
                FROM payments
                WHERE sale_id = %s
                  AND purchase_id IS NULL
                  AND UPPER(COALESCE(payment_status, '')) NOT IN
                      ('FAILED', 'CANCELLED', 'VOID', 'REFUNDED')
            """, (sale_id,))
            amount_paid = Decimal(str(cursor.fetchone()['amount_paid']))
            balance_due = max(Decimal(str(sale['grand_total'])) - amount_paid, Decimal('0.00'))
            if balance_due <= Decimal('0.01'):
                conn.rollback()
                return False, "This invoice has no outstanding balance."
            if amount > balance_due:
                conn.rollback()
                return False, f"Payment cannot exceed the outstanding balance of ₹{balance_due:.2f}."

            cursor.execute("""
                SELECT payment_method
                FROM payments
                WHERE sale_id = %s AND purchase_id IS NULL
            """, (sale_id,))
            methods = [row['payment_method'] for row in cursor.fetchall()]
            if not methods or any(method not in cls.PAYMENT_METHODS for method in methods):
                conn.rollback()
                return False, "This invoice does not have a verified payment method."

            amount_column = payment_columns[payment_method]
            pay_cols, pay_vals = stamp_insert_tenant(
                "payments",
                ["sale_id", "payment_method", amount_column, "total_paid", "payment_status", "idempotency_key"],
                [sale_id, payment_method, amount, amount, 'Completed', idempotency_key],
                include_branch=True,
            )
            cursor.execute(
                f"INSERT INTO payments ({', '.join(pay_cols)}) VALUES ({', '.join(['%s'] * len(pay_cols))})",
                tuple(pay_vals),
            )
            payment_id = cursor.lastrowid

            new_balance_due = balance_due - amount
            invoice_status = 'PAID' if new_balance_due <= Decimal('0.01') else 'PARTIALLY PAID'
            cursor.execute(
                "UPDATE sales SET payment_status = %s WHERE id = %s",
                (invoice_status, sale_id)
            )
            cursor.execute("""
                UPDATE customers
                SET balance = GREATEST(COALESCE(balance, 0) - %s, 0),
                    outstanding_balance = GREATEST(COALESCE(outstanding_balance, 0) - %s, 0)
                WHERE id = %s
            """, (amount, amount, sale['customer_id']))
            cl_cols, cl_vals = stamp_insert_tenant(
                "customer_ledgers",
                ["customer_id", "transaction_type", "amount", "reference_sale_id", "description"],
                [
                    sale['customer_id'],
                    'Payment',
                    amount,
                    sale_id,
                    f"Credit payment received via {payment_method} for invoice {sale['invoice_number']}"
                ],
                include_branch=True,
            )
            cursor.execute(
                f"INSERT INTO customer_ledgers ({', '.join(cl_cols)}) VALUES ({', '.join(['%s'] * len(cl_cols))})",
                tuple(cl_vals),
            )

            conn.commit()
            return True, payment_id
        except mysql.connector.IntegrityError as error:
            if conn:
                conn.rollback()
            if error.errno == 1062:
                return False, "This payment was already submitted."
            raise
        except Exception:
            if conn:
                conn.rollback()
            raise
        finally:
            if cursor:
                cursor.close()
            if conn:
                conn.close()
