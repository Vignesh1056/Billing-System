import re

with open('templates/base.html', 'r', encoding='utf-8') as f:
    content = f.read()

start_marker = '<div class="px-3 py-2 text-xs fw-semibold text-uppercase text-muted tracking-wider">Main Menu</div>'
end_marker = '</ul>\n        </div>\n\n        <!-- Main Page Content -->'

new_sidebar = '''<div class="px-3 py-2 text-xs fw-semibold text-uppercase text-muted tracking-wider">Main Menu</div>
            <ul class="sidebar-nav">
                {% set active_page = request.endpoint %}
                {% set active_tab = request.args.get('tab', '') %}
                
                <li class="sidebar-nav-item">
                    <a href="{{ url_for('dashboard.index') }}" class="sidebar-nav-link {% if active_page == 'dashboard.index' %}active{% endif %}">
                        <i class="fas fa-chart-pie me-2"></i> Dashboard
                    </a>
                </li>
                <li class="sidebar-nav-item">
                    <a href="{{ url_for('billing.index') }}" class="sidebar-nav-link {% if active_page == 'billing.index' %}active{% endif %}">
                        <i class="fas fa-cash-register me-2"></i> POS Billing
                    </a>
                </li>
                
                <!-- Inventory & Catalog Submenu -->
                {% set inv_active = active_page in ['products.index', 'suppliers.index', 'purchases.index', 'categories.index'] %}
                {% if current_user.role_name not in ['Billing Staff', 'Employee', 'Cashier'] %}
                <li class="sidebar-nav-item">
                    <a href="#inventorySubmenu" data-bs-toggle="collapse" aria-expanded="{{ 'true' if inv_active else 'false' }}" class="sidebar-nav-link d-flex justify-content-between align-items-center {% if inv_active %}active{% endif %}">
                        <div><i class="fas fa-box-open me-2"></i> Inventory & Catalog</div>
                        <i class="fas fa-chevron-down fs-7 transition-chevron {% if inv_active %}rotate-180{% endif %}"></i>
                    </a>
                    <ul class="collapse list-unstyled {{ 'show' if inv_active else '' }}" id="inventorySubmenu">
                        <li class="ps-3 py-1">
                            <a href="{{ url_for('products.index') }}" class="sidebar-nav-link {% if active_page == 'products.index' %}active{% endif %}">
                                <i class="fas fa-circle ms-2" style="font-size: 0.5rem; margin-right: 12px;"></i> Products
                            </a>
                        </li>
                        <li class="ps-3 py-1">
                            <a href="{{ url_for('categories.index') }}" class="sidebar-nav-link {% if active_page == 'categories.index' %}active{% endif %}">
                                <i class="fas fa-circle ms-2" style="font-size: 0.5rem; margin-right: 12px;"></i> Categories
                            </a>
                        </li>
                        <li class="ps-3 py-1">
                            <a href="{{ url_for('suppliers.index') }}" class="sidebar-nav-link {% if active_page == 'suppliers.index' %}active{% endif %}">
                                <i class="fas fa-circle ms-2" style="font-size: 0.5rem; margin-right: 12px;"></i> Suppliers
                            </a>
                        </li>
                        <li class="ps-3 py-1">
                            <a href="{{ url_for('purchases.index') }}" class="sidebar-nav-link {% if active_page == 'purchases.index' %}active{% endif %}">
                                <i class="fas fa-circle ms-2" style="font-size: 0.5rem; margin-right: 12px;"></i> Purchases
                            </a>
                        </li>
                    </ul>
                </li>
                {% endif %}

                <!-- Sales & CRM Submenu -->
                {% set sales_active = active_page in ['customers.index', 'reports.index'] %}
                <li class="sidebar-nav-item mt-2">
                    <a href="#salesSubmenu" data-bs-toggle="collapse" aria-expanded="{{ 'true' if sales_active else 'false' }}" class="sidebar-nav-link d-flex justify-content-between align-items-center {% if sales_active %}active{% endif %}">
                        <div><i class="fas fa-chart-line me-2"></i> Sales & CRM</div>
                        <i class="fas fa-chevron-down fs-7 transition-chevron {% if sales_active %}rotate-180{% endif %}"></i>
                    </a>
                    <ul class="collapse list-unstyled {{ 'show' if sales_active else '' }}" id="salesSubmenu">
                        <li class="ps-3 py-1">
                            <a href="{{ url_for('customers.index') }}" class="sidebar-nav-link {% if active_page == 'customers.index' %}active{% endif %}">
                                <i class="fas fa-circle ms-2" style="font-size: 0.5rem; margin-right: 12px;"></i> Customers
                            </a>
                        </li>
                        <li class="ps-3 py-1">
                            <a href="{{ url_for('reports.index') }}" class="sidebar-nav-link {% if active_page == 'reports.index' %}active{% endif %}">
                                <i class="fas fa-circle ms-2" style="font-size: 0.5rem; margin-right: 12px;"></i> Sales History
                            </a>
                        </li>
                        {% if current_user.role_name not in ['Billing Staff', 'Employee', 'Cashier'] %}
                        <li class="ps-3 py-1">
                            <a href="{{ url_for('reports.index') }}#reports" class="sidebar-nav-link">
                                <i class="fas fa-circle ms-2" style="font-size: 0.5rem; margin-right: 12px;"></i> Reports
                            </a>
                        </li>
                        {% endif %}
                    </ul>
                </li>

                <!-- Human Resources -->
                {% if current_user.role_name not in ['Billing Staff', 'Employee', 'Cashier'] %}
                {% set hr_active = active_page in ['employees.index'] %}
                <li class="sidebar-nav-item mt-2">
                    <a href="#hrSubmenu" data-bs-toggle="collapse" aria-expanded="{{ 'true' if hr_active else 'false' }}" class="sidebar-nav-link d-flex justify-content-between align-items-center {% if hr_active %}active{% endif %}">
                        <div><i class="fas fa-users me-2"></i> Human Resources</div>
                        <i class="fas fa-chevron-down fs-7 transition-chevron {% if hr_active %}rotate-180{% endif %}"></i>
                    </a>
                    <ul class="collapse list-unstyled {{ 'show' if hr_active else '' }}" id="hrSubmenu">
                        <li class="ps-3 py-1">
                            <a href="{{ url_for('employees.index') }}" class="sidebar-nav-link {% if active_page == 'employees.index' %}active{% endif %}">
                                <i class="fas fa-circle ms-2" style="font-size: 0.5rem; margin-right: 12px;"></i> Employee Management
                            </a>
                        </li>
                    </ul>
                </li>
                {% endif %}

                <!-- SYSTEM -->
                <li class="px-3 py-2 mt-3 text-xs fw-semibold text-uppercase text-muted tracking-wider">System</li>
                {% if current_user.role_name not in ['Billing Staff', 'Employee', 'Cashier'] %}
                <li class="sidebar-nav-item">
                    <a href="{{ url_for('dashboard.security') }}" class="sidebar-nav-link text-danger {% if active_page == 'dashboard.security' %}active{% endif %}">
                        <i class="fas fa-shield-alt me-2"></i> Security
                    </a>
                </li>
                <li class="sidebar-nav-item">
                    <a href="{{ url_for('settings.index') }}" class="sidebar-nav-link {% if active_page == 'settings.index' %}active{% endif %}">
                        <i class="fas fa-cog me-2"></i> Settings
                    </a>
                </li>
                {% endif %}
                <li class="sidebar-nav-item">
                    <a href="javascript:void(0)" onclick="confirmLogout()" class="sidebar-nav-link text-danger">
                        <i class="fas fa-sign-out-alt me-2"></i> Logout
                    </a>
                </li>
            </ul>
        </div>

        <!-- Main Page Content -->'''

pattern = re.compile(re.escape(start_marker) + r".*?" + re.escape(end_marker), re.DOTALL)
new_content = pattern.sub(new_sidebar, content)

with open('templates/base.html', 'w', encoding='utf-8') as f:
    f.write(new_content)
print("Updated sidebar layout.")
