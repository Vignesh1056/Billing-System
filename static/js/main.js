document.addEventListener('DOMContentLoaded', function() {
    
    // Responsive Sidebar Toggle
    const sidebarToggle = document.body.querySelector('#sidebarToggle');
    const sidebarWrapper = document.getElementById('sidebar-wrapper');
    const sidebarOverlay = document.getElementById('sidebarOverlay');
    
    function toggleSidebar(e) {
        if(e) e.preventDefault();
        document.body.classList.toggle('sidebar-toggled');
        sidebarWrapper.classList.toggle('show-sidebar');
        if(sidebarOverlay) sidebarOverlay.classList.toggle('show');
    }

    if (sidebarToggle) {
        sidebarToggle.addEventListener('click', toggleSidebar);
    }
    
    if (sidebarOverlay) {
        sidebarOverlay.addEventListener('click', toggleSidebar);
    }
    
    // Auto-close sidebar on mobile when clicking a link
    const sidebarLinks = document.querySelectorAll('#sidebar-wrapper .sidebar-nav-link:not([data-bs-toggle="collapse"])');
    sidebarLinks.forEach(link => {
        link.addEventListener('click', () => {
            if (window.innerWidth < 992 && sidebarWrapper.classList.contains('show-sidebar')) {
                toggleSidebar();
            }
        });
    });

    // Theme Toggle (Dark / Light)
    const themeToggle = document.getElementById('themeToggle');
    const htmlElement = document.documentElement;
    const themeIcon = themeToggle.querySelector('i');

    function setTheme(theme) {
        htmlElement.setAttribute('data-bs-theme', theme);
        localStorage.setItem('theme', theme);
        if (theme === 'dark') {
            themeIcon.classList.remove('fa-moon');
            themeIcon.classList.add('fa-sun');
        } else {
            themeIcon.classList.remove('fa-sun');
            themeIcon.classList.add('fa-moon');
        }
        
        // Dispatch event for charts to redraw if needed
        window.dispatchEvent(new Event('themeChanged'));
    }

    const savedTheme = localStorage.getItem('theme') || 'dark';
    setTheme(savedTheme);

    themeToggle.addEventListener('click', () => {
        const currentTheme = htmlElement.getAttribute('data-bs-theme');
        setTheme(currentTheme === 'dark' ? 'light' : 'dark');
    });

    // Real-Time Clock
    function updateClock() {
        const clockElement = document.getElementById('real-time-clock');
        if (clockElement) {
            const now = new Date();
            const options = { weekday: 'short', year: 'numeric', month: 'short', day: 'numeric', hour: '2-digit', minute: '2-digit', second: '2-digit' };
            clockElement.textContent = now.toLocaleDateString('en-US', options);
        }
    }
    setInterval(updateClock, 1000);
    updateClock();

    // SweetAlert2 for Flash Messages
    const flashMessages = document.querySelectorAll('.flash-msg');
    flashMessages.forEach(msg => {
        const category = msg.getAttribute('data-category');
        const message = msg.getAttribute('data-message');
        
        // Map flask categories to sweetalert icons
        let icon = 'info';
        if (category === 'success') icon = 'success';
        if (category === 'danger' || category === 'error') icon = 'error';
        if (category === 'warning') icon = 'warning';

        Swal.fire({
            toast: true,
            position: 'top-end',
            icon: icon,
            title: message,
            showConfirmButton: false,
            timer: 3000,
            timerProgressBar: true,
            didOpen: (toast) => {
                toast.addEventListener('mouseenter', Swal.stopTimer)
                toast.addEventListener('mouseleave', Swal.resumeTimer)
            }
        });
    });

    // Initialize DataTables automatically for elements with class 'datatable'
    if ($.fn.DataTable) {
        $('.datatable').DataTable({
            "pageLength": 10,
            "language": {
                "search": "_INPUT_",
                "searchPlaceholder": "Search records...",
                "emptyTable": "No records available."
            }
        });
    }
});
