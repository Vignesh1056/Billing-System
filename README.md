# RAM SUBASH Billing & Inventory System

A production-ready Enterprise Billing, Point of Sale (POS), and Inventory Management System built with Python and CustomTkinter, designed with a professional Model-View-Controller (MVC) architecture.

## 🌟 Features
- **Modern UI**: Dark/Light themed intuitive UI using CustomTkinter.
- **Role-Based Access Control**: Secure logins for Admin, Staff, and Cashier with `bcrypt` hashed passwords and session management.
- **Inventory Management**: Track stock levels, low-stock alerts, damaged goods tracking.
- **Point of Sale (POS)**: Robust barcode-enabled billing interface supporting discounts, multi-tier GST (CGST/SGST), and split payments.
- **Supply Chain**: Manage Supplier details and track purchase intake history.
- **Customer CRM**: Maintain customer profiles, track outstanding balances, and purchase history.
- **Comprehensive Reporting**: Excel exports and PDF generations for Sales, Inventory Valuation, and Analytics.
- **Data Security**: Secure MySQL backend with prepared statements to prevent SQL injection, and built-in database backup/restore functionality.

## 🛠️ Technology Stack
- **Frontend**: Python 3.13, CustomTkinter, Tkinter
- **Backend**: Python 
- **Database**: MySQL (XAMPP / phpMyAdmin)
- **Dependencies**: `mysql-connector-python`, `bcrypt`, `reportlab`, `openpyxl`, `python-barcode`, `pillow`, `qrcode`

---

## 🚀 How to Run the Project

Follow these steps to set up and run the application on your local machine:

### 1. Prerequisites
- **Python 3.12**: This project requires exactly Python 3.12 (PaddleOCR 2.7.3 does not support 3.13+). Ensure it is installed and on your PATH.
- **XAMPP**: Download and install XAMPP to run the local MySQL database server.

### 2. Setup the Database
1. Open the **XAMPP Control Panel**.
2. Click **Start** next to the **MySQL** module (and Apache if you wish to use phpMyAdmin).
3. Open your browser and go to `http://localhost/phpmyadmin/`.
4. Click on **New** in the left sidebar and create a database named exactly: `billing_system_db`.
5. Click on the newly created `billing_system_db`, then navigate to the **Import** tab at the top.
6. Click **Choose File** and select the `billing_system_db.sql` file located in the `database/` folder of this project.
7. Click **Import** at the bottom to execute the script. This will create all necessary tables and insert default seed data.

For an existing installation, run the HR migration after updating the application:

```powershell
python run_migrations_hr.py
```

This adds unique keys to prevent duplicate employee IDs, attendance records for an employee/date, and payroll records for an employee/pay period. It also normalizes legacy `Unpaid` payroll statuses to `Pending`. If duplicate data already exists, the migration stops and reports that it must be reviewed first; it does not delete records.

For an existing installation, create the delivery table after the application update:

```powershell
python run_migrations_delivery.py
```

The migration creates the delivery records table with a unique delivery-number constraint and links deliveries to existing invoices, customers, and employees.

### 3. Create a Virtual Environment
The OCR stack requires exact pinned versions that conflict with system-wide packages. 

```powershell
python -m venv .venv
```

Then allow script execution (one-time, PowerShell only):
```powershell
Set-ExecutionPolicy -ExecutionPolicy RemoteSigned -Scope CurrentUser
```

### 4. Install Python Dependencies
Activate the virtual environment, then install in two steps:

```powershell
.venv\Scripts\activate
pip install -r requirements.txt
```

After the install completes, run this **mandatory force-reinstall** step. `paddleocr`'s dependency `pdf2docx` overwrites the pinned numpy and opencv versions — this restores them:

```powershell
pip install --force-reinstall --no-deps numpy==1.26.4 scipy==1.11.4 opencv-python==4.6.0.66 opencv-contrib-python==4.6.0.66
```

For an existing installation, run the credit-sales migration once after updating:

```powershell
python migrate_credit_sales.py
```

This adds credit-sale flags and due dates to `sales`, plus a unique idempotency key to `payments` for duplicate-collection protection. Existing customer invoices with a recognized payment method and verified outstanding balance receive a due date 30 days after the invoice date; financial amounts and payment records are preserved.

### 5. Set Up Ollama (Local LLM — required for Invoice Scanner)

The Invoice Scanner uses a local LLM via [Ollama](https://ollama.com) as a fallback when regex extraction is incomplete. Without it, scans still work but accuracy on complex invoices is lower.

1. Download and install Ollama from **https://ollama.com/download**
2. After installation, pull the required model:
   ```powershell
   ollama pull qwen2.5:3b-instruct
   ```
3. Ollama runs as a background service automatically. Verify it is running at:
   ```
   http://localhost:11434
   ```

> The model and URL can be overridden via environment variables in `.env`:
> ```
> OLLAMA_MODEL=qwen2.5:3b-instruct
> OLLAMA_URL=http://localhost:11434
> OLLAMA_TIMEOUT=120
> ```
> If Ollama is not running, the scanner falls back to regex-only extraction and marks results as **Review**.

### 6. Run the Application
With the virtual environment active (`(.venv)` shown in your prompt):

```powershell
python main.py
```

> **Every time you open a new terminal**, activate the venv first:
> ```powershell
> .venv\Scripts\activate
> python main.py
> ```

### 6. Default Login Credentials
The system comes pre-configured with an Administrator account:
- **Username**: `admin`
- **Password**: `admin123`

*(Note: You can add Cashiers and Staff from the 'Users' tab inside the application after logging in).*

---

## 📂 Folder Structure
The project is strictly organized using MVC principles for maximum scalability:

- `models/`: Contains all database interactions and SQL queries (`ProductModel`, `SaleModel`, etc.)
- `views/`: Contains UI components and screens (`BillingView`, `InventoryView`, etc.)
- `controllers/`: Handles business logic and bridging between views and models (`BillingController`, `AuthController`, etc.)
- `utils/`: Helper scripts for logging, barcode generation, PDFs, Excel exports, and backup/restore logic.
- `database/`: Contains the master SQL initialization script.
- `config/`: Contains global settings (`settings.py`).
- `main.py`: The application entry point.

---

## ⚠️ Notes for Production
- **Database Backups**: Always perform periodic backups using the Settings panel within the app.
- **Dependencies**: If you encounter issues with PDF rendering, make sure you have the exact version of `reportlab` installed as specified in `requirements.txt`.
- **Logs**: Any errors encountered during runtime are logged dynamically inside the `logs/` directory for easy debugging.
