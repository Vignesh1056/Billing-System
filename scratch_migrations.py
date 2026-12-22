from database import Database
import logging

logger = logging.getLogger("migration")

def run_migrations():
    logger.info("Starting safely targeted schema migrations...")
    
    # 1. Add round_off to sales
    try:
        cols = Database.fetch_all("SHOW COLUMNS FROM sales LIKE 'round_off'")
        if not cols:
            logger.info("Adding 'round_off' to sales table...")
            Database.execute_query("ALTER TABLE sales ADD COLUMN round_off DECIMAL(10,2) DEFAULT 0.00")
            logger.info("Successfully added round_off.")
        else:
            logger.info("'round_off' already exists in sales.")
    except Exception as e:
        logger.error(f"Error migrating sales: {e}")

    # 2. Add cheque_amount to payments
    try:
        cols = Database.fetch_all("SHOW COLUMNS FROM payments LIKE 'cheque_amount'")
        if not cols:
            logger.info("Adding 'cheque_amount' to payments table...")
            Database.execute_query("ALTER TABLE payments ADD COLUMN cheque_amount DECIMAL(10,2) DEFAULT 0.00")
            logger.info("Successfully added cheque_amount.")
        else:
            logger.info("'cheque_amount' already exists in payments.")
    except Exception as e:
        logger.error(f"Error migrating cheque_amount: {e}")

    # 3. Add bank_transfer_amount to payments
    try:
        cols = Database.fetch_all("SHOW COLUMNS FROM payments LIKE 'bank_transfer_amount'")
        if not cols:
            logger.info("Adding 'bank_transfer_amount' to payments table...")
            Database.execute_query("ALTER TABLE payments ADD COLUMN bank_transfer_amount DECIMAL(10,2) DEFAULT 0.00")
            logger.info("Successfully added bank_transfer_amount.")
        else:
            logger.info("'bank_transfer_amount' already exists in payments.")
    except Exception as e:
        logger.error(f"Error migrating bank_transfer_amount: {e}")

    # 4. Add debit_card_amount to payments (since user requested Card separation or Card split? Wait, user asked for Credit Card, Debit Card. We have 'card_amount'. Let's keep card_amount for both or add credit_card_amount and debit_card_amount. I'll add them to be thorough.)
    for col_name in ['credit_card_amount', 'debit_card_amount']:
        try:
            cols = Database.fetch_all(f"SHOW COLUMNS FROM payments LIKE '{col_name}'")
            if not cols:
                logger.info(f"Adding '{col_name}' to payments table...")
                Database.execute_query(f"ALTER TABLE payments ADD COLUMN {col_name} DECIMAL(10,2) DEFAULT 0.00")
                logger.info(f"Successfully added {col_name}.")
            else:
                logger.info(f"'{col_name}' already exists in payments.")
        except Exception as e:
            logger.error(f"Error migrating {col_name}: {e}")

if __name__ == '__main__':
    logging.basicConfig(level=logging.INFO)
    run_migrations()
