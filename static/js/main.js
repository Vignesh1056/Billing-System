document.addEventListener('DOMContentLoaded', function() {
    // Responsive Sidebar Toggle
    const sidebarToggle = document.getElementById('sidebarToggle');
    const sidebarWrapper = document.getElementById('sidebar-wrapper');
    const sidebarOverlay = document.getElementById('sidebarOverlay');

    function toggleSidebar(e) {
        if (e) e.preventDefault();
        document.body.classList.toggle('sidebar-toggled');
        if (sidebarWrapper) sidebarWrapper.classList.toggle('show-sidebar');
        if (sidebarOverlay) sidebarOverlay.classList.toggle('show');
    }

    if (sidebarToggle) {
        sidebarToggle.addEventListener('click', toggleSidebar);
    }

    if (sidebarOverlay) {
        sidebarOverlay.addEventListener('click', toggleSidebar);
    }

    // Rotate sidebar chevrons smoothly when submenus open/close
    document.querySelectorAll('#sidebar-wrapper [data-bs-toggle="collapse"]').forEach(trigger => {
        const targetSelector = trigger.getAttribute('href') || trigger.getAttribute('data-bs-target');
        const target = targetSelector ? document.querySelector(targetSelector) : null;
        const chevron = trigger.querySelector('.transition-chevron');
        if (!target || !chevron) return;

        target.addEventListener('show.bs.collapse', () => chevron.classList.add('rotate-180'));
        target.addEventListener('hide.bs.collapse', () => chevron.classList.remove('rotate-180'));
    });

    // Auto-close sidebar on mobile when clicking a navigation link
    document.querySelectorAll('#sidebar-wrapper .sidebar-nav-link:not([data-bs-toggle="collapse"])').forEach(link => {
        link.addEventListener('click', () => {
            if (window.innerWidth < 992 && sidebarWrapper && sidebarWrapper.classList.contains('show-sidebar')) {
                toggleSidebar();
            }
        });
    });

    // Theme Toggle (Light default, Dark supported)
    const themeToggle = document.getElementById('themeToggle');
    const htmlElement = document.documentElement;
    const themeIcon = themeToggle ? themeToggle.querySelector('i') : null;

    function applyThemeIcon(theme) {
        if (!themeIcon) return;
        themeIcon.classList.toggle('fa-sun', theme === 'dark');
        themeIcon.classList.toggle('fa-moon', theme !== 'dark');
    }

    function setTheme(theme) {
        htmlElement.setAttribute('data-bs-theme', theme);
        localStorage.setItem('theme', theme);
        applyThemeIcon(theme);
        window.dispatchEvent(new Event('themeChanged'));
    }

    const currentTheme = htmlElement.getAttribute('data-bs-theme') || localStorage.getItem('theme') || 'light';
    applyThemeIcon(currentTheme);

    if (themeToggle) {
        themeToggle.addEventListener('click', () => {
            const active = htmlElement.getAttribute('data-bs-theme') || 'light';
            setTheme(active === 'dark' ? 'light' : 'dark');
        });
    }

    // Real-Time Clock
    function updateClock() {
        const clockElement = document.getElementById('real-time-clock');
        if (!clockElement) return;
        const now = new Date();
        clockElement.textContent = now.toLocaleString('en-IN', {
            weekday: 'short',
            day: '2-digit',
            month: 'short',
            hour: '2-digit',
            minute: '2-digit'
        });
    }
    setInterval(updateClock, 30000);
    updateClock();

    // Flash Messages via SweetAlert2 Toast
    document.querySelectorAll('.flash-msg').forEach(msg => {
        const category = msg.getAttribute('data-category');
        const message = msg.getAttribute('data-message');
        if (!message) return;

        let icon = 'info';
        if (category === 'success') icon = 'success';
        else if (category === 'danger' || category === 'error') icon = 'error';
        else if (category === 'warning') icon = 'warning';

        Swal.fire({
            toast: true,
            position: 'top-end',
            icon: icon,
            title: message,
            showConfirmButton: false,
            timer: 3200,
            timerProgressBar: true,
            didOpen: (toast) => {
                toast.addEventListener('mouseenter', Swal.stopTimer);
                toast.addEventListener('mouseleave', Swal.resumeTimer);
            }
        });
    });

    // Initialize DataTables automatically for elements with class 'datatable'
    if ($.fn.DataTable) {
        $('.datatable').DataTable({
            pageLength: 10,
            language: {
                search: '_INPUT_',
                searchPlaceholder: 'Search records...',
                emptyTable: 'No records available.'
            }
        });
    }
});
