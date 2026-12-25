import unittest
from decimal import Decimal
from unittest.mock import patch

from models.credit_sales_model import CreditSalesModel
from models.sale_model import SaleModel


class FakeCursor:
    def __init__(self, paid=Decimal('50.00'), duplicate=False, status='Completed'):
        self.paid = paid
        self.duplicate = duplicate
        self.status = status
        self.calls = []
        self.one = None
        self.all = []
        self.lastrowid = 501

    def execute(self, query, params=None):
        normalized_query = ' '.join(query.split())
        self.calls.append((normalized_query, params))
        if normalized_query.startswith('SELECT id, invoice_number, customer_id'):
            self.one = {
                'id': 42,
                'invoice_number': 'INV-TEST',
                'customer_id': 7,
                'grand_total': Decimal('100.00'),
                'is_credit_sale': 1,
                'status': self.status
            }
        elif normalized_query.startswith('SELECT id FROM payments WHERE idempotency_key'):
            self.one = {'id': 99} if self.duplicate else None
        elif normalized_query.startswith('SELECT COALESCE(SUM(total_paid)'):
            self.one = {'amount_paid': self.paid}
        elif normalized_query.startswith('SELECT payment_method FROM payments'):
            self.all = [{'payment_method': 'Credit Sale'}, {'payment_method': 'Cash'}]

    def fetchone(self):
        return self.one

    def fetchall(self):
        return self.all

    def close(self):
        pass


class FakeConnection:
    def __init__(self, paid=Decimal('50.00'), duplicate=False, status='Completed'):
        self.fake_cursor = FakeCursor(paid=paid, duplicate=duplicate, status=status)
        self.committed = False
        self.rolled_back = False
        self.autocommit = True

    def cursor(self, dictionary=False):
        return self.fake_cursor

    def commit(self):
        self.committed = True

    def rollback(self):
        self.rolled_back = True

    def close(self):
        pass


class CreditSalesModelTests(unittest.TestCase):
    def collect(self, amount, paid=Decimal('50.00'), duplicate=False, method='Cash', status='Completed'):
        connection = FakeConnection(paid=paid, duplicate=duplicate, status=status)
        with patch('models.credit_sales_model.Database.get_connection', return_value=connection), \
                patch('utils.tenant.table_has_column', return_value=False):
            result = CreditSalesModel.collect_payment(42, Decimal(amount), method, 'a' * 32)
        return result, connection

    def test_voided_invoice_payment_is_rejected(self):
        result, connection = self.collect('10.00', status='Voided')

        self.assertFalse(result[0])
        self.assertIn('not a verified', result[1])
        self.assertTrue(connection.rolled_back)
        self.assertFalse(any('INSERT INTO payments' in query for query, _ in connection.fake_cursor.calls))

    def test_partial_payment_records_payment_and_remaining_status(self):
        result, connection = self.collect('25.00')

        self.assertEqual(result, (True, 501))
        self.assertTrue(connection.committed)
        statements = connection.fake_cursor.calls
        self.assertTrue(any('FOR UPDATE' in query for query, _ in statements))
        self.assertTrue(any(
            'UPDATE sales SET payment_status = %s' in query and params == ('PARTIALLY PAID', 42)
            for query, params in statements
        ))
        self.assertTrue(any(
            'INSERT INTO payments' in query
            and params == (42, 'Cash', Decimal('25.00'), Decimal('25.00'), 'Completed', 'a' * 32)
            for query, params in statements
        ))
        self.assertTrue(any('INSERT INTO customer_ledgers' in query for query, _ in statements))

    def test_full_payment_marks_invoice_paid(self):
        result, connection = self.collect('50.00')

        self.assertEqual(result, (True, 501))
        self.assertTrue(connection.committed)
        self.assertTrue(any(
            'UPDATE sales SET payment_status = %s' in query and params == ('PAID', 42)
            for query, params in connection.fake_cursor.calls
        ))

    def test_payment_over_balance_is_rejected_without_insert(self):
        result, connection = self.collect('50.01')

        self.assertFalse(result[0])
        self.assertIn('cannot exceed', result[1])
        self.assertTrue(connection.rolled_back)
        self.assertFalse(any('INSERT INTO payments' in query for query, _ in connection.fake_cursor.calls))

    def test_duplicate_idempotency_key_is_rejected(self):
        result, connection = self.collect('10.00', duplicate=True)

        self.assertFalse(result[0])
        self.assertIn('already submitted', result[1])
        self.assertTrue(connection.rolled_back)
        self.assertFalse(any('INSERT INTO payments' in query for query, _ in connection.fake_cursor.calls))

    def test_zero_and_negative_payments_are_rejected(self):
        for amount in ('0.00', '-1.00'):
            result, _ = self.collect(amount)
            self.assertFalse(result[0])
            self.assertIn('greater than zero', result[1])

    def test_card_collection_uses_existing_card_amount_column(self):
        result, connection = self.collect('10.00', method='Card')

        self.assertTrue(result[0])
        self.assertTrue(any(
            'credit_card_amount, total_paid' in query
            for query, _ in connection.fake_cursor.calls
        ))

    def test_overdue_filter_and_verified_credit_constraints(self):
        with patch('models.credit_sales_model.Database.fetch_all', return_value=[]) as fetch_all, \
                patch('utils.tenant.table_has_column', return_value=False):
            CreditSalesModel.get_credit_sales(overdue=True, payment_status='UNPAID')

        query = fetch_all.call_args.args[0]
        self.assertIn('s.credit_due_date < CURDATE()', query)
        self.assertIn('s.is_credit_sale = 1', query)
        self.assertIn('unknown_payment.payment_method NOT IN', query)
        self.assertIn('s.grand_total - COALESCE(payment_totals.amount_paid, 0) > 0.01', query)

    def test_summary_is_calculated_from_open_credit_rows(self):
        expected = {
            'total_credit_sales': Decimal('100.00'),
            'total_outstanding_balance': Decimal('50.00'),
            'total_amount_collected': Decimal('50.00'),
            'pending_invoices': 1,
            'overdue_invoices': 0
        }
        with patch('models.credit_sales_model.Database.fetch_one', return_value=expected) as fetch_one, \
                patch('utils.tenant.table_has_column', return_value=False):
            summary = CreditSalesModel.get_summary()

        self.assertEqual(summary, expected)
        self.assertIn('SUM(GREATEST(s.grand_total - COALESCE(payment_totals.amount_paid, 0)', fetch_one.call_args.args[0])
        self.assertIn('SUM(CASE WHEN s.credit_due_date < CURDATE()', fetch_one.call_args.args[0])

    def test_sales_history_query_remains_all_sales_and_searches_customer_phone(self):
        with patch('models.sale_model.Database.fetch_all', return_value=[]) as fetch_all, \
                patch('utils.tenant.table_has_column', return_value=False):
            SaleModel.get_all_sales(search_term='phone-term')

        query = fetch_all.call_args.args[0]
        self.assertIn('GROUP_CONCAT(DISTINCT payment_method', query)
        self.assertIn('c.phone LIKE %s', query)
        self.assertNotIn('s.customer_phone', query)
        self.assertNotIn('s.payment_status =', query)


if __name__ == '__main__':
    unittest.main()
