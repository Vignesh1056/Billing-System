from database import Database
from utils.logger import LogManager
import json

logger = LogManager.get_logger("generic_model")


class GenericModel:
    @staticmethod
    def create_table_if_not_exists():
        query = """
            CREATE TABLE IF NOT EXISTS erp_generic_data (
                id INT AUTO_INCREMENT PRIMARY KEY,
                module_name VARCHAR(100) NOT NULL,
                data_json TEXT,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP
            )
        """
        Database.execute_query(query)

    @staticmethod
    def get_all_records(module_name):
        GenericModel.create_table_if_not_exists()
        query = "SELECT * FROM erp_generic_data WHERE module_name = %s ORDER BY created_at DESC"
        records = Database.fetch_all(query, (module_name,))
        for r in records:
            try:
                r['data'] = json.loads(r['data_json']) if r['data_json'] else {}
            except (TypeError, ValueError):
                r['data'] = {}
        return records

    @staticmethod
    def get_record(id):
        GenericModel.create_table_if_not_exists()
        query = "SELECT * FROM erp_generic_data WHERE id = %s"
        record = Database.fetch_one(query, (id,))
        if record:
            try:
                record['data'] = json.loads(record['data_json']) if record['data_json'] else {}
            except (TypeError, ValueError):
                record['data'] = {}
        return record

    @staticmethod
    def add_record(module_name, data_dict):
        try:
            GenericModel.create_table_if_not_exists()
            query = "INSERT INTO erp_generic_data (module_name, data_json) VALUES (%s, %s)"
            Database.execute_query(query, (module_name, json.dumps(data_dict)))
            return True
        except Exception as e:
            logger.error(f"Error adding generic record to {module_name}: {e}")
            return False

    @staticmethod
    def update_record(id, data_dict):
        try:
            GenericModel.create_table_if_not_exists()
            query = "UPDATE erp_generic_data SET data_json = %s WHERE id = %s"
            return Database.execute_query(query, (json.dumps(data_dict), id)) >= 0
        except Exception as e:
            logger.error(f"Error updating generic record {id}: {e}")
            return False

    @staticmethod
    def delete_record(id):
        try:
            GenericModel.create_table_if_not_exists()
            query = "DELETE FROM erp_generic_data WHERE id = %s"
            return Database.execute_query(query, (id,)) > 0
        except Exception as e:
            logger.error(f"Error deleting generic record {id}: {e}")
            return False

    @staticmethod
    def get_settings(module_name):
        """For settings pages, we assume only one record exists per module."""
        records = GenericModel.get_all_records(module_name)
        if records:
            return records[0]['data']
        return {}

    @staticmethod
    def update_settings(module_name, data_dict):
        """Creates or updates the single settings record for a module."""
        records = GenericModel.get_all_records(module_name)
        if records:
            return GenericModel.update_record(records[0]['id'], data_dict)
        else:
            return GenericModel.add_record(module_name, data_dict)
