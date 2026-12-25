import os
from dotenv import load_dotenv

# Base directory of the billing system
BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
load_dotenv(os.path.join(BASE_DIR, '.env'))

# Database Configuration Defaults
DB_HOST = os.getenv("DB_HOST", "localhost")
DB_USER = os.getenv("DB_USER", "root")
DB_PASSWORD = os.getenv("DB_PASSWORD", "")
DB_PORT = int(os.getenv("DB_PORT", 3306))
DB_NAME = os.getenv("DB_NAME", "billing_system_db_v2")

# Application Security
SECRET_KEY = os.getenv("SECRET_KEY", "fallback_dev_secret_key_if_env_missing")

# Razorpay Configuration
RAZORPAY_KEY_ID = os.getenv("RAZORPAY_KEY_ID", "").strip()
RAZORPAY_KEY_SECRET = os.getenv("RAZORPAY_KEY_SECRET", "").strip()

# Validate Razorpay Keys
if RAZORPAY_KEY_ID and RAZORPAY_KEY_SECRET:
    if not RAZORPAY_KEY_ID.startswith("rzp_test_"):
        print("[WARNING] Razorpay Key ID does not appear to be a Test Key (rzp_test_). Please verify you are not using Live keys in development.")
    print(f"[OK] Razorpay Key Loaded [ID: {RAZORPAY_KEY_ID[:12]}...]")
else:
    print("[WARNING] Razorpay credentials are missing from .env")

# Application Folder Structures
ASSETS_DIR = os.path.join(BASE_DIR, "assets")
DATABASE_DIR = os.path.join(BASE_DIR, "database")
INVOICES_DIR = os.path.join(BASE_DIR, "invoice")
REPORTS_DIR = os.path.join(BASE_DIR, "reports")
BACKUPS_DIR = os.path.join(BASE_DIR, "backup")
IMAGES_DIR = os.path.join(BASE_DIR, "images")

# Ensure required directories exist
for folder in [ASSETS_DIR, DATABASE_DIR, INVOICES_DIR, REPORTS_DIR, BACKUPS_DIR, IMAGES_DIR]:
    os.makedirs(folder, exist_ok=True)

# Application Metadata
APP_NAME = "RAM SUBASH BILLING SYSTEM"
VERSION = "1.0.0"

# Styling & Visual Design
# CustomTkinter appearances: "System" (default), "Dark", "Light"
DEFAULT_THEME = "Dark" 
COLOR_THEME = "blue"  # blue, green, dark-blue

# Color Palette (Tailored HSL values mapped to Hex for UI consistency)
COLOR_PRIMARY = "#1f6aa5"       # Premium Blue
COLOR_SECONDARY = "#2a2d32"     # Darker Gray Card BG
COLOR_BG_DARK = "#181a1b"        # Pitch Dark window background
COLOR_BG_LIGHT = "#f5f6f8"       # Light gray window background
COLOR_ACCENT = "#2ecc71"         # Emerald Green (Success, Sales)
COLOR_WARNING = "#e67e22"        # Orange (Low Stock)
COLOR_DANGER = "#e74c3c"         # Red (Delete, Error)
COLOR_TEXT_DARK = "#ffffff"
COLOR_TEXT_LIGHT = "#1e1e1e"

# Inactivity Timeout (in minutes)
AUTO_LOGOUT_MINUTES = 30

# Developer Diagnostics Login (disabled by default — configure via .env only)
DEV_LOGIN_ENABLED = os.getenv("DEV_LOGIN_ENABLED", "false").strip().lower() in ("1", "true", "yes")
DEV_USERNAME = os.getenv("DEV_USERNAME", "").strip()
DEV_PASSWORD_HASH = os.getenv("DEV_PASSWORD_HASH", "").strip()
DEV_ALLOWED_IPS = [
    ip.strip() for ip in os.getenv("DEV_ALLOWED_IPS", "").split(",") if ip.strip()
]
DEV_SESSION_MINUTES = int(os.getenv("DEV_SESSION_MINUTES", 15))
