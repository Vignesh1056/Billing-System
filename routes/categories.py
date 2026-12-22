from flask import Blueprint, render_template, request, flash, redirect, url_for, jsonify
from flask_login import login_required
from models.product_model import ProductModel
from utils.logger import LogManager

logger = LogManager.get_logger("categories_route")
categories_bp = Blueprint('categories', __name__)

from utils.decorators import permission_required

@categories_bp.route('/')
@login_required
def index():
    categories = ProductModel.get_categories()
    return render_template('categories.html', categories=categories)

@categories_bp.route('/add', methods=['POST'])
@login_required
def add():
    name = request.form.get('name')
    description = request.form.get('description', '')
    
    if name:
        try:
            ProductModel.add_category(name, description)
            flash('Category added successfully', 'success')
        except Exception as e:
            flash(f'Error adding category: {str(e)}', 'danger')
    return redirect(url_for('categories.index'))

@categories_bp.route('/edit/<int:category_id>', methods=['POST'])
@login_required
def edit(category_id):
    name = request.form.get('name')
    description = request.form.get('description', '')
    
    if name:
        try:
            ProductModel.update_category(category_id, name, description)
            flash('Category updated successfully', 'success')
        except Exception as e:
            flash(f'Error updating category: {str(e)}', 'danger')
    return redirect(url_for('categories.index'))

@categories_bp.route('/delete/<int:category_id>', methods=['POST'])
@login_required
def delete(category_id):
    try:
        success = ProductModel.delete_category(category_id)
        if success:
            return jsonify({'success': True, 'message': 'Category deleted successfully'})
        return jsonify({'success': False, 'message': 'Could not delete category'})
    except Exception as e:
        # Most likely foreign key constraint failure
        return jsonify({'success': False, 'message': 'Cannot delete category in use by products.'})
