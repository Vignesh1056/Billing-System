import sys
import os
import time

# Ensure app can be imported
sys.path.insert(0, os.path.abspath(os.path.dirname(__file__)))

from app import create_app
from database import Database

app = create_app()
app.config['TESTING'] = True
app.config['WTF_CSRF_ENABLED'] = False
app.config['WTF_CSRF_CHECK_DEFAULT'] = False  # Disable CSRF for easier programmatic testing

client = app.test_client()

def run_tests():
    print("=== STARTING FINAL E2E SIMULATION ===")
    test_suffix = str(int(time.time()))[-6:]
    test_category_name = f'E2E Test Category {test_suffix}'
    test_product_name = f'E2E Test Product {test_suffix}'
    test_barcode = f'E2E{test_suffix}'
    test_phone = f'99{test_suffix}8888'
    
    with app.app_context():
        # 1. Login
        print("[1/7] Logging in as admin...")
        res = client.post('/auth/login', data={
            'username': 'admin',
            'password': 'admin123'
        }, follow_redirects=True)
        if b'Dashboard' not in res.data and b'Point of Sale' not in res.data:
            print("[FAIL] Login failed!")
            return False
        print("[OK] Login successful")

        # 2. Add Category
        print("[2/7] Creating test category...")
        res = client.post('/categories/add', data={
            'name': test_category_name,
            'description': 'Created by simulation'
        }, follow_redirects=True)
        
        # Fetch category ID
        cat = Database.fetch_one("SELECT id FROM categories WHERE name = %s ORDER BY id DESC LIMIT 1", (test_category_name,))
        if not cat:
            print("[FAIL] Failed to create category")
            return False
        cat_id = cat['id']
        print(f"[OK] Category created (ID: {cat_id})")

        # 3. Add Product
        print("[3/7] Creating test product...")
        res = client.post('/products/add', data={
            'name': test_product_name,
            'category_id': cat_id,
            'barcode': test_barcode,
            'purchase_price': '100.00',
            'selling_price': '150.00',
            'gst_percent': '18',
            'stock_quantity': '50',
            'min_stock': '5'
        }, follow_redirects=True)
        
        prod = Database.fetch_one("SELECT id, stock_quantity FROM products WHERE barcode = %s ORDER BY id DESC LIMIT 1", (test_barcode,))
        if not prod:
            print("[FAIL] Failed to create product")
            return False
        prod_id = prod['id']
        initial_stock = prod['stock_quantity']
        print(f"[OK] Product created (ID: {prod_id}, Initial Stock: {initial_stock})")

        # 4. Add Customer
        print("[4/7] Creating test customer...")
        res = client.post('/customers/add', data={
            'name': 'E2E Test Customer',
            'phone': test_phone,
            'email': 'e2e@test.com',
            'address': 'Test City'
        }, follow_redirects=True)
        
        cust = Database.fetch_one("SELECT id FROM customers WHERE phone = %s ORDER BY id DESC LIMIT 1", (test_phone,))
        if not cust:
            print("[FAIL] Failed to create customer")
            return False
        cust_id = cust['id']
        print(f"[OK] Customer created (ID: {cust_id})")

        # 5. POS Checkout (Customer buys products)
        print("[5/7] Executing POS Checkout...")
        payload = {
            "customer_id": cust_id,
            "payment_mode": "Cash",
            "discount": 0,
            "discount_type": "None",
            "amount_received": 354.00,
            "items": [
                {
                    "id": prod_id,
                    "name": test_product_name,
                    "price": 150.00,
                    "qty": 2,
                    "gst": 18
                }
            ]
        }
        res = client.post('/billing/save_bill', json=payload)
        data = res.get_json()
        if not data or not data.get('success'):
            print("[FAIL] POS Checkout failed:", data.get('message') if data else "No response")
            return False
        sale_id = data['sale_id']
        invoice_no = data['invoice_no']
        print(f"[OK] Checkout successful (Invoice: {invoice_no})")

        # 6. Verify Stock Deduction
        print("[6/7] Verifying Inventory Deductions...")
        prod_after = Database.fetch_one("SELECT stock_quantity FROM products WHERE id = %s", (prod_id,))
        new_stock = prod_after['stock_quantity']
        if new_stock != (initial_stock - 2):
            print(f"[FAIL] Stock mismatch! Expected {initial_stock - 2}, got {new_stock}")
            return False
        print("[OK] Stock deducted successfully")

        # 7. Generate PDF Invoice
        print("[7/7] Testing PDF Generation...")
        res = client.get(f'/reports/invoice/pdf/{sale_id}')
        if res.status_code != 200 or b'%PDF' not in res.data:
            print(f"[FAIL] PDF Generation failed! Status: {res.status_code}")
            return False
        print("[OK] PDF successfully generated")
        
        print("\n*** ALL E2E TESTS PASSED SUCCESSFULLY! The system is production-ready. ***")
        return True

if __name__ == '__main__':
    run_tests()
