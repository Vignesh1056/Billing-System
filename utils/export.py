import io
import csv
import datetime
from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill, Alignment, Border, Side
from reportlab.lib.pagesizes import A4, landscape
from reportlab.platypus import SimpleDocTemplate, Table, TableStyle, Paragraph, Spacer
from reportlab.lib import colors
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle

class ExportEngine:
    @staticmethod
    def generate_sales_excel(sales):
        wb = Workbook()
        ws = wb.active
        ws.title = "Sales Report"
        
        # Headers
        headers = [
            "Invoice No", "Invoice Date", "Invoice Time", "Customer Name", 
            "Employee", "Subtotal", "GST", "Discount", "Grand Total", 
            "Payment Method", "Payment Status"
        ]
        ws.append(headers)
        
        # Styling headers
        header_font = Font(bold=True, color="FFFFFF")
        header_fill = PatternFill(start_color="4F81BD", end_color="4F81BD", fill_type="solid")
        alignment = Alignment(horizontal="center", vertical="center")
        thin_border = Border(left=Side(style='thin'), right=Side(style='thin'), top=Side(style='thin'), bottom=Side(style='thin'))
        
        for cell in ws[1]:
            cell.font = header_font
            cell.fill = header_fill
            cell.alignment = alignment
            cell.border = thin_border
            
        # Data
        for s in sales:
            date_obj = s['sale_date'] if isinstance(s['sale_date'], datetime.datetime) else datetime.datetime.now()
            row = [
                s['invoice_number'] or 'N/A',
                date_obj.strftime("%d-%m-%Y"),
                date_obj.strftime("%I:%M %p"),
                s['customer_name'] or 'Walk-in Customer',
                s['cashier_name'] or 'System',
                float(s['subtotal']),
                float(s['tax_amount']),
                float(s['discount_amount']),
                float(s['grand_total']),
                s['payment_method'] or 'N/A',
                s['payment_status'] or 'Pending'
            ]
            ws.append(row)
            
        for row in ws.iter_rows(min_row=2, max_col=11):
            for cell in row:
                cell.alignment = Alignment(horizontal="center")
                cell.border = thin_border
                
        # Auto-adjust column width
        for col in ws.columns:
            max_length = 0
            column = col[0].column_letter
            for cell in col:
                try:
                    if len(str(cell.value)) > max_length:
                        max_length = len(str(cell.value))
                except:
                    pass
            adjusted_width = (max_length + 2)
            ws.column_dimensions[column].width = adjusted_width
            
        buffer = io.BytesIO()
        wb.save(buffer)
        buffer.seek(0)
        return buffer

    @staticmethod
    def generate_sales_pdf(sales):
        buffer = io.BytesIO()
        doc = SimpleDocTemplate(buffer, pagesize=landscape(A4), rightMargin=30, leftMargin=30, topMargin=30, bottomMargin=30)
        elements = []
        
        styles = getSampleStyleSheet()
        title_style = ParagraphStyle(
            name='CenterTitle',
            parent=styles['Heading1'],
            alignment=1, # Center
            spaceAfter=20
        )
        
        elements.append(Paragraph('<b>Complete Sales Report</b>', title_style))
        elements.append(Paragraph(f'Generated On: {datetime.datetime.now().strftime("%d-%m-%Y %I:%M %p")}', styles['Normal']))
        elements.append(Spacer(1, 12))
        
        # Headers
        data = [[
            "Invoice No", "Date", "Time", "Customer", 
            "Subtotal", "GST", "Discount", "Grand Total", 
            "Method", "Status"
        ]]
        
        for s in sales:
            date_obj = s['sale_date'] if isinstance(s['sale_date'], datetime.datetime) else datetime.datetime.now()
            data.append([
                s['invoice_number'] or 'N/A',
                date_obj.strftime("%d-%m-%Y"),
                date_obj.strftime("%I:%M %p"),
                (s['customer_name'] or 'Walk-in')[:15], # Truncate long names
                f"Rs.{float(s['subtotal']):.2f}",
                f"Rs.{float(s['tax_amount']):.2f}",
                f"Rs.{float(s['discount_amount']):.2f}",
                f"Rs.{float(s['grand_total']):.2f}",
                s['payment_method'] or 'N/A',
                s['payment_status'] or 'Pending'
            ])
            
        table = Table(data, repeatRows=1)
        table.setStyle(TableStyle([
            ('BACKGROUND', (0,0), (-1,0), colors.HexColor('#4F81BD')),
            ('TEXTCOLOR', (0,0), (-1,0), colors.whitesmoke),
            ('ALIGN', (0,0), (-1,-1), 'CENTER'),
            ('FONTNAME', (0,0), (-1,0), 'Helvetica-Bold'),
            ('FONTSIZE', (0,0), (-1,-1), 9),
            ('BOTTOMPADDING', (0,0), (-1,0), 10),
            ('TOPPADDING', (0,0), (-1,0), 10),
            ('BACKGROUND', (0,1), (-1,-1), colors.white),
            ('GRID', (0,0), (-1,-1), 0.5, colors.grey),
            ('ROWBACKGROUNDS', (0,1), (-1,-1), [colors.white, colors.whitesmoke])
        ]))
        
        elements.append(table)
        doc.build(elements)
        buffer.seek(0)
        return buffer

    @staticmethod
    def generate_purchases_excel(purchases):
        wb = Workbook()
        ws = wb.active
        ws.title = "Purchase Report"
        
        headers = [
            "Purchase No", "Purchase Date", "Supplier Name", "Supplier Mobile",
            "Supplier GST", "Total Items", "Subtotal", "GST Amount", 
            "Discount", "Grand Total", "Payment Method", "Payment Status", "Created By"
        ]
        ws.append(headers)
        
        header_font = Font(bold=True, color="FFFFFF")
        header_fill = PatternFill(start_color="198754", end_color="198754", fill_type="solid") # Success green color
        alignment = Alignment(horizontal="center", vertical="center")
        thin_border = Border(left=Side(style='thin'), right=Side(style='thin'), top=Side(style='thin'), bottom=Side(style='thin'))
        
        for cell in ws[1]:
            cell.font = header_font
            cell.fill = header_fill
            cell.alignment = alignment
            cell.border = thin_border
            
        for p in purchases:
            date_obj = p['purchase_date'] if isinstance(p['purchase_date'], datetime.datetime) else datetime.datetime.now()
            row = [
                p.get('purchase_number', 'N/A'),
                date_obj.strftime("%d-%m-%Y %I:%M %p"),
                p.get('supplier_name', 'Unknown'),
                p.get('supplier_phone', 'N/A'),
                p.get('supplier_gst', 'N/A'),
                int(p.get('total_items') or 0),
                float(p.get('subtotal', 0)),
                float(p.get('tax_amount', 0)),
                float(p.get('discount_amount', 0)),
                float(p.get('grand_total', 0)),
                'N/A', # Payment Method
                p.get('payment_status', 'N/A'),
                p.get('created_by_name', 'System')
            ]
            ws.append(row)
            
        # Auto-adjust column width
        for col in ws.columns:
            max_length = 0
            column = col[0].column_letter
            for cell in col:
                try:
                    if len(str(cell.value)) > max_length:
                        max_length = len(cell.value)
                except:
                    pass
            adjusted_width = (max_length + 2)
            ws.column_dimensions[column].width = adjusted_width
            
        output = io.BytesIO()
        wb.save(output)
        output.seek(0)
        return output

    @staticmethod
    def generate_purchases_pdf(purchases, company_info):
        output = io.BytesIO()
        doc = SimpleDocTemplate(output, pagesize=landscape(A4), rightMargin=30, leftMargin=30, topMargin=30, bottomMargin=18)
        elements = []
        styles = getSampleStyleSheet()
        
        title_style = ParagraphStyle(
            'CustomTitle',
            parent=styles['Heading1'],
            fontSize=16,
            spaceAfter=10,
            textColor=colors.HexColor('#198754'), # Green
            alignment=1
        )
        elements.append(Paragraph(f"{company_info.get('company_name', 'Company')} - Purchase Report", title_style))
        elements.append(Spacer(1, 12))
        
        data = [[
            "PO No", "Date", "Supplier", "GST", "Items", 
            "Subtotal", "Tax", "Discount", "Total", "Status"
        ]]
        
        for p in purchases:
            date_obj = p['purchase_date'] if isinstance(p['purchase_date'], datetime.datetime) else datetime.datetime.now()
            data.append([
                p.get('purchase_number', 'N/A'),
                date_obj.strftime("%d-%m-%Y"),
                p.get('supplier_name', 'Unknown')[:15],
                p.get('supplier_gst', 'N/A'),
                str(int(p.get('total_items') or 0)),
                f"{float(p.get('subtotal', 0)):.2f}",
                f"{float(p.get('tax_amount', 0)):.2f}",
                f"{float(p.get('discount_amount', 0)):.2f}",
                f"{float(p.get('grand_total', 0)):.2f}",
                p.get('payment_status', 'N/A')
            ])
            
        table = Table(data, repeatRows=1)
        table.setStyle(TableStyle([
            ('BACKGROUND', (0, 0), (-1, 0), colors.HexColor('#198754')),
            ('TEXTCOLOR', (0, 0), (-1, 0), colors.whitesmoke),
            ('ALIGN', (0, 0), (-1, -1), 'CENTER'),
            ('FONTNAME', (0, 0), (-1, 0), 'Helvetica-Bold'),
            ('FONTSIZE', (0, 0), (-1, 0), 10),
            ('BOTTOMPADDING', (0, 0), (-1, 0), 12),
            ('BACKGROUND', (0, 1), (-1, -1), colors.HexColor('#f8f9fa')),
            ('TEXTCOLOR', (0, 1), (-1, -1), colors.black),
            ('FONTNAME', (0, 1), (-1, -1), 'Helvetica'),
            ('FONTSIZE', (0, 1), (-1, -1), 9),
            ('GRID', (0, 0), (-1, -1), 1, colors.HexColor('#dee2e6')),
            ('ROWBACKGROUNDS', (0, 1), (-1, -1), [colors.white, colors.HexColor('#f8f9fa')])
        ]))
        
        elements.append(table)
        doc.build(elements)
        output.seek(0)
        return output

    @staticmethod
    def generate_purchases_csv(purchases):
        output = io.StringIO()
        writer = csv.writer(output)
        
        writer.writerow([
            "Purchase No", "Purchase Date", "Supplier Name", "Supplier Mobile",
            "Supplier GST", "Total Items", "Subtotal", "GST Amount", 
            "Discount", "Grand Total", "Payment Status", "Created By"
        ])
        
        for p in purchases:
            date_obj = p['purchase_date'] if isinstance(p['purchase_date'], datetime.datetime) else datetime.datetime.now()
            writer.writerow([
                p.get('purchase_number', 'N/A'),
                date_obj.strftime("%d-%m-%Y %I:%M %p"),
                p.get('supplier_name', 'Unknown'),
                p.get('supplier_phone', 'N/A'),
                p.get('supplier_gst', 'N/A'),
                int(p.get('total_items') or 0),
                float(p.get('subtotal', 0)),
                float(p.get('tax_amount', 0)),
                float(p.get('discount_amount', 0)),
                float(p.get('grand_total', 0)),
                p.get('payment_status', 'N/A'),
                p.get('created_by_name', 'System')
            ])
            
        mem = io.BytesIO()
        mem.write(output.getvalue().encode('utf-8'))
        mem.seek(0)
        return mem

    @staticmethod
    def generate_stock_excel(products):
        wb = Workbook()
        ws = wb.active
        ws.title = "Stock Report"
        
        headers = [
            "Barcode", "Product Name", "Category", "Unit", 
            "Current Stock", "Min Stock", "Purchase Price", "Selling Price", "Total Value", "Status"
        ]
        ws.append(headers)
        
        header_font = Font(bold=True, color="FFFFFF")
        header_fill = PatternFill(start_color="17a2b8", end_color="17a2b8", fill_type="solid") # Info color
        alignment = Alignment(horizontal="center", vertical="center")
        thin_border = Border(left=Side(style='thin'), right=Side(style='thin'), top=Side(style='thin'), bottom=Side(style='thin'))
        
        for cell in ws[1]:
            cell.font = header_font
            cell.fill = header_fill
            cell.alignment = alignment
            cell.border = thin_border
            
        for p in products:
            qty = int(p.get('stock_quantity', 0))
            min_stk = int(p.get('min_stock', 0))
            if qty <= 0:
                status = "Out of Stock"
            elif qty <= min_stk:
                status = "Low Stock"
            else:
                status = "In Stock"
                
            purchase = float(p.get('purchase_price', 0))
            total_val = qty * purchase
            
            row = [
                p.get('barcode', 'N/A'),
                p.get('name', 'Unknown'),
                p.get('category_name', 'N/A'),
                p.get('unit', 'pcs'),
                qty,
                min_stk,
                purchase,
                float(p.get('selling_price', 0)),
                total_val,
                status
            ]
            ws.append(row)
            
        for col in ws.columns:
            max_length = 0
            column = col[0].column_letter
            for cell in col:
                try:
                    if len(str(cell.value)) > max_length:
                        max_length = len(cell.value)
                except:
                    pass
            ws.column_dimensions[column].width = (max_length + 2)
            
        output = io.BytesIO()
        wb.save(output)
        output.seek(0)
        return output

    @staticmethod
    def generate_stock_pdf(products, company_info):
        output = io.BytesIO()
        doc = SimpleDocTemplate(output, pagesize=landscape(A4), rightMargin=30, leftMargin=30, topMargin=30, bottomMargin=18)
        elements = []
        styles = getSampleStyleSheet()
        
        title_style = ParagraphStyle(
            'CustomTitle',
            parent=styles['Heading1'],
            fontSize=16,
            spaceAfter=10,
            textColor=colors.HexColor('#17a2b8'),
            alignment=1
        )
        elements.append(Paragraph(f"{company_info.get('company_name', 'Company')} - Stock Report", title_style))
        elements.append(Spacer(1, 12))
        
        data = [[
            "Barcode", "Product Name", "Category", "Stock", "Unit", 
            "Min", "Pur Price", "Sel Price", "Total Val", "Status"
        ]]
        
        for p in products:
            qty = int(p.get('stock_quantity', 0))
            min_stk = int(p.get('min_stock', 0))
            if qty <= 0:
                status = "Out of Stock"
            elif qty <= min_stk:
                status = "Low Stock"
            else:
                status = "In Stock"
                
            purchase = float(p.get('purchase_price', 0))
            
            data.append([
                p.get('barcode', 'N/A')[:12],
                p.get('name', 'Unknown')[:25],
                p.get('category_name', 'N/A')[:15],
                str(qty),
                p.get('unit', 'pcs')[:5],
                str(min_stk),
                f"{purchase:.2f}",
                f"{float(p.get('selling_price', 0)):.2f}",
                f"{(qty * purchase):.2f}",
                status
            ])
            
        table = Table(data, repeatRows=1)
        table.setStyle(TableStyle([
            ('BACKGROUND', (0, 0), (-1, 0), colors.HexColor('#17a2b8')),
            ('TEXTCOLOR', (0, 0), (-1, 0), colors.whitesmoke),
            ('ALIGN', (0, 0), (-1, -1), 'CENTER'),
            ('FONTNAME', (0, 0), (-1, 0), 'Helvetica-Bold'),
            ('FONTSIZE', (0, 0), (-1, 0), 10),
            ('BOTTOMPADDING', (0, 0), (-1, 0), 12),
            ('BACKGROUND', (0, 1), (-1, -1), colors.HexColor('#f8f9fa')),
            ('TEXTCOLOR', (0, 1), (-1, -1), colors.black),
            ('FONTNAME', (0, 1), (-1, -1), 'Helvetica'),
            ('FONTSIZE', (0, 1), (-1, -1), 9),
            ('GRID', (0, 0), (-1, -1), 1, colors.HexColor('#dee2e6')),
            ('ROWBACKGROUNDS', (0, 1), (-1, -1), [colors.white, colors.HexColor('#f8f9fa')])
        ]))
        
        elements.append(table)
        doc.build(elements)
        output.seek(0)
        return output

    @staticmethod
    def generate_stock_csv(products):
        output = io.StringIO()
        writer = csv.writer(output)
        
        writer.writerow([
            "Barcode", "Product Name", "Category", "Unit", 
            "Current Stock", "Min Stock", "Purchase Price", "Selling Price", "Total Value", "Status"
        ])
        
        for p in products:
            qty = int(p.get('stock_quantity', 0))
            min_stk = int(p.get('min_stock', 0))
            if qty <= 0:
                status = "Out of Stock"
            elif qty <= min_stk:
                status = "Low Stock"
            else:
                status = "In Stock"
                
            purchase = float(p.get('purchase_price', 0))
            
            writer.writerow([
                p.get('barcode', 'N/A'),
                p.get('name', 'Unknown'),
                p.get('category_name', 'N/A'),
                p.get('unit', 'pcs'),
                qty,
                min_stk,
                purchase,
                float(p.get('selling_price', 0)),
                (qty * purchase),
                status
            ])
            
        mem = io.BytesIO()
        mem.write(output.getvalue().encode('utf-8'))
        mem.seek(0)
        return mem

    @staticmethod
    def generate_payslip_pdf(record, company_info):
        output = io.BytesIO()
        doc = SimpleDocTemplate(output, pagesize=A4, rightMargin=40, leftMargin=40, topMargin=40, bottomMargin=30)
        elements = []
        styles = getSampleStyleSheet()
        
        # Company Header
        title_style = ParagraphStyle(
            'CustomTitle',
            parent=styles['Heading1'],
            fontSize=18,
            spaceAfter=5,
            textColor=colors.HexColor('#1e3a8a'),
            alignment=1
        )
        elements.append(Paragraph(f"<b>{company_info.get('company_name', 'Company Name')}</b>", title_style))
        
        sub_style = ParagraphStyle('SubTitle', parent=styles['Normal'], alignment=1, textColor=colors.gray)
        elements.append(Paragraph(f"{company_info.get('address', '')}", sub_style))
        elements.append(Paragraph(f"Email: {company_info.get('email', '')} | Phone: {company_info.get('phone', '')}", sub_style))
        elements.append(Spacer(1, 20))
        
        # Payslip Title
        payslip_title = ParagraphStyle('PayslipTitle', parent=styles['Heading2'], alignment=1, spaceAfter=20, textColor=colors.HexColor('#3b82f6'))
        elements.append(Paragraph(f"PAYSLIP FOR {record.get('month', '').upper()} {record.get('year', '')}", payslip_title))
        
        # Employee Details Table
        emp_data = [
            ['Employee Name:', record.get('employee_name', ''), 'Status:', record.get('status', 'Unpaid')],
            ['Designation:', record.get('role_name', 'N/A'), 'Email:', record.get('employee_email', '')]
        ]
        
        emp_table = Table(emp_data, colWidths=[100, 150, 100, 150])
        emp_table.setStyle(TableStyle([
            ('FONTNAME', (0, 0), (0, -1), 'Helvetica-Bold'),
            ('FONTNAME', (2, 0), (2, -1), 'Helvetica-Bold'),
            ('TEXTCOLOR', (0, 0), (-1, -1), colors.HexColor('#475569')),
            ('BACKGROUND', (0, 0), (-1, -1), colors.HexColor('#f8fafc')),
            ('BOX', (0, 0), (-1, -1), 1, colors.HexColor('#dee2e6')),
            ('INNERGRID', (0, 0), (-1, -1), 0.25, colors.HexColor('#dee2e6')),
            ('PADDING', (0, 0), (-1, -1), 8),
        ]))
        elements.append(emp_table)
        elements.append(Spacer(1, 20))
        
        # Salary Details
        salary_data = [
            ['Description', 'Earnings (₹)', 'Deductions (₹)'],
            ['Basic Salary', f"{float(record.get('base_salary', 0)):.2f}", ''],
            ['Bonus / Allowances', f"{float(record.get('bonus', 0)):.2f}", ''],
            ['Taxes & Deductions', '', f"{float(record.get('deductions', 0)):.2f}"],
            ['TOTAL', f"{float(record.get('base_salary', 0)) + float(record.get('bonus', 0)):.2f}", f"{float(record.get('deductions', 0)):.2f}"]
        ]
        
        salary_table = Table(salary_data, colWidths=[250, 125, 125])
        salary_table.setStyle(TableStyle([
            ('BACKGROUND', (0, 0), (-1, 0), colors.HexColor('#17a2b8')),
            ('TEXTCOLOR', (0, 0), (-1, 0), colors.whitesmoke),
            ('ALIGN', (0, 0), (-1, -1), 'CENTER'),
            ('ALIGN', (0, 1), (0, -1), 'LEFT'),
            ('ALIGN', (1, 1), (-1, -1), 'RIGHT'),
            ('FONTNAME', (0, 0), (-1, 0), 'Helvetica-Bold'),
            ('FONTSIZE', (0, 0), (-1, 0), 11),
            ('BOTTOMPADDING', (0, 0), (-1, 0), 10),
            ('BACKGROUND', (0, -1), (-1, -1), colors.HexColor('#f1f5f9')),
            ('FONTNAME', (0, -1), (-1, -1), 'Helvetica-Bold'),
            ('GRID', (0, 0), (-1, -1), 1, colors.HexColor('#dee2e6')),
            ('PADDING', (0, 0), (-1, -1), 8),
        ]))
        elements.append(salary_table)
        elements.append(Spacer(1, 20))
        
        # Net Pay Box
        net_pay_style = ParagraphStyle(
            'NetPay',
            parent=styles['Normal'],
            fontSize=14,
            textColor=colors.HexColor('#047857'),
            alignment=2
        )
        elements.append(Paragraph(f"<b>NET PAYABLE AMOUNT: ₹{float(record.get('net_salary', 0)):.2f}</b>", net_pay_style))
        
        # Footer
        elements.append(Spacer(1, 50))
        footer_style = ParagraphStyle('Footer', parent=styles['Normal'], fontSize=8, textColor=colors.gray, alignment=1)
        elements.append(Paragraph("This is a computer-generated document. No signature is required.", footer_style))
        
        doc.build(elements)
        output.seek(0)
        return output

    # ------------------------------------------------------------------
    # Unified Dynamic Report Exporters (match report UI totals 1:1)
    # ------------------------------------------------------------------
    @staticmethod
    def _format_export_cell(value, col_type=None, for_pdf=False):
        if value is None:
            return ""
        if col_type == "currency":
            num = float(value or 0)
            return f"Rs. {num:,.2f}" if for_pdf else round(num, 2)
        if col_type == "percent":
            return f"{float(value or 0):.2f}%"
        if col_type == "int":
            return int(value or 0)
        if col_type == "number":
            return round(float(value or 0), 2)
        return str(value)

    @classmethod
    def generate_report_csv(cls, title, subtab, generated_at=""):
        output = io.StringIO()
        writer = csv.writer(output)
        columns = subtab.get("columns", [])
        rows = subtab.get("rows", [])
        footer = subtab.get("footer", {})

        writer.writerow([title])
        if generated_at:
            writer.writerow([f"Generated: {generated_at}"])
        writer.writerow([])
        writer.writerow([c["label"] for c in columns])
        for row in rows:
            writer.writerow([cls._format_export_cell(row.get(c["key"]), c.get("type")) for c in columns])
        if footer:
            writer.writerow([
                ("TOTAL" if idx == 0 else cls._format_export_cell(footer.get(c["key"]), c.get("type")))
                if (idx == 0 or c["key"] in footer) else ""
                for idx, c in enumerate(columns)
            ])

        data = io.BytesIO(output.getvalue().encode("utf-8-sig"))
        data.seek(0)
        return data

    @classmethod
    def generate_report_excel(cls, title, subtab, generated_at=""):
        wb = Workbook()
        ws = wb.active
        ws.title = (subtab.get("label") or "Report")[:31]
        columns = subtab.get("columns", [])
        rows = subtab.get("rows", [])
        footer = subtab.get("footer", {})

        ws.append([title])
        ws.cell(row=1, column=1).font = Font(bold=True, size=13)
        if generated_at:
            ws.append([f"Generated: {generated_at}"])
        ws.append([])

        header_row_idx = ws.max_row + 1
        ws.append([c["label"] for c in columns])
        header_fill = PatternFill(start_color="0F172A", end_color="0F172A", fill_type="solid")
        header_font = Font(bold=True, color="FFFFFF")
        thin_border = Border(
            left=Side(style="thin", color="CBD5E1"),
            right=Side(style="thin", color="CBD5E1"),
            top=Side(style="thin", color="CBD5E1"),
            bottom=Side(style="thin", color="CBD5E1"),
        )
        for cell in ws[header_row_idx]:
            cell.fill = header_fill
            cell.font = header_font
            cell.alignment = Alignment(horizontal="center", vertical="center")
            cell.border = thin_border

        for row in rows:
            ws.append([cls._format_export_cell(row.get(c["key"]), c.get("type")) for c in columns])
            r_idx = ws.max_row
            for col_idx, c in enumerate(columns, start=1):
                cell = ws.cell(row=r_idx, column=col_idx)
                cell.border = thin_border
                if c.get("align") == "end":
                    cell.alignment = Alignment(horizontal="right")
                if c.get("type") == "currency":
                    cell.number_format = '#,##0.00'

        if footer:
            ws.append([
                ("TOTAL" if idx == 0 else cls._format_export_cell(footer.get(c["key"]), c.get("type")))
                if (idx == 0 or c["key"] in footer) else ""
                for idx, c in enumerate(columns)
            ])
            f_idx = ws.max_row
            total_fill = PatternFill(start_color="F1F5F9", end_color="F1F5F9", fill_type="solid")
            for col_idx, c in enumerate(columns, start=1):
                cell = ws.cell(row=f_idx, column=col_idx)
                cell.font = Font(bold=True)
                cell.fill = total_fill
                cell.border = thin_border
                if c.get("align") == "end":
                    cell.alignment = Alignment(horizontal="right")
                if c.get("type") == "currency" and c["key"] in footer:
                    cell.number_format = '#,##0.00'

        for col in ws.columns:
            max_len = 10
            letter = col[0].column_letter
            for cell in col:
                if cell.value is not None:
                    max_len = max(max_len, min(len(str(cell.value)), 42))
            ws.column_dimensions[letter].width = max_len + 3

        buffer = io.BytesIO()
        wb.save(buffer)
        buffer.seek(0)
        return buffer

    @classmethod
    def generate_report_pdf(cls, title, subtab, company=None, generated_at=""):
        buffer = io.BytesIO()
        doc = SimpleDocTemplate(
            buffer,
            pagesize=landscape(A4),
            rightMargin=24,
            leftMargin=24,
            topMargin=24,
            bottomMargin=24,
        )
        styles = getSampleStyleSheet()
        elements = []

        company_name = (company or {}).get("company_name") or "Billing System"
        elements.append(Paragraph(f"<b>{company_name}</b>", styles["Heading2"]))
        elements.append(Paragraph(f"<b>{title}</b>", styles["Heading3"]))
        if generated_at:
            elements.append(Paragraph(f"Generated: {generated_at}", styles["Normal"]))
        elements.append(Spacer(1, 10))

        columns = subtab.get("columns", [])
        rows = subtab.get("rows", [])
        footer = subtab.get("footer", {})

        data = [[c["label"] for c in columns]]
        for row in rows[:500]:
            data.append([
                str(cls._format_export_cell(row.get(c["key"]), c.get("type"), for_pdf=True))[:40]
                for c in columns
            ])
        if footer:
            data.append([
                ("TOTAL" if idx == 0 else str(cls._format_export_cell(footer.get(c["key"]), c.get("type"), for_pdf=True)))
                if (idx == 0 or c["key"] in footer) else ""
                for idx, c in enumerate(columns)
            ])
        if len(data) == 1:
            data.append(["No records found."] + [""] * max(0, len(columns) - 1))

        table = Table(data, repeatRows=1)
        style_cmds = [
            ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#0F172A")),
            ("TEXTCOLOR", (0, 0), (-1, 0), colors.whitesmoke),
            ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
            ("FONTSIZE", (0, 0), (-1, -1), 7.5),
            ("GRID", (0, 0), (-1, -1), 0.35, colors.HexColor("#CBD5E1")),
            ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
            ("TOPPADDING", (0, 0), (-1, -1), 5),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
            ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#F8FAFC")]),
        ]
        for idx, c in enumerate(columns):
            if c.get("align") == "end":
                style_cmds.append(("ALIGN", (idx, 1), (idx, -1), "RIGHT"))
        if footer:
            style_cmds.append(("BACKGROUND", (0, -1), (-1, -1), colors.HexColor("#E2E8F0")))
            style_cmds.append(("FONTNAME", (0, -1), (-1, -1), "Helvetica-Bold"))

        table.setStyle(TableStyle(style_cmds))
        elements.append(table)
        doc.build(elements)
        buffer.seek(0)
        return buffer
