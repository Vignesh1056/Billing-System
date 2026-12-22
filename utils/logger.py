import logging
import os
from config import settings

class LogManager:
    """Manages system loggers and handles formatted output to files and console."""
    
    _initialized = False

    @classmethod
    def setup_logging(cls):
        """Sets up file logging configurations."""
        if cls._initialized:
            return
            
        log_dir = os.path.join(settings.BASE_DIR, "logs")
        os.makedirs(log_dir, exist_ok=True)
        log_file = os.path.join(log_dir, "system.log")

        # Root Logger configuration
        logging.basicConfig(
            level=logging.INFO,
            format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
            handlers=[
                logging.FileHandler(log_file, encoding="utf-8"),
                logging.StreamHandler()
            ]
        )
        cls._initialized = True

    @classmethod
    def get_logger(cls, name):
        """Returns a configured logger instance."""
        if not cls._initialized:
            cls.setup_logging()
        return logging.getLogger(name)
