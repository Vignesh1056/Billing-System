import sys, os
sys.path.insert(0, os.path.abspath('.'))
from config.settings import RAZORPAY_KEY_ID, RAZORPAY_KEY_SECRET
import razorpay

print(f"Loaded ID: '{RAZORPAY_KEY_ID}'")
print(f"Loaded Secret length: {len(RAZORPAY_KEY_SECRET)}")

try:
    client = razorpay.Client(auth=(RAZORPAY_KEY_ID, RAZORPAY_KEY_SECRET))
    order = client.order.create({"amount": 1000, "currency": "INR"})
    print("SUCCESS, Order ID:", order['id'])
except Exception as e:
    print("ERROR:", e)
