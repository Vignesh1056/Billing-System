import os
import barcode
from barcode.writer import ImageWriter
import qrcode
from config import settings
from utils.logger import LogManager

logger = LogManager.get_logger("barcode_generator")

class BarcodeGenerator:
    """Utility to generate scannable barcodes and QR codes for items and invoices."""

    @staticmethod
    def generate_barcode(data, filename_prefix="barcode"):
        """
        Generates a Code 128 barcode image.
        Returns the absolute path of the generated image or None.
        """
        if not data:
            return None
            
        temp_dir = os.path.join(settings.ASSETS_DIR, "temp")
        os.makedirs(temp_dir, exist_ok=True)
        filepath = os.path.join(temp_dir, f"{filename_prefix}_{data}")

        try:
            # Code 128 is highly flexible for general alphanumeric text
            code_type = barcode.get_barcode_class("code128")
            bar = code_type(data, writer=ImageWriter())
            # Save returns file path with .png extension added automatically
            saved_path = bar.save(filepath, options={"module_width": 0.2, "module_height": 10.0, "font_size": 8})
            logger.info(f"Barcode generated: {saved_path}")
            return saved_path
        except Exception as e:
            logger.error(f"Error generating barcode for {data}: {e}")
            return None

    @staticmethod
    def generate_qrcode(data, filename_prefix="qrcode"):
        """
        Generates a QR code image.
        Returns the absolute path of the generated image or None.
        """
        if not data:
            return None

        temp_dir = os.path.join(settings.ASSETS_DIR, "temp")
        os.makedirs(temp_dir, exist_ok=True)
        filepath = os.path.join(temp_dir, f"{filename_prefix}_{int(os.getpid())}.png")

        try:
            qr = qrcode.QRCode(
                version=1,
                error_correction=qrcode.constants.ERROR_CORRECT_L,
                box_size=10,
                border=4,
            )
            qr.add_data(data)
            qr.make(fit=True)

            img = qr.make_image(fill_color="black", back_color="white")
            img.save(filepath)
            logger.info(f"QR code generated: {filepath}")
            return filepath
        except Exception as e:
            logger.error(f"Error generating QR code for {data}: {e}")
            return None
            
    @staticmethod
    def clean_temp_files():
        """Cleans up the temporary barcode/QR files in assets/temp."""
        temp_dir = os.path.join(settings.ASSETS_DIR, "temp")
        if not os.path.exists(temp_dir):
            return
            
        for file in os.listdir(temp_dir):
            file_path = os.path.join(temp_dir, file)
            try:
                if os.path.isfile(file_path):
                    os.unlink(file_path)
            except Exception as e:
                logger.error(f"Failed to delete temp file {file_path}: {e}")
