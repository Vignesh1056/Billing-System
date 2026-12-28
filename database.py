import mysql.connector
from mysql.connector import pooling
import mysql.connector.cursor
import time
from config import settings
from utils.logger import LogManager

logger = LogManager.get_logger("database")

class Database:
    """Manages the MySQL database connection pool and execution helpers."""
    
    _pool = None

    @classmethod
    def initialize(cls):
        """Initializes the connection pool using config settings."""
        if cls._pool is not None:
            return True

        db_config = {
            "host": settings.DB_HOST,
            "user": settings.DB_USER,
            "password": settings.DB_PASSWORD,
            "port": settings.DB_PORT,
            "database": settings.DB_NAME,
            "pool_name": "billing_system_pool",
            "pool_size": 10,
            "autocommit": True
        }

        try:
            logger.info("Initializing MySQL connection pool...")
            cls._pool = pooling.MySQLConnectionPool(**db_config)
            logger.info("Database connection pool initialized successfully.")
            return True
        except mysql.connector.Error as err:
            logger.critical(f"Failed to initialize connection pool: {err}")
            # Try to connect without specifying database to check if DB needs to be created
            try:
                temp_config = db_config.copy()
                temp_config.pop("database")
                temp_config.pop("pool_name")
                temp_config.pop("pool_size")
                conn = mysql.connector.connect(**temp_config)
                cursor = conn.cursor()
                cursor.execute(f"CREATE DATABASE IF NOT EXISTS `{settings.DB_NAME.replace('`', '``')}`")
                cursor.close()
                conn.close()
                # Retry initializing pool
                cls._pool = pooling.MySQLConnectionPool(**db_config)
                logger.info(f"Database {settings.DB_NAME} created and pool initialized.")
                return True
            except Exception as e:
                logger.critical(f"Critical error on DB auto-creation: {e}")
                return False

    @classmethod
    def get_connection(cls):
        """Retrieves a connection from the pool. Re-initializes pool if necessary."""
        if cls._pool is None:
            cls.initialize()
        
        if cls._pool is None:
            raise mysql.connector.Error(msg="Database pool is not initialized.")
            
        retries = 3
        while retries > 0:
            try:
                return cls._pool.get_connection()
            except mysql.connector.Error as err:
                logger.warning(f"Failed to retrieve connection from pool: {err}. Retrying...")
                retries -= 1
                time.sleep(0.5)
        raise mysql.connector.Error(msg="Database connection timeout.")

    @classmethod
    def check_connection(cls):
        """Tests if the database server is online and reachable."""
        try:
            conn = cls.get_connection()
            conn.ping(reconnect=True)
            cursor = conn.cursor()
            cursor.execute("SELECT 1")
            cursor.fetchone()
            cursor.close()
            conn.close()
            return True
        except Exception as e:
            logger.error(f"Database connection check failed: {e}")
            return False

    @classmethod
    def execute_query(cls, query, params=None):
        """Executes INSERT, UPDATE, DELETE queries. Returns the last insert ID or rowcount."""
        conn = None
        cursor = None
        try:
            conn = cls.get_connection()
            cursor = conn.cursor()
            cursor.execute(query, params or ())
            conn.commit()
            last_id = cursor.lastrowid
            affected_rows = cursor.rowcount
            return last_id if last_id else affected_rows
        except mysql.connector.Error as err:
            logger.error(f"SQL Execution Error: Query: {query} | Error: {err}")
            if conn:
                try:
                    conn.rollback()
                except Exception:
                    pass
            raise err
        finally:
            if cursor:
                try:
                    cursor.close()
                except Exception:
                    pass
            if conn:
                try:
                    conn.close()
                except Exception:
                    pass

    @classmethod
    def fetch_all(cls, query, params=None):
        """Fetches all rows of a SELECT query as a list of dictionaries."""
        conn = None
        cursor = None
        try:
            conn = cls.get_connection()
            cursor = conn.cursor(dictionary=True)
            cursor.execute(query, params or ())
            return cursor.fetchall()
        except mysql.connector.Error as err:
            logger.error(f"SQL FetchAll Error: Query: {query} | Error: {err}")
            return []
        finally:
            if cursor:
                try:
                    cursor.close()
                except Exception:
                    pass
            if conn:
                try:
                    conn.close()
                except Exception:
                    pass

    @classmethod
    def fetch_one(cls, query, params=None):
        """Fetches a single row of a SELECT query as a dictionary."""
        conn = None
        cursor = None
        try:
            conn = cls.get_connection()
            cursor = conn.cursor(dictionary=True)
            cursor.execute(query, params or ())
            return cursor.fetchone()
        except mysql.connector.Error as err:
            logger.error(f"SQL FetchOne Error: Query: {query} | Error: {err}")
            return None
        finally:
            if cursor:
                try:
                    cursor.close()
                except Exception:
                    pass
            if conn:
                try:
                    conn.close()
                except Exception:
                    pass

    @classmethod
    def execute_transaction(cls, statements):
        """
        Executes a sequence of queries within a single transaction block.
        statements: list of tuples (query_string, params_tuple)
        """
        conn = None
        cursor = None
        try:
            conn = cls.get_connection()
            conn.autocommit = False  # Start transaction
            cursor = conn.cursor()
            
            last_ids = []
            for query, params in statements:
                cursor.execute(query, params or ())
                last_ids.append(cursor.lastrowid)
                
            conn.commit()
            return last_ids
        except mysql.connector.Error as err:
            logger.error(f"SQL Transaction Error: {err}. Rolling back...")
            if conn:
                try:
                    conn.rollback()
                except mysql.connector.Error:
                    pass
            raise err
        finally:
            if cursor:
                cursor.close()
            if conn:
                try:
                    conn.autocommit = True
                except mysql.connector.Error:
                    pass
                conn.close()
