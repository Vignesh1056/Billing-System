import os, sys
sys.path.insert(0, os.path.abspath('.'))
from database import Database
Database.initialize()
try:
    Database.execute_query("ALTER TABLE company_settings ADD COLUMN employee_prefix VARCHAR(20) DEFAULT 'EMP'")
    print("Added employee_prefix")
except Exception as e:
    print(e)
try:
    Database.execute_query("ALTER TABLE users ADD CONSTRAINT emp_id_unique UNIQUE(emp_id)")
    print("Added UNIQUE constraint to emp_id")
except Exception as e:
    print(e)
