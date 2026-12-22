import os
import openpyxl
from openpyxl.styles import Font, PatternFill, Alignment, Border, Side
from openpyxl.utils import get_column_letter
from utils.logger import LogManager

logger = LogManager.get_logger("excel_exporter")

class ExcelExporter:
    """Helper to export database tables and reports into professional Excel sheets using openpyxl."""

    @staticmethod
    def export_report(filepath, headers, data, sheet_title="Report"):
        """
        Exports a generic dataset to a styled Excel worksheet.
        headers: list of column name strings
        data: list of dicts (or tuples/lists) matching the columns
        """
        logger.info(f"Exporting Excel report to {filepath}")
        try:
            wb = openpyxl.Workbook()
            ws = wb.active
            ws.title = sheet_title
            
            # Show grid lines
            ws.views.sheetView[0].showGridLines = True

            # Premium styling colors (Blue theme)
            header_fill = PatternFill(start_color="1F6AA5", end_color="1F6AA5", fill_type="solid")
            header_font = Font(name="Calibri", size=11, bold=True, color="FFFFFF")
            data_font = Font(name="Calibri", size=11, color="000000")
            
            # Alignments
            align_center = Alignment(horizontal="center", vertical="center")
            align_left = Alignment(horizontal="left", vertical="center")
            align_right = Alignment(horizontal="right", vertical="center")
            
            # Thin borders
            thin_border = Border(
                left=Side(style='thin', color='E0E0E0'),
                right=Side(style='thin', color='E0E0E0'),
                top=Side(style='thin', color='E0E0E0'),
                bottom=Side(style='thin', color='E0E0E0')
            )

            # Write Headers
            for col_idx, header in enumerate(headers, 1):
                cell = ws.cell(row=1, column=col_idx)
                cell.value = header
                cell.font = header_font
                cell.fill = header_fill
                cell.alignment = align_center
                cell.border = thin_border
            
            ws.row_dimensions[1].height = 25

            # Write Data
            for row_idx, row_data in enumerate(data, 2):
                ws.row_dimensions[row_idx].height = 20
                for col_idx, key in enumerate(headers, 1):
                    cell = ws.cell(row=row_idx, column=col_idx)
                    
                    # Row data can be dict or list/tuple
                    val = None
                    if isinstance(row_data, dict):
                        # Try case-insensitive matching or exact matching
                        val = row_data.get(key)
                        if val is None:
                            # Try to match key by lowercase without spaces
                            norm_key = key.lower().replace(" ", "_")
                            for dk in row_data.keys():
                                if dk.lower().replace(" ", "_") == norm_key:
                                    val = row_data[dk]
                                    break
                    elif isinstance(row_data, (list, tuple)):
                        if col_idx - 1 < len(row_data):
                            val = row_data[col_idx - 1]
                    
                    cell.value = val
                    cell.font = data_font
                    cell.border = thin_border
                    
                    # Formatting and alignments
                    if isinstance(val, (int, float)):
                        cell.alignment = align_right
                        if "amount" in key.lower() or "price" in key.lower() or "total" in key.lower() or "revenue" in key.lower() or "margin" in key.lower():
                            cell.number_format = '"₹"#,##0.00'
                        else:
                            cell.number_format = '#,##0'
                    elif isinstance(val, str) and (val.startswith("INV-") or val.startswith("PO-")):
                        cell.alignment = align_center
                    else:
                        cell.alignment = align_left

            # Autofit column widths
            for col in ws.columns:
                max_len = 0
                col_letter = get_column_letter(col[0].column)
                for cell in col:
                    try:
                        if cell.value:
                            max_len = max(max_len, len(str(cell.value)))
                    except:
                        pass
                ws.column_dimensions[col_letter].width = max(max_len + 3, 12)

            # Ensure parent directories exist
            os.makedirs(os.path.dirname(filepath), exist_ok=True)
            wb.save(filepath)
            logger.info("Excel report compiled successfully.")
            return filepath
        except Exception as e:
            logger.critical(f"Failed to export Excel report: {e}")
            raise e
