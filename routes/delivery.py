from datetime import datetime

from flask import Blueprint, abort, flash, redirect, render_template, request, url_for
from flask_login import current_user, login_required

from models.delivery_model import DeliveryModel
from utils.decorators import permission_required
from utils.logger import LogManager

logger = LogManager.get_logger('delivery_route')
delivery_bp = Blueprint('delivery', __name__)


def _parse_delivery_date(value):
    try:
        return datetime.strptime(value, '%Y-%m-%d').date()
    except (TypeError, ValueError):
        raise ValueError('Delivery date must be a valid date.')


def _parse_optional_id(value, label):
    if not value:
        return None
    try:
        parsed = int(value)
    except (TypeError, ValueError):
        raise ValueError(f'{label} is invalid.')
    if parsed <= 0:
        raise ValueError(f'{label} is invalid.')
    return parsed


@delivery_bp.route('/management')
@login_required
@permission_required('Delivery & Logistics', 'can_view')
def management():
    can_view_all = current_user.has_permission('Delivery & Logistics', 'can_view_all')
    assigned_to = None if can_view_all else getattr(current_user, 'real_id', None)
    if assigned_to is None and not can_view_all:
        abort(404)
    can_view_cost = current_user.has_permission('Delivery & Logistics', 'can_view_cost')
    can_manage = current_user.has_permission('Delivery & Logistics', 'can_add')
    status_only = not can_manage and assigned_to is None
    try:
        deliveries = DeliveryModel.get_management_deliveries(
            assigned_to, can_view_cost, status_only
        )
        invoices = DeliveryModel.get_invoices(exclude_active_deliveries=True) if can_manage else []
        edit_invoices = DeliveryModel.get_invoices(exclude_active_deliveries=False) if can_manage else []
        employees = DeliveryModel.get_active_employees() if can_manage else []
        delivery_number = DeliveryModel.generate_delivery_number()
    except Exception as error:
        logger.error(f'Unable to load delivery management: {error}')
        flash('Delivery Management could not be loaded. Please try again.', 'danger')
        deliveries, invoices, edit_invoices, employees, delivery_number = [], [], [], [], ''
    return render_template(
        'delivery_management.html',
        deliveries=deliveries,
        invoices=invoices,
        edit_invoices=edit_invoices,
        employees=employees,
        delivery_number=delivery_number
    )


@delivery_bp.route('/tracking')
@login_required
@permission_required('Delivery & Logistics', 'can_view')
def tracking():
    search_term = request.args.get('q', '').strip()
    selected_id = request.args.get('delivery_id', type=int)
    can_view_all = current_user.has_permission('Delivery & Logistics', 'can_view_all')
    assigned_to = None if can_view_all else getattr(current_user, 'real_id', None)
    if assigned_to is None and not can_view_all:
        abort(404)
    can_view_cost = current_user.has_permission('Delivery & Logistics', 'can_view_cost')
    can_manage = current_user.has_permission('Delivery & Logistics', 'can_add')
    status_only = not can_manage and assigned_to is None
    deliveries = []
    selected_delivery = None
    try:
        if search_term:
            deliveries = DeliveryModel.search_deliveries(
                search_term, assigned_to, can_view_cost, status_only
            )
            if selected_id:
                selected_delivery = next(
                    (item for item in deliveries if item['id'] == selected_id),
                    None
                )
            if not selected_delivery and deliveries:
                selected_delivery = deliveries[0]
        history = DeliveryModel.get_delivery_history(
            assigned_to, can_view_cost, status_only
        )
    except Exception as error:
        logger.error(f'Unable to load delivery tracking: {error}')
        flash('Delivery Tracking could not be loaded. Please try again.', 'danger')
        history = []
    allowed_statuses = (
        DeliveryModel.get_allowed_next_statuses(selected_delivery['status'])
        if selected_delivery else []
    )
    return render_template(
        'delivery_tracking.html',
        search_term=search_term,
        deliveries=deliveries,
        selected_delivery=selected_delivery,
        allowed_statuses=allowed_statuses,
        history=history
    )


@delivery_bp.route('/add', methods=['POST'])
@login_required
@permission_required('Delivery & Logistics', 'can_add')
def add_delivery():
    try:
        invoice_id = _parse_optional_id(request.form.get('invoice_id'), 'Invoice')
        if not invoice_id:
            raise ValueError('Select an invoice.')
        driver_id = _parse_optional_id(request.form.get('driver_id'), 'Driver')
        delivery_date = _parse_delivery_date(request.form.get('delivery_date'))
        delivery_id, delivery_number = DeliveryModel.create_delivery(
            invoice_id=invoice_id,
            customer_name=request.form.get('customer_name', ''),
            phone=request.form.get('phone', ''),
            address=request.form.get('address', ''),
            delivery_date=delivery_date,
            driver_id=driver_id,
            notes=request.form.get('notes', '').strip() or None
        )
        flash(f'Delivery {delivery_number} created with Pending status.', 'success')
    except ValueError as error:
        flash(str(error), 'danger')
    except Exception as error:
        logger.error(f'Unable to add delivery: {error}')
        flash('Delivery could not be saved. Please try again.', 'danger')
    return redirect(url_for('delivery.management'))


@delivery_bp.route('/<int:delivery_id>/action', methods=['POST'])
@login_required
@permission_required('Delivery & Logistics', 'can_edit')
def delivery_action(delivery_id):
    action = request.form.get('action', '')
    return_to_tracking = request.form.get('return_to') == 'tracking'
    search_term = request.form.get('q', '').strip()
    can_view_all = current_user.has_permission('Delivery & Logistics', 'can_view_all')
    assigned_to = None if can_view_all else getattr(current_user, 'real_id', None)
    if assigned_to is None and not can_view_all:
        abort(404)
    delivery = DeliveryModel.get_delivery(delivery_id, assigned_to)
    if not delivery:
        abort(404)
    can_manage = current_user.has_permission('Delivery & Logistics', 'can_add')
    if not can_manage and action != 'update_status':
        abort(403)
    try:
        if action == 'edit':
            invoice_id = _parse_optional_id(request.form.get('invoice_id'), 'Invoice')
            if not invoice_id:
                raise ValueError('Select an invoice.')
            driver_id = _parse_optional_id(request.form.get('driver_id'), 'Driver')
            delivery_date = _parse_delivery_date(request.form.get('delivery_date'))
            DeliveryModel.edit_delivery(
                delivery_id=delivery_id,
                invoice_id=invoice_id,
                customer_name=request.form.get('customer_name', ''),
                phone=request.form.get('phone', ''),
                address=request.form.get('address', ''),
                delivery_date=delivery_date,
                driver_id=driver_id,
                notes=request.form.get('notes', '').strip() or None
            )
            flash('Delivery updated successfully.', 'success')
        elif action == 'assign_driver':
            driver_id = _parse_optional_id(request.form.get('driver_id'), 'Driver')
            DeliveryModel.assign_driver(delivery_id, driver_id)
            flash('Delivery staff member assigned successfully.', 'success')
        elif action == 'update_status':
            next_status = request.form.get('status', '').strip()
            proof = request.form.get('proof', '').strip() or None
            notes = request.form.get('notes', '').strip() or None
            if (proof and len(proof) > 2000) or (notes and len(notes) > 2000):
                raise ValueError('Proof and notes cannot exceed 2000 characters.')
            DeliveryModel.update_status(
                delivery_id, next_status, proof=proof, notes=notes,
                assigned_to=assigned_to
            )
            flash(f'Delivery status updated to {next_status}.', 'success')
        else:
            raise ValueError('Select a valid delivery action.')
    except ValueError as error:
        flash(str(error), 'danger')
    except LookupError:
        abort(404)
    except Exception as error:
        logger.error(f'Unable to update delivery {delivery_id}: {error}')
        flash('Delivery could not be updated. Please try again.', 'danger')

    if return_to_tracking:
        return redirect(url_for(
            'delivery.tracking',
            q=search_term,
            delivery_id=delivery_id
        ))
    return redirect(url_for('delivery.management'))
