css_code = """

/* ==========================================================================
   GLOBAL RESPONSIVE OVERHAUL
   ========================================================================== */

/* Fluid Typography */
html {
    font-size: 16px;
}
@media (max-width: 1024px) {
    html {
        font-size: 15px;
    }
}
@media (max-width: 767px) {
    html {
        font-size: 14px;
    }
}

/* Sidebar Responsive Mechanics */
.sidebar-overlay {
    display: none;
    position: fixed;
    top: 0;
    left: 0;
    width: 100vw;
    height: 100vh;
    background: rgba(0, 0, 0, 0.5);
    z-index: 999;
    backdrop-filter: blur(2px);
    transition: opacity 0.3s ease;
}

@media (max-width: 992px) {
    #sidebar-wrapper {
        transform: translateX(-100%);
        width: 260px;
    }
    
    #sidebar-wrapper.show-sidebar {
        transform: translateX(0);
    }
    
    #page-content-wrapper {
        margin-left: 0 !important;
        width: 100% !important;
    }
    
    .sidebar-overlay.show {
        display: block;
    }
}

@media (min-width: 993px) {
    #sidebar-wrapper {
        transform: translateX(0) !important;
    }
    /* Normal expanded state margin */
    #page-content-wrapper {
        margin-left: var(--sidebar-width);
    }
    /* Collapsed state margin (if implemented) */
    body.sidebar-toggled #page-content-wrapper {
        margin-left: 0;
    }
    body.sidebar-toggled #sidebar-wrapper {
        transform: translateX(-100%) !important;
    }
}

/* Top Navbar Responsive */
.topbar {
    display: flex;
    flex-wrap: nowrap;
    justify-content: space-between;
}
@media (max-width: 767px) {
    .topbar-search {
        display: none !important;
    }
    .topbar {
        padding: 0 1rem;
    }
}

/* POS Billing Mobile Stacking & Sticky Bottom */
@media (max-width: 992px) {
    .pos-layout-row {
        flex-direction: column;
    }
    .pos-layout-row > .col-lg-8,
    .pos-layout-row > .col-lg-4 {
        width: 100%;
        max-width: 100%;
        flex: 0 0 100%;
    }
    
    /* Make Checkout panel full width and flow naturally */
    .checkout-panel-wrapper {
        height: auto !important;
        max-height: none !important;
        overflow: visible !important;
        margin-top: 20px;
    }
    
    /* Sticky Pay Now button on mobile */
    .mobile-sticky-pay {
        position: sticky;
        bottom: 0;
        z-index: 1040;
        background: var(--card-bg);
        padding: 15px;
        box-shadow: 0 -4px 15px rgba(0,0,0,0.1);
        border-top: 1px solid var(--border-color);
        margin: 0 -15px -15px -15px; /* Offset card padding */
    }
    
    /* Buttons minimum touch height */
    .btn, .form-control {
        min-height: 44px;
    }
}

/* Responsive Mobile Cards for Generic Tables (Optional but powerful) */
@media (max-width: 767px) {
    .table-responsive-cards table,
    .table-responsive-cards thead,
    .table-responsive-cards tbody,
    .table-responsive-cards th,
    .table-responsive-cards td,
    .table-responsive-cards tr {
        display: block;
    }
    
    .table-responsive-cards thead tr {
        position: absolute;
        top: -9999px;
        left: -9999px;
    }
    
    .table-responsive-cards tr {
        border: 1px solid var(--border-color);
        border-radius: 8px;
        margin-bottom: 1rem;
        background: var(--card-bg);
        padding: 0.5rem;
    }
    
    .table-responsive-cards td {
        border: none;
        border-bottom: 1px solid rgba(0,0,0,0.05);
        position: relative;
        padding-left: 50% !important;
        text-align: right;
        min-height: 40px;
        display: flex;
        justify-content: flex-end;
        align-items: center;
    }
    
    .table-responsive-cards td:last-child {
        border-bottom: 0;
    }
    
    .table-responsive-cards td:before {
        position: absolute;
        top: 50%;
        left: 15px;
        width: 45%;
        padding-right: 10px;
        white-space: nowrap;
        text-align: left;
        font-weight: bold;
        color: var(--text-muted);
        content: attr(data-label);
        transform: translateY(-50%);
    }
}

/* Generic Utilities */
.table-responsive {
    width: 100%;
    overflow-x: auto;
    -webkit-overflow-scrolling: touch;
}
img {
    max-width: 100%;
    height: auto;
}
"""

with open("d:\\Project\\Billing_webapp\\billing_system\\static\\css\\style.css", "a", encoding="utf-8") as f:
    f.write(css_code)

print("Appended responsive CSS.")
