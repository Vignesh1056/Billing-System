from datetime import datetime

import mysql.connector

from database import Database
from utils.tenant import scoped_where_sql, stamp_insert_tenant


class DeliveryModel:
    TERMINAL_STATUSES = {'Delivered', 'Cancelled', 'Failed'}
    STATUS_TRANSITIONS = {
        'Pending': {'Out for Delivery', 'Cancelled', 'Failed'},
        'Out for Delivery': {'Delivered', 'Cancelled', 'Failed'},
        'Delivered': set(),
        'Cancelled': set(),
        'Failed': set()
    }

    @classmethod
    def get_allowed_next_statuses(cls, current_status):
        return sorted(cls.STATUS_TRANSITIONS.get(current_status, set()))

    @classmethod
    def is_valid_transition(cls, current_status, next_status):
        return next_status in cls.STATUS_TRANSITIONS.get(current_status, set())

    _table_ensured = False

    @classmethod
    def _ensure_table(cls):
        if cls._table_ensured:
            return
        try:
            Database.execute_query("""
                CREATE TABLE IF NOT EXISTS `deliveries` (
                    `id` int(11) NOT NULL AUTO_INCREMENT,
                    `delivery_number` varchar(30) NOT NULL,
                    `invoice_id` int(11) DEFAULT NULL,
                    `customer_id` int(11) DEFAULT NULL,
                    `customer_name` varchar(150) NOT NULL,
                    `phone` varchar(20) DEFAULT NULL,
                    `address` text NOT NULL,
                    `amount` decimal(10,2) NOT NULL DEFAULT 0.00,
                    `delivery_date` date NOT NULL,
                    `driver_id` int(11) DEFAULT NULL,
                    `status` varchar(30) NOT NULL DEFAULT 'Pending',
                    `created_at` timestamp NOT NULL DEFAULT current_timestamp(),
                    `dispatched_at` datetime DEFAULT NULL,
                    `out_for_delivery_at` datetime DEFAULT NULL,
                    `completed_at` datetime DEFAULT NULL,
                    `notes` text DEFAULT NULL,
                    `delivery_proof` text DEFAULT NULL,
                    PRIMARY KEY (`id`),
                    UNIQUE KEY `uq_delivery_number` (`delivery_number`)
                ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
            """)
            cls._table_ensured = True
        except Exception:
            pass

    @staticmethod
    def generate_delivery_number():
        DeliveryModel._ensure_table()
        date_prefix = datetime.now().strftime('%Y%m%d')
        result = Database.fetch_one(
            """
            SELECT COALESCE(MAX(CAST(SUBSTRING_INDEX(delivery_number, '-', -1) AS UNSIGNED)), 0) AS last_number
            FROM deliveries
            WHERE delivery_number LIKE %s
            """,
            (f'DEL-{date_prefix}-%',)
        )
        next_number = int(result['last_number'] or 0) + 1 if result else 1
        return f'DEL-{date_prefix}-{next_number:03d}'

    @staticmethod
    def get_invoices(exclude_active_deliveries=False):
        tc, tp = scoped_where_sql("sales", alias="s", include_branch=True)
        active_filter = ""
        active_params = []
        if exclude_active_deliveries:
            dtc, dtp = scoped_where_sql("deliveries", alias="d", include_branch=True)
            active_filter = (
                " AND NOT EXISTS ("
                "SELECT 1 FROM deliveries d "
                f"WHERE d.invoice_id = s.id AND d.status IN ('Pending', 'Out for Delivery'){dtc}"
                ")"
            )
            active_params = list(dtp)
        return Database.fetch_all(
            f"""
            SELECT s.id, s.invoice_number, s.grand_total AS amount,
                   s.customer_id, c.name AS customer_name, c.phone, c.address
            FROM sales s
            LEFT JOIN customers c ON c.id = s.customer_id
            WHERE UPPER(COALESCE(s.status, '')) NOT IN ('VOIDED', 'VOID', 'CANCELLED'){tc}{active_filter}
            ORDER BY s.sale_date DESC, s.id DESC
            """,
            tuple(tp) + tuple(active_params),
        )

    @staticmethod
    def get_active_employees():
        tc, tp = scoped_where_sql("employees", alias="e", include_branch=True)
        return Database.fetch_all(
            f"""
            SELECT e.id, e.employee_id, e.full_name
            FROM employees e
            JOIN permissions p ON p.role_id = CAST(e.role AS UNSIGNED)
            WHERE e.status = 'Active'{tc}
              AND p.module = 'Delivery & Logistics'
              AND p.can_view = 1 AND p.can_view_all = 0
            ORDER BY e.full_name
            """,
            tuple(tp),
        )

    @staticmethod
    def is_active_delivery_staff(employee_id):
        tc, tp = scoped_where_sql("employees", alias="e", include_branch=True)
        return bool(Database.fetch_one(
            f"""
            SELECT e.id
            FROM employees e
            JOIN permissions p ON p.role_id = CAST(e.role AS UNSIGNED)
            WHERE e.id = %s AND e.status = 'Active'{tc}
              AND e.login_enabled = 'Yes'
              AND p.module = 'Delivery & Logistics'
              AND p.can_view = 1 AND p.can_view_all = 0
            """,
            (employee_id, *tp)
        ))

    @staticmethod
    def _delivery_query(where_clause, order_clause):
        tc, _ = scoped_where_sql("deliveries", alias="d", include_branch=True)
        return f"""
            SELECT d.*, s.invoice_number,
                   COALESCE(e.full_name, 'Unassigned') AS driver_name
            FROM deliveries d
            LEFT JOIN sales s ON s.id = d.invoice_id
            LEFT JOIN employees e ON e.id = d.driver_id
            {where_clause}{tc}
            {order_clause}
        """

    @staticmethod
    def _scope_rows(rows, assigned_only, can_view_cost, status_only=False):
        for row in rows:
            if assigned_only:
                invoice_id = row.get("invoice_id")
                row["items"] = Database.fetch_all(
                    "SELECT product_name, quantity FROM sale_items WHERE sale_id = %s",
                    (invoice_id,),
                ) if invoice_id else []
                safe_fields = {
                    "id", "delivery_number", "phone", "address", "delivery_date",
                    "status", "notes", "delivery_proof", "created_at",
                    "dispatched_at", "out_for_delivery_at", "completed_at", "items",
                }
                for key in tuple(row):
                    if key not in safe_fields:
                        row.pop(key, None)
            elif status_only:
                safe_fields = {"id", "delivery_number", "status", "delivery_date"}
                for key in tuple(row):
                    if key not in safe_fields:
                        row.pop(key, None)
            elif not can_view_cost:
                row.pop("amount", None)
        return rows

    @classmethod
    def get_management_deliveries(cls, assigned_to=None, can_view_cost=True,
                                  status_only=False):
        where = "WHERE d.status IN ('Pending', 'Out for Delivery')"
        params = ()
        if assigned_to is not None:
            where += " AND d.driver_id = %s"
            params = (assigned_to,)
        _, tp = scoped_where_sql("deliveries", alias="d", include_branch=True)
        result = Database.fetch_all(
            cls._delivery_query(where, "ORDER BY d.delivery_date ASC, d.id DESC"),
            tuple(params) + tuple(tp),
        )
        return cls._scope_rows(
            result, assigned_to is not None, can_view_cost, status_only
        )

    @classmethod
    def search_deliveries(cls, search_term, assigned_to=None, can_view_cost=True,
                          status_only=False):
        pattern = f'%{search_term}%'
        if status_only:
            where = "WHERE d.delivery_number LIKE %s"
            params = [pattern]
        else:
            where = """
                WHERE (d.delivery_number LIKE %s
                       OR s.invoice_number LIKE %s
                       OR d.customer_name LIKE %s)
            """
            params = [pattern, pattern, pattern]
        if assigned_to is not None:
            where += " AND d.driver_id = %s"
            params.append(assigned_to)
        _, tp = scoped_where_sql("deliveries", alias="d", include_branch=True)
        result = Database.fetch_all(
            cls._delivery_query(
                where,
                "ORDER BY d.created_at DESC LIMIT 50"
            ),
            tuple(params) + tuple(tp)
        )
        return cls._scope_rows(
            result, assigned_to is not None, can_view_cost, status_only
        )

    @classmethod
    def get_delivery_history(cls, assigned_to=None, can_view_cost=True,
                             status_only=False):
        where = "WHERE d.status IN ('Delivered', 'Cancelled', 'Failed')"
        params = ()
        if assigned_to is not None:
            where += " AND d.driver_id = %s"
            params = (assigned_to,)
        _, tp = scoped_where_sql("deliveries", alias="d", include_branch=True)
        result = Database.fetch_all(
            cls._delivery_query(
                where,
                "ORDER BY COALESCE(d.completed_at, d.created_at) DESC, d.id DESC"
            ),
            tuple(params) + tuple(tp)
        )
        return cls._scope_rows(
            result, assigned_to is not None, can_view_cost, status_only
        )

    @classmethod
    def get_delivery(cls, delivery_id, assigned_to=None, can_view_cost=True,
                     status_only=False):
        where = "WHERE d.id = %s"
        params = [delivery_id]
        if assigned_to is not None:
            where += " AND d.driver_id = %s"
            params.append(assigned_to)
        _, tp = scoped_where_sql("deliveries", alias="d", include_branch=True)
        result = Database.fetch_all(
            cls._delivery_query(where, "LIMIT 1"), tuple(params) + tuple(tp)
        )
        return cls._scope_rows(
            result, assigned_to is not None, can_view_cost, status_only
        )[0] if result else None

    @classmethod
    def create_delivery(cls, invoice_id, customer_name, phone, address,
                        delivery_date, driver_id=None, notes=None):
        cls._ensure_table()
        stc, stp = scoped_where_sql("sales", alias="s", include_branch=True)
        invoice = Database.fetch_one(
            f"""
            SELECT s.id, s.customer_id, s.grand_total AS amount, s.status,
                   c.name AS customer_name, c.phone, c.address
            FROM sales s
            LEFT JOIN customers c ON c.id = s.customer_id
            WHERE s.id = %s{stc}
            """,
            (invoice_id, *stp)
        )
        if not invoice:
            raise ValueError('Select a valid invoice.')
        if (invoice.get('status') or '').strip().upper() in ('VOIDED', 'VOID', 'CANCELLED'):
            raise ValueError('Cannot create a delivery for a voided or cancelled invoice.')

        dtc, dtp = scoped_where_sql("deliveries", include_branch=True)
        existing_active = Database.fetch_one(
            f"""
            SELECT delivery_number FROM deliveries
            WHERE invoice_id = %s AND status IN ('Pending', 'Out for Delivery'){dtc}
            LIMIT 1
            """,
            (invoice_id, *dtp)
        )
        if existing_active:
            raise ValueError(
                f"An active delivery ({existing_active['delivery_number']}) already exists for this invoice."
            )

        if driver_id and not cls.is_active_delivery_staff(driver_id):
            raise ValueError('Select an active delivery staff member.')

        resolved_name = customer_name.strip() or invoice.get('customer_name') or 'Walk-in Customer'
        resolved_phone = phone.strip() if phone else (invoice.get('phone') or '')
        resolved_address = address.strip()
        if not resolved_name or not resolved_address or not delivery_date:
            raise ValueError('Customer name, delivery address, and delivery date are required.')
        if len(resolved_name) > 150:
            raise ValueError('Customer name cannot exceed 150 characters.')
        if len(resolved_phone) > 20:
            raise ValueError('Phone number cannot exceed 20 characters.')
        if len(resolved_address) > 2000 or (notes and len(notes) > 2000):
            raise ValueError('Address and delivery notes cannot exceed 2000 characters.')

        for _ in range(3):
            delivery_number = cls.generate_delivery_number()
            try:
                d_cols = [
                    "delivery_number", "invoice_id", "customer_id", "customer_name", "phone",
                    "address", "amount", "delivery_date", "driver_id", "status", "notes",
                ]
                d_vals = [
                    delivery_number, invoice['id'], invoice['customer_id'],
                    resolved_name, resolved_phone, resolved_address,
                    invoice['amount'], delivery_date, driver_id, 'Pending', notes,
                ]
                d_cols, d_vals = stamp_insert_tenant("deliveries", d_cols, d_vals, include_branch=True)
                delivery_id = Database.execute_query(
                    f"INSERT INTO deliveries ({', '.join(f'`{c}`' for c in d_cols)}) VALUES ({', '.join(['%s'] * len(d_cols))})",
                    tuple(d_vals),
                )
                return delivery_id, delivery_number
            except mysql.connector.IntegrityError as error:
                if error.errno != 1062:
                    raise
        raise RuntimeError('Could not generate a unique delivery number. Please try again.')

    @classmethod
    def edit_delivery(cls, delivery_id, invoice_id, customer_name, phone, address,
                      delivery_date, driver_id=None, notes=None):
        dtc, dtp = scoped_where_sql("deliveries", include_branch=True)
        delivery = Database.fetch_one(
            f"SELECT status FROM deliveries WHERE id = %s{dtc}",
            (delivery_id, *dtp)
        )
        if not delivery:
            raise ValueError('Delivery not found.')
        if delivery['status'] != 'Pending':
            raise ValueError('Only pending deliveries can be edited.')

        stc, stp = scoped_where_sql("sales", alias="s", include_branch=True)
        invoice = Database.fetch_one(
            f"""
            SELECT s.id, s.customer_id, s.grand_total AS amount, s.status,
                   c.name AS customer_name, c.phone, c.address
            FROM sales s
            LEFT JOIN customers c ON c.id = s.customer_id
            WHERE s.id = %s{stc}
            """,
            (invoice_id, *stp)
        )
        if not invoice:
            raise ValueError('Select a valid invoice.')
        if (invoice.get('status') or '').strip().upper() in ('VOIDED', 'VOID', 'CANCELLED'):
            raise ValueError('Cannot assign a delivery to a voided or cancelled invoice.')

        existing_active = Database.fetch_one(
            f"""
            SELECT delivery_number FROM deliveries
            WHERE invoice_id = %s AND id != %s AND status IN ('Pending', 'Out for Delivery'){dtc}
            LIMIT 1
            """,
            (invoice_id, delivery_id, *dtp)
        )
        if existing_active:
            raise ValueError(
                f"Another active delivery ({existing_active['delivery_number']}) already exists for this invoice."
            )
        if driver_id and not cls.is_active_delivery_staff(driver_id):
            raise ValueError('Select an active delivery staff member.')

        name = customer_name.strip() or invoice.get('customer_name') or 'Walk-in Customer'
        phone_value = phone.strip() if phone else (invoice.get('phone') or '')
        address_value = address.strip()
        if not name or not address_value or not delivery_date:
            raise ValueError('Customer name, delivery address, and delivery date are required.')
        if len(name) > 150:
            raise ValueError('Customer name cannot exceed 150 characters.')
        if len(phone_value) > 20:
            raise ValueError('Phone number cannot exceed 20 characters.')
        if len(address_value) > 2000 or (notes and len(notes) > 2000):
            raise ValueError('Address and delivery notes cannot exceed 2000 characters.')

        updated = Database.execute_query(
            f"""
            UPDATE deliveries
            SET invoice_id = %s, customer_id = %s, customer_name = %s, phone = %s,
                address = %s, amount = %s, delivery_date = %s, driver_id = %s, notes = %s
            WHERE id = %s AND status = 'Pending'{dtc}
            """,
            (
                invoice['id'], invoice['customer_id'], name, phone_value,
                address_value, invoice['amount'], delivery_date, driver_id,
                notes, delivery_id, *dtp
            )
        )
        if updated == 0:
            current = Database.fetch_one(
                "SELECT status FROM deliveries WHERE id = %s",
                (delivery_id,)
            )
            if not current:
                raise ValueError('Delivery not found.')
            if current['status'] != 'Pending':
                raise ValueError('Only pending deliveries can be edited.')

    @classmethod
    def assign_driver(cls, delivery_id, driver_id):
        if not driver_id or not cls.is_active_delivery_staff(driver_id):
            raise ValueError('Select an active delivery staff member.')
        dtc, dtp = scoped_where_sql("deliveries", include_branch=True)
        updated = Database.execute_query(
            f"""
            UPDATE deliveries SET driver_id = %s
            WHERE id = %s AND status IN ('Pending', 'Out for Delivery'){dtc}
            """,
            (driver_id, delivery_id, *dtp)
        )
        if updated == 0:
            delivery = Database.fetch_one(
                f"SELECT status, driver_id FROM deliveries WHERE id = %s{dtc}",
                (delivery_id, *dtp)
            )
            if not delivery:
                raise ValueError('Delivery not found.')
            if delivery['status'] in cls.TERMINAL_STATUSES:
                raise ValueError('A driver cannot be assigned to a completed delivery.')
            if delivery.get('driver_id') != driver_id:
                raise RuntimeError('The driver assignment could not be saved.')

    @classmethod
    def update_status(cls, delivery_id, next_status, proof=None, notes=None,
                      assigned_to=None):
        if next_status not in cls.STATUS_TRANSITIONS:
            raise ValueError('Select a valid delivery status.')

        conn = Database.get_connection()
        cursor = None
        try:
            conn.autocommit = False
            cursor = conn.cursor(dictionary=True)
            dtc, dtp = scoped_where_sql("deliveries", include_branch=True)
            cursor.execute(
                f"SELECT status, customer_name, address, delivery_date, driver_id "
                f"FROM deliveries WHERE id = %s{dtc} FOR UPDATE",
                (delivery_id, *dtp)
            )
            delivery = cursor.fetchone()
            if not delivery:
                raise ValueError('Delivery not found.')
            if assigned_to is not None and int(delivery['driver_id'] or 0) != int(assigned_to):
                raise LookupError('Delivery not found.')
            if not cls.is_valid_transition(delivery['status'], next_status):
                raise ValueError(
                    f"Cannot change status from {delivery['status']} to {next_status}."
                )

            if next_status == 'Out for Delivery':
                if not all((
                    delivery.get('customer_name'),
                    delivery.get('address'),
                    delivery.get('delivery_date'),
                    delivery.get('driver_id')
                )):
                    raise ValueError(
                        'Customer, delivery address, delivery date, and assigned driver '
                        'are required before dispatch.'
                    )
                cursor.execute(
                    """
                    UPDATE deliveries
                    SET status = %s, dispatched_at = NOW(), out_for_delivery_at = NOW(),
                        delivery_proof = COALESCE(%s, delivery_proof),
                        notes = COALESCE(%s, notes)
                    WHERE id = %s
                    """,
                    (next_status, proof, notes, delivery_id)
                )
            else:
                cursor.execute(
                    """
                    UPDATE deliveries
                    SET status = %s, completed_at = NOW(),
                        delivery_proof = COALESCE(%s, delivery_proof),
                        notes = COALESCE(%s, notes)
                    WHERE id = %s
                    """,
                    (next_status, proof, notes, delivery_id)
                )
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            if cursor:
                cursor.close()
            conn.close()
