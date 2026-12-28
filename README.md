# Billing & Inventory Management System

A professional Flask + MySQL Billing, Point of Sale (POS), Inventory, HR, Delivery, and Reporting web application with role-based access control (RBAC), Super Admin oversight, isolated Developer Diagnostics, and multi-company / multi-branch (location) support.

---

## Features

- **POS Billing & Checkout**: Barcode scanning, product search, discounts, GST calculation, split/Razorpay payments, credit sales, invoice printing/PDF, and invoice voiding (permission-gated).
- **Inventory & Purchases**: Products, categories, brands, units, suppliers, purchase orders with approval workflow, purchase returns, and stock adjustments with approval workflow.
- **Sales & CRM**: Customers, sales history, sales returns (supports archived/deleted products), quotations, and credit sales collections with payment history and receipts.
- **Delivery & Logistics**: Delivery creation (blocks duplicate active deliveries and excludes voided/cancelled invoices), driver assignment, dispatch/status tracking, and delivery history.
- **Human Resources**: Employee directory, attendance, leave requests & approvals, payroll generation, salary setup, login history, and activity logs.
- **Reports Hub (`/reports/hub`)**: Unified 10-section reporting hub (Dashboard, Sales, Purchases, Stock, GST, Profit & Loss, Customers, Suppliers, Employees, Delivery) with charts, filters, search, sorting, pagination, branch filter, and CSV/Excel/PDF exports.
- **Invoice Scanner**: Automated invoice extraction using PaddleOCR with optional local Ollama LLM fallback.
- **Multi-Company & Multi-Branch**: Single MySQL database isolated by `company_id` with location-level `branch_id` differentiation and branch-locked user support.
- **Role-Based Access Control**: Granular module permissions (`can_view`, `can_add`, `can_edit`, `can_delete`, `can_void`, `can_approve`, `can_view_all`, `can_view_cost`) with calm View-Only banners, disabled write controls, and automatic landing-page redirects for roles without Dashboard access.
- **Unified Login (`/auth/login`)**: Single Username + Password form for both system accounts (`users`) and staff/driver logins (`employees`) — no separate Administrator/Employee tab toggle. Cross-table username checks prevent collisions, and `Admin` / `Super Admin` cannot be created from HR → Employee Details.
- **Super Admin Panel**: Separate oversight tier managing companies (onboarding + HQ branch + initial Admin), Admin accounts, audit logs, and **Admin Permissions** (sole entry point for `dashboard.roles`, edits only the `Admin` role).
- **Developer Diagnostics (`/dev/login`)**: Isolated `.env`-configured read-only console (`/dev/console`) for health, logs, schema, and security inspection (disabled by default).
- **Security & Operations**: `bcrypt` password hashing, CSRF protection, `POST`-only login rate limiting, brute-force account lockout, prepared SQL statements, personal notification inbox clearing (even for view-only Admin), and database backup/restore.

---

## Technology Stack

- **Backend**: Python 3.12, Flask, Flask-Login, Flask-WTF, Flask-Limiter
- **Frontend**: HTML5, Jinja2, Bootstrap 5, Chart.js, DataTables, SweetAlert2 (Light/Dark theme)
- **Database**: MySQL (XAMPP / phpMyAdmin)
- **Key Dependencies**: `mysql-connector-python`, `bcrypt`, `reportlab`, `openpyxl`, `python-barcode`, `pillow`, `qrcode`, `razorpay`, `paddleocr`

---

## How to Run the Project

### 1. Prerequisites
- **Python 3.12** (required for PaddleOCR 2.7.3 compatibility).
- **XAMPP** (or any local MySQL server).

### 2. Create Virtual Environment & Install Dependencies
The virtual environment (`.venv/`) is **not** committed to Git, so create it locally after cloning:

```powershell
# Use Python 3.12 explicitly if multiple versions are installed
py -3.12 -m venv .venv
# Or, if Python 3.12 is your default `python`:
# python -m venv .venv

# Install dependencies (works even without activating .venv in PowerShell)
.venv\Scripts\python.exe -m pip install --upgrade pip
.venv\Scripts\python.exe -m pip install -r requirements.txt
```

*(Optional activation if you prefer shorter commands: `Set-ExecutionPolicy -ExecutionPolicy RemoteSigned -Scope CurrentUser` once, then `.venv\Scripts\activate`.)*

If using PaddleOCR, restore pinned numpy/scipy/opencv versions overwritten by `pdf2docx`:
```powershell
.venv\Scripts\python.exe -m pip install --force-reinstall --no-deps numpy==1.26.4 scipy==1.11.4 opencv-python==4.6.0.66 opencv-contrib-python==4.6.0.66
```

### 3. Configure Environment Variables (`.env`)
Copy `.env.example` to `.env` (never commit `.env`) and fill in your local values:

```powershell
Copy-Item .env.example .env
```

```env
DB_HOST=localhost
DB_USER=root
DB_PASSWORD=
DB_PORT=3306
DB_NAME=billing_system_db_v2

SECRET_KEY=replace_with_a_long_random_secret_key
FLASK_ENV=development
FLASK_DEBUG=0

# Optional Razorpay keys
RAZORPAY_KEY_ID=
RAZORPAY_KEY_SECRET=

# Optional Ollama fallback for Invoice Scanner
OLLAMA_MODEL=qwen2.5:3b-instruct
OLLAMA_URL=http://localhost:11434
OLLAMA_TIMEOUT=120

# Developer Diagnostics Login (disabled by default — returns 404)
DEV_LOGIN_ENABLED=false
DEV_USERNAME=
DEV_PASSWORD_HASH=
DEV_ALLOWED_IPS=127.0.0.1,::1
DEV_SESSION_MINUTES=15
```

### 4. Set Up Database & Run Migrations
1. Start **MySQL** (and Apache if using phpMyAdmin) in XAMPP.
2. Open `http://localhost/phpmyadmin/`, create a database named **`billing_system_db_v2`** (matching `DB_NAME` in `.env`), and import **`database/billing_system_db_v2.sql`** *(do not import the legacy `billing_system_db(OLD).sql` file)*.
3. Run the idempotent migrations in order from the project root:

```powershell
# RBAC roles and permissions
.venv\Scripts\python.exe run_migrations_rbac.py

# Super Admin role level, strict Admin defaults, and audit actor types
.venv\Scripts\python.exe run_migrations_superadmin.py

# HR unique keys (employees, attendance, payroll)
.venv\Scripts\python.exe run_migrations_hr.py

# Delivery table and legacy column upgrades (invoice_id, customer_id, driver_id, delivery_proof)
.venv\Scripts\python.exe run_migrations_delivery.py

# Credit sales & payment idempotency
.venv\Scripts\python.exe migrate_credit_sales.py

# Multi-company & multi-branch tables and company_id / branch_id columns
.venv\Scripts\python.exe run_migrations_multitenant.py
```

### 5. Set Up Super Admin Account
Run the interactive helper to create a Super Admin account (strictly `role_level = 90`, `is_protected = 1`):

```powershell
.venv\Scripts\python.exe run_migrations_superadmin.py --create-superadmin
```

Additional flags on `run_migrations_superadmin.py`:
- `--keep-admin-perms`: keep existing `Admin` role permissions instead of resetting `Admin` to view-only.
- `--hash-dev-password`: generate a 60-character `bcrypt` hash for `DEV_PASSWORD_HASH`.

### 6. Set Up Developer Diagnostics Login (Optional)
Developer login is **never stored in the database** and returns **404** when disabled.

1. Generate a bcrypt password hash:
   ```powershell
   .venv\Scripts\python.exe run_migrations_superadmin.py --hash-dev-password
   ```
2. Add the settings to `.env` — **wrap the 60-character bcrypt hash in single quotes** so `python-dotenv` does not interpret `$` characters:
   ```env
   DEV_LOGIN_ENABLED=true
   DEV_USERNAME=your_dev_username
   DEV_PASSWORD_HASH='$2b$12$...all_60_characters...'
   DEV_ALLOWED_IPS=127.0.0.1,::1
   DEV_SESSION_MINUTES=15
   ```
3. Restart Flask and sign in at `http://127.0.0.1:5000/dev/login`.
   - Provides read-only health, log tail, schema summary, and security configuration views at `/dev/console`.
   - Strictly isolated from business, Super Admin, and report routes.
   - Rate-limited with short session timeout (`DEV_SESSION_MINUTES`).
   - Disable again (`DEV_LOGIN_ENABLED=false`) when not actively debugging.

### 7. Set Up Ollama (Optional — Invoice Scanner LLM Fallback)
1. Install Ollama from https://ollama.com/download.
2. Start Ollama by launching the **Ollama** app from the Start Menu, or running:
   ```powershell
   ollama serve
   ```
3. Pull the required model (first time only):
   ```powershell
   ollama pull qwen2.5:3b-instruct
   ```
4. Verify it's running by opening **`http://localhost:11434`** (should show `Ollama is running`) or running `ollama list`.

If Ollama is not running, the scanner still works on digital PDFs using regex extraction and marks results for review.

### 8. Run the Application
```powershell
.venv\Scripts\python.exe app.py
```
The server starts at **`http://127.0.0.1:5000`** (opens automatically in your default browser).

- Sign in at **`/auth/login`** with any `users` or `employees` account (unified single form — no account-type toggle needed).
- Restart Flask whenever you change `.env` settings (for example `DEV_LOGIN_ENABLED`).
- If PaddleOCR logs `No module named 'setuptools'`, run `.venv\Scripts\python.exe -m pip install setuptools` and restart Flask.

---

## Roles & Access Model

| Role | Responsibility |
| --- | --- |
| **Developer** (`/dev/login`) | Isolated read-only diagnostics console (`.env`-backed, disabled by default). |
| **Super Admin** (`/superadmin/admins`) | Only **Companies** (onboard company + HQ branch + initial Admin), **Admin Management** (create, edit, suspend/deactivate, unlock, reset password), **Audit Oversight**, and **Admin Permissions** (edits only the `Admin` role). |
| **Admin** | **View-only** by default across business, HR, settings, and report modules (shows View-Only banner and disables write buttons). Super Admin can adjust `Admin` role permissions as needed. |
| **Manager** | Full day-to-day operational, HR, and Company Profile access (`View / Add / Edit / Delete`), `Void` on POS Billing, `Approve` on Purchases / Sales Returns / Stock Adjustments, `View / Edit` on Settings & Backup, and `View` on all Reports/Logs. No Super Admin or Roles & Permissions access. |
| **Accountant** | View-only on financial/business modules and reports, plus `Add / Edit` on **Credit Sales** collections. |
| **Billing Staff** | **POS Billing**, **Customers**, **Sales Returns** (create), plus view-only on catalog, sales history, sales reports, and delivery (no cost prices). |
| **Inventory Staff** | **Products, Categories, Brands, Units, Suppliers, Purchases, Stock Adjustment** (create/edit, no approve/delete), plus Stock & Purchase Reports. |
| **Delivery Staff** | Employee login (`employees` table) restricted to **assigned deliveries** only (no cost prices). |

> **Note:** Remember to deactivate or delete any temporary verification accounts before deploying to production.

---

## Running Tests

```powershell
.venv\Scripts\python.exe -m unittest discover -s tests -v
```

---

## Project Structure

- `app.py` — Flask app factory, blueprint registration, sidebar menu, security headers, error handlers.
- `config/` — Environment-backed settings (`settings.py`).
- `models/` — Database models (`company_model`, `tenant_model`, `user_model`, `employee_model`, `product_model`, `sale_model`, `purchase_model`, `delivery_model`, `report_model`, `credit_sales_model`, `sales_return_model`, `hr_model`, `payroll_model`, etc.).
- `routes/` — Flask blueprints (`auth`, `superadmin`, `dev`, `dashboard`, `billing`, `products`, `categories`, `customers`, `suppliers`, `purchases`, `delivery`, `employees`, `reports`, `branches`, `settings`, `generic`, `notifications`, `profile`, `invoice_scanner`).
- `templates/` — Jinja2 HTML templates (including reusable `_view_only.html` banner macro).
- `static/` — CSS, JavaScript (`main.js`, `reports_hub.js`, etc.), and generated/uploaded assets.
- `utils/` — RBAC (`rbac.py`), decorators, multi-tenant scoping (`tenant.py`), cost redaction (`costs.py`), exports (`export.py`), PDF/WhatsApp/logging helpers.
- `tests/` — Unit tests for multi-tenancy, privileged access, reports, and credit sales.
- `logs/` — Runtime logs (`system.log`).
