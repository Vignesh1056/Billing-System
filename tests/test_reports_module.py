import datetime
import unittest
from decimal import Decimal
from unittest.mock import patch

from models.report_model import ReportModel, SECTION_META, _split_gst
from utils.export import ExportEngine
from utils.rbac import route_permission


SAMPLE_SALES = [
    {
        "id": 1,
        "invoice_number": "INV-001",
        "customer_id": 10,
        "customer_name": "Acme Corp",
        "customer_phone": "9999999999",
        "customer_gst": "27AABCU9603R1ZM",  # intrastate (27)
        "sale_date": datetime.datetime(2026, 3, 10, 10, 0),
        "subtotal": 1000.0,
        "tax_amount": 180.0,
        "discount_amount": 100.0,
        "round_off": 0.0,
        "grand_total": 1080.0,
        "payment_status": "PAID",
        "is_credit_sale": 0,
        "credit_due_date": None,
        "sale_status": "Active",
        "created_by_type": "user",
        "created_by": 1,
        "staff_name": "Admin",
        "amount_paid": 1080.0,
        "balance_due": 0.0,
        "status_bucket": "Paid",
        "payment_methods": "UPI",
    },
    {
        "id": 2,
        "invoice_number": "INV-002",
        "customer_id": 11,
        "customer_name": "Interstate Ltd",
        "customer_phone": "8888888888",
        "customer_gst": "29ABCDE1234F1Z5",  # interstate (29 != 27)
        "sale_date": datetime.datetime(2026, 3, 15, 14, 0),
        "subtotal": 500.0,
        "tax_amount": 90.0,
        "discount_amount": 0.0,
        "round_off": 0.0,
        "grand_total": 590.0,
        "payment_status": "UNPAID",
        "is_credit_sale": 1,
        "credit_due_date": datetime.date(2026, 4, 14),
        "sale_status": "Active",
        "created_by_type": "employee",
        "created_by": 5,
        "staff_name": "Alex",
        "amount_paid": 200.0,
        "balance_due": 390.0,
        "status_bucket": "Partial",
        "payment_methods": "Cash",
    },
]

SAMPLE_SALES_RETURNS = [
    {
        "id": 1,
        "return_number": "RET-001",
        "invoice_number": "INV-001",
        "original_sale_id": 1,
        "customer_id": 10,
        "customer_name": "Acme Corp",
        "return_date": datetime.datetime(2026, 3, 12, 11, 0),
        "total_refund": Decimal("100.00"),
        "reason": "Damaged",
        "approval_status": "Approved",
        "created_by": 1,
    }
]

SAMPLE_PURCHASES = [
    {
        "id": 1,
        "purchase_number": "PO-001",
        "supplier_id": 20,
        "supplier_name": "Prime Traders",
        "supplier_phone": "7777777777",
        "supplier_gst": "27AAACP1234A1Z1",
        "purchase_date": datetime.datetime(2026, 3, 5, 9, 0),
        "subtotal": 600.0,
        "tax_amount": 108.0,
        "grand_total": 708.0,
        "payment_status": "Partial",
        "approval_status": "Approved",
        "created_by_type": "user",
        "created_by": 1,
        "staff_name": "Admin",
        "total_items": 12,
        "amount_paid": 400.0,
        "balance_due": 308.0,
        "status_bucket": "Partial",
    }
]

SAMPLE_EXPENSES = [
    {
        "date": "2026-03-20",
        "month": "2026-03",
        "category": "Rent",
        "description": "Shop Rent",
        "type": "Operating Expense",
        "amount": 200.0,
    }
]

SAMPLE_PRODUCTS = [
    {
        "id": 1, "name": "Mouse", "barcode": "111", "category_name": "Electronics",
        "purchase_price": 100.0, "selling_price": 200.0, "gst_percent": 18.0,
        "stock_quantity": 2, "min_stock": 5, "unit": "pcs",
        "stock_value": 200.0, "retail_value": 400.0, "stock_status": "Low Stock",
    },
    {
        "id": 2, "name": "Keyboard", "barcode": "222", "category_name": "Electronics",
        "purchase_price": 300.0, "selling_price": 500.0, "gst_percent": 18.0,
        "stock_quantity": 0, "min_stock": 3, "unit": "pcs",
        "stock_value": 0.0, "retail_value": 0.0, "stock_status": "Out of Stock",
    },
]

SAMPLE_DELIVERIES = [
    {"id": 1, "delivery_number": "DEL-1", "invoice_number": "INV-001", "customer_name": "Acme", "phone": "1", "driver_id": None, "driver_name": "Unassigned", "delivery_date": datetime.date(2026, 3, 11), "status": "Pending", "amount": 500.0, "notes": ""},
    {"id": 2, "delivery_number": "DEL-2", "invoice_number": "INV-002", "customer_name": "Beta", "phone": "2", "driver_id": 5, "driver_name": "Alex", "delivery_date": datetime.date(2026, 3, 12), "status": "Pending", "amount": 300.0, "notes": ""},
    {"id": 3, "delivery_number": "DEL-3", "invoice_number": "INV-003", "customer_name": "Gamma", "phone": "3", "driver_id": 5, "driver_name": "Alex", "delivery_date": datetime.date(2026, 3, 13), "status": "Out for Delivery", "amount": 250.0, "notes": ""},
    {"id": 4, "delivery_number": "DEL-4", "invoice_number": "INV-004", "customer_name": "Delta", "phone": "4", "driver_id": 5, "driver_name": "Alex", "delivery_date": datetime.date(2026, 3, 14), "status": "Delivered", "amount": 900.0, "notes": ""},
    {"id": 5, "delivery_number": "DEL-5", "invoice_number": "INV-005", "customer_name": "Eps", "phone": "5", "driver_id": 5, "driver_name": "Alex", "delivery_date": datetime.date(2026, 3, 15), "status": "Failed", "amount": 100.0, "notes": "No answer"},
    {"id": 6, "delivery_number": "DEL-6", "invoice_number": "INV-006", "customer_name": "Zeta", "phone": "6", "driver_id": 5, "driver_name": "Alex", "delivery_date": datetime.date(2026, 3, 16), "status": "Returned", "amount": 150.0, "notes": "Refused"},
]


class ReportsModuleTests(unittest.TestCase):
    def test_gst_split_intrastate_and_interstate(self):
        cgst, sgst, igst = _split_gst(180.01, "27AABCU9603R1ZM", "27BBBBB1111B1Z2")
        self.assertEqual(igst, 0.0)
        self.assertAlmostEqual(cgst + sgst, 180.01, places=2)

        cgst2, sgst2, igst2 = _split_gst(90.0, "27AABCU9603R1ZM", "29ABCDE1234F1Z5")
        self.assertEqual((cgst2, sgst2, igst2), (0.0, 0.0, 90.0))

    def test_sales_report_subtabs_and_matching_totals(self):
        with patch("models.report_model.CompanyModel.get_settings", return_value={"currency_symbol": "₹", "gst_number": "27AABCU9603R1ZM"}), \
             patch.object(ReportModel, "_fetch_sales_rows", return_value=list(SAMPLE_SALES)), \
             patch.object(ReportModel, "_fetch_sales_returns", return_value=list(SAMPLE_SALES_RETURNS)), \
             patch.object(ReportModel, "_fetch_sale_items_agg", return_value=[]):
            report = ReportModel.get_section_report("sales", can_view_cost=True)

        self.assertEqual(
            set(report["subtabs"].keys()),
            {"summary", "invoices", "customer_sales", "product_sales", "payment_status", "sales_returns"},
        )
        inv_footer = report["subtabs"]["invoices"]["footer"]
        self.assertAlmostEqual(inv_footer["grand_total"], 1670.0, places=2)
        self.assertAlmostEqual(inv_footer["paid"], 1280.0, places=2)
        self.assertAlmostEqual(inv_footer["balance_due"], 390.0, places=2)
        self.assertAlmostEqual(report["summary_cards"][0]["value"], inv_footer["grand_total"], places=2)
        self.assertAlmostEqual(report["subtabs"]["payment_status"]["footer"]["balance_due"], 390.0, places=2)

    def test_gst_report_reconciles_cgst_sgst_igst(self):
        with patch("models.report_model.CompanyModel.get_settings", return_value={"currency_symbol": "₹", "gst_number": "27AABCU9603R1ZM"}), \
             patch.object(ReportModel, "_fetch_sales_rows", return_value=list(SAMPLE_SALES)), \
             patch.object(ReportModel, "_fetch_purchases_rows", return_value=list(SAMPLE_PURCHASES)):
            report = ReportModel.get_section_report("gst")

        self.assertEqual(set(report["subtabs"].keys()), {"sales_gst", "purchase_gst", "tax_summary", "monthly_gst"})
        sg = report["subtabs"]["sales_gst"]["footer"]
        self.assertAlmostEqual(sg["cgst"], 90.0, places=2)
        self.assertAlmostEqual(sg["sgst"], 90.0, places=2)
        self.assertAlmostEqual(sg["igst"], 90.0, places=2)
        self.assertAlmostEqual(sg["total_gst"], 270.0, places=2)

        tax_summary = report["subtabs"]["tax_summary"]["footer"]
        self.assertAlmostEqual(tax_summary["output_tax"], 270.0, places=2)
        self.assertAlmostEqual(tax_summary["input_tax"], 108.0, places=2)
        self.assertAlmostEqual(tax_summary["net_payable"], 162.0, places=2)

    def test_pnl_equations_match_across_cards_and_tables(self):
        with patch("models.report_model.CompanyModel.get_settings", return_value={"currency_symbol": "₹"}), \
             patch.object(ReportModel, "_fetch_sales_rows", return_value=list(SAMPLE_SALES)), \
             patch.object(ReportModel, "_fetch_sales_returns", return_value=list(SAMPLE_SALES_RETURNS)), \
             patch.object(ReportModel, "_fetch_purchases_rows", return_value=list(SAMPLE_PURCHASES)), \
             patch.object(ReportModel, "_fetch_purchase_returns", return_value=[]), \
             patch.object(ReportModel, "_fetch_expenses_rows", return_value=list(SAMPLE_EXPENSES)):
            report = ReportModel.get_section_report("pnl")

        # Revenue: (1000 - 100) + 500 - 100(return) = 1300
        # Purchase cost: 600
        # Gross Profit: 700
        # Expenses: 200
        # Net Profit: 500
        # Margin: 500 / 1300 * 100 = 38.46%
        self.assertEqual(
            set(report["subtabs"].keys()),
            {"revenue", "purchase_cost", "expenses", "gross_profit", "net_profit", "profit_margin"},
        )
        self.assertAlmostEqual(report["subtabs"]["revenue"]["footer"]["net_revenue"], 1300.0, places=2)
        self.assertAlmostEqual(report["subtabs"]["purchase_cost"]["footer"]["purchase_cost"], 600.0, places=2)
        self.assertAlmostEqual(report["subtabs"]["expenses"]["footer"]["amount"], 200.0, places=2)
        self.assertAlmostEqual(report["subtabs"]["gross_profit"]["footer"]["gross_profit"], 700.0, places=2)
        self.assertAlmostEqual(report["subtabs"]["net_profit"]["footer"]["net_profit"], 500.0, places=2)
        self.assertAlmostEqual(report["subtabs"]["profit_margin"]["rows"][0]["profit_margin"], 38.46, places=2)

    def test_stock_and_cost_redaction(self):
        with patch("models.report_model.CompanyModel.get_settings", return_value={"currency_symbol": "₹"}), \
             patch.object(ReportModel, "_fetch_products_rows", return_value=list(SAMPLE_PRODUCTS)), \
             patch.object(ReportModel, "_fetch_stock_movements", return_value=[]), \
             patch("models.report_model.Database.fetch_one", return_value={"qty": 0}):
            report = ReportModel.get_section_report("stock", can_view_cost=False)

        self.assertEqual(
            set(report["subtabs"].keys()),
            {"current_stock", "stock_movement", "low_stock", "out_of_stock", "stock_valuation", "category_stock"},
        )
        col_keys = {c["key"] for c in report["subtabs"]["current_stock"]["columns"]}
        self.assertNotIn("purchase_price", col_keys)
        self.assertNotIn("stock_value", col_keys)
        self.assertEqual(report["subtabs"]["low_stock"]["total_rows"], 1)
        self.assertEqual(report["subtabs"]["out_of_stock"]["total_rows"], 1)

    def test_delivery_counts_and_cost_redaction(self):
        with patch("models.report_model.CompanyModel.get_settings", return_value={"currency_symbol": "₹"}), \
             patch.object(ReportModel, "_fetch_deliveries_rows", return_value=list(SAMPLE_DELIVERIES)):
            report = ReportModel.get_section_report("delivery", can_view_cost=False)

        subs = report["subtabs"]
        self.assertEqual(set(subs.keys()), {"pending", "assigned", "out_for_delivery", "delivered", "failed", "returned"})
        self.assertEqual(subs["pending"]["total_rows"], 2)
        self.assertEqual(subs["assigned"]["total_rows"], 2)
        self.assertEqual(subs["out_for_delivery"]["total_rows"], 1)
        self.assertEqual(subs["delivered"]["total_rows"], 1)
        self.assertEqual(subs["failed"]["total_rows"], 1)
        self.assertEqual(subs["returned"]["total_rows"], 1)
        self.assertNotIn("amount", {c["key"] for c in subs["pending"]["columns"]})

    def test_empty_dataset_handles_nulls_and_zero_division(self):
        with patch("models.report_model.CompanyModel.get_settings", return_value={}), \
             patch.object(ReportModel, "_fetch_sales_rows", return_value=[]), \
             patch.object(ReportModel, "_fetch_sales_returns", return_value=[]), \
             patch.object(ReportModel, "_fetch_purchases_rows", return_value=[]), \
             patch.object(ReportModel, "_fetch_purchase_returns", return_value=[]), \
             patch.object(ReportModel, "_fetch_expenses_rows", return_value=[]):
            pnl = ReportModel.get_section_report("pnl")

        self.assertEqual(pnl["summary_cards"][0]["value"], 0.0)
        self.assertEqual(pnl["summary_cards"][4]["value"], 0.0)
        self.assertEqual(pnl["subtabs"]["revenue"]["total_rows"], 0)
        self.assertEqual(pnl["charts"][0]["labels"], ["No Data"])

    def test_search_filters_rows_and_recomputes_footer(self):
        with patch("models.report_model.CompanyModel.get_settings", return_value={"currency_symbol": "₹"}), \
             patch.object(ReportModel, "_fetch_sales_rows", return_value=list(SAMPLE_SALES)), \
             patch.object(ReportModel, "_fetch_sales_returns", return_value=[]), \
             patch.object(ReportModel, "_fetch_sale_items_agg", return_value=[]):
            report = ReportModel.get_section_report("sales", filters={"search": "Interstate"})

        inv = report["subtabs"]["invoices"]
        self.assertEqual(inv["total_rows"], 1)
        self.assertAlmostEqual(inv["footer"]["grand_total"], 590.0, places=2)

    def test_rbac_maps_every_report_api_and_export(self):
        for key, meta in SECTION_META.items():
            self.assertEqual(route_permission("reports.api_report", view_args={"section": key}), (meta["module"], "can_view"))
            self.assertEqual(route_permission("reports.api_export", view_args={"section": key}), (meta["module"], "can_view"))
        self.assertIsNone(route_permission("reports.api_report", view_args={"section": "nonexistent"}))

    def test_exports_csv_excel_pdf(self):
        subtab = {
            "label": "Invoices",
            "columns": [
                {"key": "invoice_number", "label": "Invoice"},
                {"key": "qty", "label": "Qty", "type": "int", "align": "end", "sum": True},
                {"key": "total", "label": "Total", "type": "currency", "align": "end", "sum": True},
            ],
            "rows": [
                {"invoice_number": "INV-1", "qty": 2, "total": 100.5},
                {"invoice_number": "INV-2", "qty": 3, "total": 200.25},
            ],
            "footer": {"qty": 5, "total": 300.75},
        }
        csv_bytes = ExportEngine.generate_report_csv("Sales", subtab, "2026-03-01").getvalue()
        self.assertIn(b"TOTAL,5,300.75", csv_bytes)
        xlsx_bytes = ExportEngine.generate_report_excel("Sales", subtab, "2026-03-01").getvalue()
        self.assertTrue(xlsx_bytes.startswith(b"PK"))
        pdf_bytes = ExportEngine.generate_report_pdf("Sales", subtab, {"company_name": "Test Co"}, "2026-03-01").getvalue()
        self.assertTrue(pdf_bytes.startswith(b"%PDF"))


if __name__ == "__main__":
    unittest.main()
