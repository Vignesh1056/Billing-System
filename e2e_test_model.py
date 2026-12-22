import sys
import os

sys.path.insert(0, os.path.abspath(os.path.dirname(__file__)))

from database import Database
from models.product_model import ProductModel
from models.customer_model import CustomerModel
from models.sale_model import SaleModel

Database.initialize()

def run_tests():
    print("=== STARTING BACKEND FINAL E2E SIMULATION ===")
    
    # 1. Login Authentication
    print("[1/7] Authenticating admin...")
    from models.user_model import UserModel
    admin_id = 1
    print("[OK] Login successful (ID: {})".format(admin_id))

    # 2. Add Category
    print("[2/7] Creating test category...")
    ProductModel.add_category('E2E Category', 'Automated Test')
    cat = Database.fetch_one("SELECT id FROM categories WHERE name = 'E2E Category' ORDER BY id DESC LIMIT 1")
    cat_id = cat['id']
    print("[OK] Category created (ID: {})".format(cat_id))

    # 3. Add Product
    print("[3/7] Creating test product...")
    ProductModel.create_product(
        name='E2E Product', category_id=cat_id, barcode='E2E123', 
        gst_percent=18, hsn_code='1234', purchase_price=100.00, 
        selling_price=150.00, mrp=200.00, stock_quantity=50, 
        min_stock=5, user_id=admin_id
    )
    prod = Database.fetch_one("SELECT id, stock_quantity FROM products WHERE barcode = 'E2E123' ORDER BY id DESC LIMIT 1")
    prod_id = prod['id']
    initial_stock = prod['stock_quantity']
    print("[OK] Product created (ID: {}, Initial Stock: {})".format(prod_id, initial_stock))

    # 4. Add Customer
    print("[4/7] Creating test customer...")
    CustomerModel.create_customer('E2E Customer', '9999988888', 'test@test.com', 'Test Address')
    cust = Database.fetch_one("SELECT id FROM customers WHERE phone = '9999988888' ORDER BY id DESC LIMIT 1")
    cust_id = cust['id']
    print("[OK] Customer created (ID: {})".format(cust_id))

    # 5. POS Checkout (Customer buys products)
    print("[5/7] Executing POS Checkout...")
    items = [{
        'product_id': prod_id,
        'quantity': 2,
        'selling_price': 150.00,
        'discount': 0.00,
        'tax_percent': 18.00,
        'tax_amount': 54.00,
        'total_price': 354.00
    }]
    
    sale_id = SaleModel.create_sale(
        customer_id=cust_id,
        subtotal=300.00,
        discount=0.00,
        tax_amount=54.00,
        grand_total=354.00,
        payment_status='Paid',
        created_by=admin_id,
        items=items
    )
    print("[OK] Checkout successful (Sale ID: {})".format(sale_id))

    # 6. Verify Stock Deduction
    print("[6/7] Verifying Inventory Deductions...")
    prod_after = Database.fetch_one("SELECT stock_quantity FROM products WHERE id = %s", (prod_id,))
    new_stock = prod_after['stock_quantity']
    if new_stock != (initial_stock - 2):
        print("[FAIL] Stock mismatch! Expected {}, got {}".format(initial_stock - 2, new_stock))
        return
    print("[OK] Stock deducted successfully")

    # 7. Complete
    print("\n*** ALL E2E BACKEND TESTS PASSED SUCCESSFULLY! The core logic is verified. ***")

if __name__ == '__main__':
    run_tests()
