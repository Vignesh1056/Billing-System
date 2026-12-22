import os
from datetime import datetime
from reportlab.lib.pagesizes import A4
from reportlab.lib import colors
from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle, Image
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
from reportlab.lib.units import inch
from config import settings
from utils.barcode_generator import BarcodeGenerator
from utils.logger import LogManager

logger = LogManager.get_logger("pdf_generator")

class PDFInvoiceGenerator:
    """Generates standard-compliant professional PDF invoices for sales and purchase receipts."""

    @staticmethod
    def generate_invoice(sale, items, payment, company_settings, output_path=None):
        """
        Generates a professional A4 sales invoice PDF.
        sale: dict of sale summary
        items: list of sale item dicts
        payment: dict of payment details
        company_settings: dict of settings details
        output_path: Optional custom path. If None, saves in invoice/
        """
        invoice_number = sale['invoice_number']
        if not output_path:
            output_path = os.path.join(settings.INVOICES_DIR, f"{invoice_number}.pdf")

        logger.info(f"Generating PDF invoice for {invoice_number} at {output_path}")

        try:
            # Set up A4 Document with 0.5 inch margins (maximizing print area)
            doc = SimpleDocTemplate(
                output_path,
                pagesize=A4,
                rightMargin=36,
                leftMargin=36,
                topMargin=36,
                bottomMargin=36
            )
            
            story = []
            styles = getSampleStyleSheet()

            # Custom styles
            title_style = ParagraphStyle(
                'CompanyTitle',
                parent=styles['Heading1'],
                fontSize=20,
                leading=24,
                textColor=colors.HexColor('#1f6aa5')
            )
            meta_style = ParagraphStyle(
                'MetaStyle',
                parent=styles['Normal'],
                fontSize=9,
                leading=12
            )
            th_style = ParagraphStyle(
                'TableHeader',
                parent=styles['Normal'],
                fontSize=9,
                leading=11,
                textColor=colors.white,
                fontName='Helvetica-Bold'
            )
            td_style = ParagraphStyle(
                'TableCell',
                parent=styles['Normal'],
                fontSize=8.5,
                leading=11
            )
            td_right_style = ParagraphStyle(
                'TableCellRight',
                parent=td_style,
                alignment=2  # Right-aligned
            )

            # Header Layout (Company details & Logo)
            logo_img = None
            logo_path = company_settings.get('logo_path')
            if logo_path and os.path.exists(logo_path):
                try:
                    # Resize logo to fit invoice header (e.g. 1.2 x 1.2 inches)
                    logo_img = Image(logo_path, width=1.2*inch, height=1.2*inch)
                except Exception as e:
                    logger.warning(f"Could not load logo image: {e}")

            company_details_text = f"""
            <b>{company_settings['company_name']}</b><br/>
            {company_settings['address']}<br/>
            Phone: {company_settings['phone']} | Email: {company_settings['email']}<br/>
            <b>GSTIN: {company_settings['gst_number']}</b>
            """
            company_p = Paragraph(company_details_text, meta_style)

            # Header Table
            if logo_img:
                header_table = Table([[logo_img, company_p]], colWidths=[1.5*inch, 5.5*inch])
            else:
                header_table = Table([[company_p]], colWidths=[7.0*inch])
                
            header_table.setStyle(TableStyle([
                ('VALIGN', (0,0), (-1,-1), 'MIDDLE'),
                ('LEFTPADDING', (0,0), (-1,-1), 0),
                ('BOTTOMPADDING', (0,0), (-1,-1), 10),
            ]))
            story.append(header_table)
            
            # Divider Line
            divider = Table([['']], colWidths=[7.2*inch])
            divider.setStyle(TableStyle([
                ('LINEBELOW', (0,0), (-1,-1), 1.5, colors.HexColor('#1f6aa5')),
                ('BOTTOMPADDING', (0,0), (-1,-1), 5),
            ]))
            story.append(divider)
            story.append(Spacer(1, 10))

            # Invoice Meta details (Billed To vs. Invoice info)
            invoice_date_formatted = sale['sale_date'].strftime("%d-%b-%Y %I:%M %p") if isinstance(sale['sale_date'], datetime) else str(sale['sale_date'])[:19]
            
            meta_left = f"""
            <b>BILLED TO:</b><br/>
            Customer: {sale['customer_name']}<br/>
            Phone: {sale['customer_phone']}<br/>
            GSTIN: {sale.get('customer_gst') or 'N/A'}<br/>
            Address: {sale.get('customer_address') or 'N/A'}
            """
            
            meta_right = f"""
            <b>INVOICE DETAILS:</b><br/>
            Invoice No: <b>{sale['invoice_number']}</b><br/>
            Date: {invoice_date_formatted}<br/>
            Cashier: {sale['cashier_name']}<br/>
            Currency: {company_settings.get('currency', '₹')}
            """
            
            meta_table = Table(
                [[Paragraph(meta_left, meta_style), Paragraph(meta_right, meta_style)]],
                colWidths=[3.6*inch, 3.6*inch]
            )
            meta_table.setStyle(TableStyle([
                ('VALIGN', (0,0), (-1,-1), 'TOP'),
                ('BACKGROUND', (0,0), (-1,-1), colors.HexColor('#f8f9fa')),
                ('PADDING', (0,0), (-1,-1), 8),
                ('BOX', (0,0), (-1,-1), 0.5, colors.HexColor('#e9ecef')),
            ]))
            story.append(meta_table)
            story.append(Spacer(1, 15))

            # Items Table Header
            table_data = [[
                Paragraph("<b>S.No</b>", th_style),
                Paragraph("<b>Product Description</b>", th_style),
                Paragraph("<b>HSN</b>", th_style),
                Paragraph("<b>Qty</b>", th_style),
                Paragraph("<b>Price</b>", th_style),
                Paragraph("<b>GST %</b>", th_style),
                Paragraph("<b>GST Amt</b>", th_style),
                Paragraph("<b>Total</b>", th_style),
            ]]

            # Populate Items
            for idx, item in enumerate(items, 1):
                table_data.append([
                    Paragraph(str(idx), td_style),
                    Paragraph(item['product_name'], td_style),
                    Paragraph(item.get('hsn_code') or '-', td_style),
                    Paragraph(str(item['quantity']), td_style),
                    Paragraph(f"{item['selling_price']:.2f}", td_right_style),
                    Paragraph(f"{item['gst_percent']}%", td_style),
                    Paragraph(f"{item['gst_amount']:.2f}", td_right_style),
                    Paragraph(f"{item['total_price']:.2f}", td_right_style),
                ])

            # Column Widths
            col_widths = [0.4*inch, 2.5*inch, 0.7*inch, 0.5*inch, 0.8*inch, 0.6*inch, 0.8*inch, 0.9*inch]
            
            items_table = Table(table_data, colWidths=col_widths)
            items_table.setStyle(TableStyle([
                ('BACKGROUND', (0,0), (-1,0), colors.HexColor('#1f6aa5')),
                ('ALIGN', (0,0), (-1,-1), 'LEFT'),
                ('VALIGN', (0,0), (-1,-1), 'MIDDLE'),
                ('PADDING', (0,0), (-1,-1), 6),
                ('ROWBACKGROUNDS', (0,1), (-1,-1), [colors.white, colors.HexColor('#f8f9fa')]),
                ('GRID', (0,0), (-1,-1), 0.5, colors.HexColor('#e9ecef')),
            ]))
            story.append(items_table)
            story.append(Spacer(1, 15))

            # Calculation Summary Footer
            tax_split = sale['tax_amount'] / 2  # CGST & SGST split standard in India
            
            summary_left_text = f"""
            <b>Terms & Conditions:</b><br/>
            1. Goods once sold will not be taken back or exchanged.<br/>
            2. Subject to Chennai Jurisdiction.<br/>
            3. Payment is due immediately upon receipt.
            """
            
            summary_right_data = [
                ["Subtotal:", f"{sale['subtotal']:.2f}"],
                ["CGST (9% avg):" if sale['tax_amount'] > 0 else "CGST:", f"{tax_split:.2f}"],
                ["SGST (9% avg):" if sale['tax_amount'] > 0 else "SGST:", f"{tax_split:.2f}"],
                ["Discount:", f"-{sale['discount_amount']:.2f}"],
                ["Grand Total:", f"{sale['grand_total']:.2f}"],
            ]
            
            # Generate QR Code representing UPI string or lookup data
            upi_string = f"upi://pay?pa=ramsubash@upi&pn=RamSubash&am={sale['grand_total']:.2f}&cu=INR"
            qr_path = BarcodeGenerator.generate_qrcode(upi_string, "inv_qr")
            qr_img = None
            if qr_path and os.path.exists(qr_path):
                try:
                    qr_img = Image(qr_path, width=1.1*inch, height=1.1*inch)
                except Exception as e:
                    logger.error(f"Error drawing QR in PDF: {e}")

            # Summary Footer Layout (Terms on left, Calculations on right)
            summary_right_table = Table(summary_right_data, colWidths=[1.8*inch, 1.2*inch])
            summary_right_table.setStyle(TableStyle([
                ('ALIGN', (0,0), (0,-1), 'LEFT'),
                ('ALIGN', (1,0), (1,-1), 'RIGHT'),
                ('LINEBELOW', (0,-2), (1,-2), 1, colors.HexColor('#212529')),
                ('FONTNAME', (0,-1), (1,-1), 'Helvetica-Bold'),
                ('FONTSIZE', (0,-1), (1,-1), 11),
                ('PADDING', (0,0), (-1,-1), 4),
            ]))

            # Compile footer
            footer_cols = []
            col_sizes = []
            
            if qr_img:
                # Layout: Terms (3.1"), QR (1.1"), Summary (3.0")
                footer_cols = [Paragraph(summary_left_text, meta_style), qr_img, summary_right_table]
                col_sizes = [3.1*inch, 1.2*inch, 3.0*inch]
            else:
                footer_cols = [Paragraph(summary_left_text, meta_style), summary_right_table]
                col_sizes = [4.2*inch, 3.0*inch]

            footer_table = Table([footer_cols], colWidths=col_sizes)
            footer_table.setStyle(TableStyle([
                ('VALIGN', (0,0), (-1,-1), 'TOP'),
                ('LEFTPADDING', (0,0), (-1,-1), 0),
                ('RIGHTPADDING', (0,0), (-1,-1), 0),
            ]))
            story.append(footer_table)
            
            # Thank you block
            story.append(Spacer(1, 20))
            thanks_style = ParagraphStyle(
                'ThanksStyle',
                parent=styles['Normal'],
                alignment=1,  # Center
                fontSize=9,
                textColor=colors.HexColor('#6c757d')
            )
            story.append(Paragraph("Thank you for shopping with us! Visit again.", thanks_style))

            # Build PDF Document
            doc.build(story)
            logger.info("PDF invoice compiled successfully.")
            return output_path
        except Exception as e:
            logger.critical(f"Critical error compiling invoice PDF: {e}")
            raise e
