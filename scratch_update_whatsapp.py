import os

whatsapp_py = """import requests
from utils.logger import LogManager
from database import Database
from models.sale_model import SaleModel

logger = LogManager.get_logger("whatsapp_utility")

def send_invoice_to_whatsapp(customer_phone, pdf_path, sale_id):
    \"\"\"
    Sends a professional PDF invoice and dynamic text message to a customer's WhatsApp.
    Updates the whatsapp_status in the sales table.
    \"\"\"
    if not customer_phone:
        logger.warning(f"No phone number provided for sale {sale_id}")
        return False
        
    try:
        sale = SaleModel.get_sale_by_id(sale_id)
        if not sale:
            logger.error(f"Sale {sale_id} not found for WhatsApp delivery.")
            return False
            
        items = SaleModel.get_sale_items(sale_id)
        payments = SaleModel.get_sale_payments(sale_id)
        
        # Determine Payment Method
        payment_method = "Credit Sale"
        if payments and len(payments) > 0:
            payment_method = payments[0].get('payment_method', 'Multiple')
            
        # Format Product List
        product_list = ""
        for item in items:
            product_list += f"• {item['product_name']} × {item['quantity']}\\n"
            
        # Extract invoice date formatted
        invoice_date_formatted = sale['sale_date'].strftime("%d-%b-%Y %I:%M %p") if hasattr(sale['sale_date'], 'strftime') else str(sale['sale_date'])[:19]
            
        message_text = f\"\"\"🛍️ Dear {sale.get('customer_name', 'Customer')},

Thank you for shopping with *AJ & BILLING SOFTWARE*.

Your payment has been received successfully.

🧾 Invoice No : {sale['invoice_number']}

📅 Date : {invoice_date_formatted}

🛒 Purchased Products:

{product_list.strip()}

💰 Grand Total : ₹{sale['grand_total']:.2f}

💳 Payment Method : {payment_method}

✅ Payment Status : PAID

📄 Your invoice PDF is attached with this message.

We sincerely appreciate your business and look forward to serving you again.

Thank you,
AJ & BILLING SOFTWARE
\"\"\"

        logger.info(f"Generated WhatsApp message for sale {sale_id}:\\n{message_text}")
        
        # TODO: Replace with actual Meta Cloud API / Twilio call using `message_text` and `pdf_path`.
        # api_url = "https://graph.facebook.com/v17.0/YOUR_PHONE_ID/messages"
        # headers = {"Authorization": "Bearer YOUR_ACCESS_TOKEN"}
        
        # Simulate success for now as requested
        success = True
        
        if success:
            logger.info(f"Successfully sent WhatsApp invoice to {customer_phone} for sale {sale_id}")
            _update_whatsapp_status(sale_id, "Sent")
            return True
        else:
            logger.error(f"Failed to send WhatsApp invoice for sale {sale_id}")
            _update_whatsapp_status(sale_id, "Failed")
            return False
            
    except Exception as e:
        logger.error(f"Exception sending WhatsApp invoice for sale {sale_id}: {e}")
        _update_whatsapp_status(sale_id, "Failed")
        return False

def _update_whatsapp_status(sale_id, status):
    \"\"\"Update the whatsapp_status column in the sales table\"\"\"
    try:
        query = "UPDATE sales SET whatsapp_status = %s WHERE id = %s"
        conn = Database.get_connection()
        cursor = conn.cursor()
        cursor.execute(query, (status, sale_id))
        conn.commit()
        cursor.close()
        conn.close()
    except Exception as e:
        logger.error(f"Error updating whatsapp_status for sale {sale_id}: {e}")
"""

with open("d:\\Project\\Billing_webapp\\billing_system\\utils\\whatsapp.py", "w", encoding="utf-8") as f:
    f.write(whatsapp_py)
print("Updated utils/whatsapp.py successfully.")
