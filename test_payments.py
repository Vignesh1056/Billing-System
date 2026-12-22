import os
import sys

# Add project root to sys.path so imports work correctly
sys.path.insert(0, os.path.abspath('.'))

from database import Database
from models.sale_model import SaleModel
from models.customer_model import CustomerModel

def test_split_payment():
    Database.initialize()
    conn = Database.get_connection()
    cursor = conn.cursor()
    
    # 1. Ensure test customer exists
    cursor.execute("SELECT id, outstanding_balance FROM customers WHERE email = 'testledger@example.com'")
    cust = cursor.fetchone()
    if not cust:
        cursor.execute("INSERT INTO customers (name, phone, email, address, balance, outstanding_balance) VALUES ('Ledger Test', '9999999999', 'testledger@example.com', 'Test Addr', 0, 0)")
        conn.commit()
        customer_id = cursor.lastrowid
        initial_balance = 0
    else:
        customer_id = cust[0]
        initial_balance = float(cust[1])
        
    print(f"Customer ID: {customer_id}, Initial Balance: {initial_balance}")
    
    # 2. Process a Sale
    # Total Bill: 5000. Cash: 1000, Cheque: 1000. Credit (Unpaid): 3000.
    items = [{
        'product_id': 1,
        'quantity': 1,
        'purchase_price': 100,
        'selling_price': 5000,
        'gst_percent': 0,
        'gst_amount': 0,
        'total_price': 5000
    }]
    
    payment_data = {
        'payment_method': 'Multiple',
        'cash_amount': 1000,
        'cheque_amount': 1000,
        'total_paid': 2000,
        'cheque_no': 'CHQ12345',
        'bank_name': 'HDFC',
        'cheque_date': '2026-07-20'
    }
    
    sale_id = SaleModel.create_sale(
        customer_id=customer_id,
        subtotal=5000,
        tax_amount=0,
        discount_amount=0,
        coupon_code=None,
        round_off=0,
        grand_total=5000,
        created_by=1, # Admin
        items=items,
        payment_data=payment_data
    )
    
    print(f"Sale Created successfully! Sale ID: {sale_id}")
    
    # 3. Verify Database Updates
    # A. Check Payments table
    cursor.execute("SELECT payment_status, cheque_no, bank_name FROM payments WHERE sale_id = %s", (sale_id,))
    payment_record = cursor.fetchone()
    print(f"Payment Record: Status={payment_record[0]}, Cheque={payment_record[1]}, Bank={payment_record[2]}")
    assert payment_record[0] == 'Unpaid'
    assert payment_record[1] == 'CHQ12345'
    assert payment_record[2] == 'HDFC'
    
    # B. Check Customer Outstanding Balance
    cursor.execute("SELECT outstanding_balance FROM customers WHERE id = %s", (customer_id,))
    new_balance = float(cursor.fetchone()[0])
    print(f"New Outstanding Balance: {new_balance}")
    assert new_balance == initial_balance + 3000
    
    # C. Check Ledger
    cursor.execute("SELECT amount, transaction_type, description FROM customer_ledgers WHERE reference_sale_id = %s", (sale_id,))
    ledger_record = cursor.fetchone()
    print(f"Ledger Record: Amount={ledger_record[0]}, Type={ledger_record[1]}, Desc={ledger_record[2]}")
    assert float(ledger_record[0]) == 3000
    assert ledger_record[1] == 'Debit'
    
    print("All backend database assertions passed successfully!")
    
    # Cleanup
    cursor.execute("DELETE FROM sales WHERE id = %s", (sale_id,))
    cursor.execute("DELETE FROM customers WHERE id = %s", (customer_id,))
    conn.commit()
    cursor.close()
    conn.close()

if __name__ == "__main__":
    try:
        test_split_payment()
    except Exception as e:
        import traceback
        traceback.print_exc()
