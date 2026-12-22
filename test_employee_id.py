import os, sys
sys.path.insert(0, os.path.abspath('.'))
from database import Database
from models.user_model import UserModel

Database.initialize()
print("Next default ID (EMP):", UserModel.get_next_employee_id('EMP'))
print("Next custom ID (AJEMP):", UserModel.get_next_employee_id('AJEMP'))
