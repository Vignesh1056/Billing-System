// Customer Search & Quick Add Logic
document.addEventListener('DOMContentLoaded', function() {
    const customerSearch = document.getElementById('customerSearch');
    const customerSearchResults = document.getElementById('customerSearchResults');
    const selectedCustomerId = document.getElementById('selectedCustomerId');
    const selectedCustomerBadge = document.getElementById('selectedCustomerBadge');
    const selectedCustomerName = document.getElementById('selectedCustomerName');
    const clearCustomerBtn = document.getElementById('clearCustomerBtn');
    
    let customerSearchTimeout;
    
    if(customerSearch) {
        customerSearch.addEventListener('input', function() {
            clearTimeout(customerSearchTimeout);
            const query = this.value.trim();
            
            if (query.length < 2) {
                customerSearchResults.classList.add('d-none');
                return;
            }
            
            customerSearchTimeout = setTimeout(() => {
                fetch(`/billing/search_customer?q=${encodeURIComponent(query)}`)
                    .then(res => res.json())
                    .then(data => {
                        customerSearchResults.innerHTML = '';
                        if (data.length > 0) {
                            data.forEach(c => {
                                const a = document.createElement('a');
                                a.href = '#';
                                a.className = 'list-group-item list-group-item-action py-2';
                                a.innerHTML = `<div class="d-flex justify-content-between align-items-center">
                                                    <div class="fw-bold">${c.name}</div>
                                                    <span class="badge bg-secondary">${c.phone}</span>
                                               </div>
                                               <small class="text-muted">${c.address || ''}</small>`;
                                a.addEventListener('click', (e) => {
                                    e.preventDefault();
                                    selectCustomer(c.id, c.name, c.phone);
                                });
                                customerSearchResults.appendChild(a);
                            });
                            customerSearchResults.classList.remove('d-none');
                        } else {
                            customerSearchResults.innerHTML = '<div class="list-group-item text-muted text-center py-3">No customers found</div>';
                            customerSearchResults.classList.remove('d-none');
                        }
                    });
            }, 300);
        });
        
        document.addEventListener('click', function(e) {
            if (!customerSearch.contains(e.target) && !customerSearchResults.contains(e.target)) {
                customerSearchResults.classList.add('d-none');
            }
        });
    }
    
    function selectCustomer(id, name, phone) {
        selectedCustomerId.value = id;
        selectedCustomerName.textContent = `${name} (${phone})`;
        customerSearch.value = '';
        customerSearchResults.classList.add('d-none');
        
        // UI Toggle
        customerSearch.parentElement.classList.add('d-none');
        selectedCustomerBadge.classList.remove('d-none');
    }
    
    if(clearCustomerBtn) {
        clearCustomerBtn.addEventListener('click', () => {
            selectedCustomerId.value = '';
            selectedCustomerBadge.classList.add('d-none');
            customerSearch.parentElement.classList.remove('d-none');
        });
    }

    // Quick Add Customer Save
    const btnSaveQuickCustomer = document.getElementById('btnSaveQuickCustomer');
    if(btnSaveQuickCustomer) {
        btnSaveQuickCustomer.addEventListener('click', function() {
            const name = document.getElementById('qa_name').value.trim();
            const phone = document.getElementById('qa_phone').value.trim();
            const email = document.getElementById('qa_email').value.trim();
            const address = document.getElementById('qa_address').value.trim();
            
            if (!name || !phone) {
                Swal.fire('Error', 'Name and Mobile Number are required.', 'error');
                return;
            }
            
            const btn = this;
            btn.disabled = true;
            btn.innerHTML = '<i class="fas fa-spinner fa-spin me-2"></i> Saving...';
            
            // Get CSRF Token. Since billing.html has a meta tag, we can grab it, or assume it's disabled for testing.
            let csrfToken = '';
            const metaCsrf = document.querySelector('meta[name="csrf-token"]');
            if (metaCsrf) csrfToken = metaCsrf.getAttribute('content');
            
            fetch('/customers/quick_add', {
                method: 'POST',
                headers: {
                    'Content-Type': 'application/json',
                    'X-CSRFToken': csrfToken
                },
                body: JSON.stringify({ name, phone, email, address })
            })
            .then(res => res.json())
            .then(data => {
                btn.disabled = false;
                btn.innerHTML = '<i class="fas fa-save me-2"></i> Save & Select';
                
                if (data.success) {
                    const m = bootstrap.Modal.getInstance(document.getElementById('quickAddCustomerModal'));
                    m.hide();
                    document.getElementById('quickAddCustomerForm').reset();
                    selectCustomer(data.customer.id, data.customer.name, data.customer.phone);
                    
                    Swal.fire({
                        toast: true,
                        position: 'top-end',
                        icon: 'success',
                        title: 'Customer created!',
                        showConfirmButton: false,
                        timer: 2000
                    });
                } else {
                    Swal.fire('Error', data.message, 'error');
                }
            })
            .catch(err => {
                btn.disabled = false;
                btn.innerHTML = '<i class="fas fa-save me-2"></i> Save & Select';
                Swal.fire('Error', 'Failed to communicate with server.', 'error');
            });
        });
    }
});
