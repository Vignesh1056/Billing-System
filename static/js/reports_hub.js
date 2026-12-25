(function() {
    'use strict';

    const cfg = window.REPORT_HUB_CONFIG || {};
    if (!cfg.section || !cfg.apiUrl) return;

    const state = {
        data: null,
        activeSubtab: cfg.initialSubtab || null,
        sortKey: null,
        sortDir: 'asc',
        page: 1,
        pageSize: 10,
        charts: [],
        localSearch: ''
    };

    const el = {
        startDate: document.getElementById('filterStartDate'),
        endDate: document.getElementById('filterEndDate'),
        search: document.getElementById('filterSearch'),
        branch: document.getElementById('filterBranch'),
        form: document.getElementById('reportFilterForm'),
        resetBtn: document.getElementById('resetFiltersBtn'),
        refreshBtn: document.getElementById('reportRefreshBtn'),
        retryBtn: document.getElementById('reportRetryBtn'),
        errorBanner: document.getElementById('reportErrorBanner'),
        errorMsg: document.getElementById('reportErrorMessage'),
        loading: document.getElementById('reportLoadingOverlay'),
        kpiGrid: document.getElementById('reportKpiGrid'),
        chartsGrid: document.getElementById('reportChartsGrid'),
        subtabs: document.getElementById('reportSubtabs'),
        thead: document.getElementById('reportTableHead'),
        tbody: document.getElementById('reportTableBody'),
        tfoot: document.getElementById('reportTableFoot'),
        tableMeta: document.getElementById('reportTableMeta'),
        pageSize: document.getElementById('reportPageSize'),
        pagination: document.getElementById('reportPagination'),
        paginationInfo: document.getElementById('reportPaginationInfo'),
        generatedAt: document.getElementById('reportGeneratedAt')
    };

    function currencySymbol() {
        return (state.data && state.data.currency) || '₹';
    }

    function formatValue(val, type) {
        if (val === null || val === undefined || val === '') return '—';
        if (type === 'currency') {
            const num = Number(val);
            if (!Number.isFinite(num)) return currencySymbol() + '0.00';
            const sign = num < 0 ? '-' : '';
            return sign + currencySymbol() + Math.abs(num).toLocaleString('en-IN', {
                minimumFractionDigits: 2,
                maximumFractionDigits: 2
            });
        }
        if (type === 'int') {
            const num = Math.round(Number(val) || 0);
            return num.toLocaleString('en-IN');
        }
        if (type === 'number') {
            const num = Number(val);
            return Number.isFinite(num)
                ? num.toLocaleString('en-IN', { minimumFractionDigits: 2, maximumFractionDigits: 2 })
                : '0.00';
        }
        if (type === 'percent') {
            const num = Number(val);
            return (Number.isFinite(num) ? num.toFixed(2) : '0.00') + '%';
        }
        return String(val);
    }

    function badgeTone(text) {
        const s = String(text || '').toLowerCase();
        if (['paid', 'in stock', 'delivered', 'approved', 'completed', 'in'].includes(s)) return 'status-badge-success';
        if (['partial', 'partially paid', 'low stock', 'pending', 'out for delivery', 'assigned'].includes(s)) return 'status-badge-warning';
        if (['unpaid', 'out of stock', 'failed', 'cancelled', 'rejected', 'returned', 'out'].includes(s)) return 'status-badge-danger';
        return 'status-badge-neutral';
    }

    function setLoading(isLoading) {
        el.loading.classList.toggle('d-none', !isLoading);
    }

    function showError(msg) {
        el.errorMsg.textContent = msg || 'Unable to load report data.';
        el.errorBanner.classList.remove('d-none');
        el.errorBanner.classList.add('d-flex');
    }

    function hideError() {
        el.errorBanner.classList.add('d-none');
        el.errorBanner.classList.remove('d-flex');
    }

    function buildQueryParams(includeSubtab) {
        const params = new URLSearchParams();
        if (el.startDate.value) params.set('start_date', el.startDate.value);
        if (el.endDate.value) params.set('end_date', el.endDate.value);
        if (el.search.value.trim()) params.set('search', el.search.value.trim());
        if (el.branch && el.branch.value) params.set('branch_id', el.branch.value);
        if (includeSubtab && state.activeSubtab) params.set('subtab', state.activeSubtab);
        return params;
    }

    function fetchReport() {
        hideError();
        setLoading(true);
        const params = buildQueryParams(false);
        const url = cfg.apiUrl + (params.toString() ? '?' + params.toString() : '');

        fetch(url, { credentials: 'same-origin', headers: { 'Accept': 'application/json' } })
            .then(async res => {
                let body = null;
                const ct = res.headers.get('content-type') || '';
                if (ct.includes('application/json')) {
                    body = await res.json();
                }
                if (!res.ok) {
                    const errText = (body && body.error) || (res.status === 403 ? 'You do not have permission to view this report.' : 'Server error while loading report.');
                    throw new Error(errText);
                }
                if (!body || !body.success) {
                    throw new Error((body && body.error) || 'Invalid response from server.');
                }
                return body;
            })
            .then(data => {
                state.data = data;
                state.localSearch = '';
                const subKeys = Object.keys(data.subtabs || {});
                if (!state.activeSubtab || !subKeys.includes(state.activeSubtab)) {
                    state.activeSubtab = subKeys[0] || null;
                }
                state.page = 1;
                if (el.generatedAt && data.generated_at) {
                    el.generatedAt.textContent = 'Updated ' + data.generated_at;
                }
                renderKpis(data.summary_cards || []);
                renderCharts(data.charts || []);
                renderSubtabs(data.subtabs || {});
                renderTable();
            })
            .catch(err => {
                showError(err.message || 'Network error while fetching report.');
            })
            .finally(() => {
                setLoading(false);
            });
    }

    function renderKpis(cards) {
        el.kpiGrid.replaceChildren();
        cards.forEach(c => {
            const card = document.createElement('div');
            card.className = 'kpi-card report-kpi-accent-' + (c.tone || 'neutral');

            const label = document.createElement('div');
            label.className = 'kpi-label';
            label.textContent = c.label || '';

            const value = document.createElement('div');
            value.className = 'kpi-value';
            if (c.tone === 'success') value.classList.add('text-success');
            if (c.tone === 'danger') value.classList.add('text-danger');
            if (c.tone === 'warning') value.classList.add('text-warning');
            value.textContent = c.type === 'text' ? String(c.value ?? '—') : formatValue(c.value, c.type);

            const meta = document.createElement('div');
            meta.className = 'kpi-meta';
            meta.textContent = c.meta || '';

            card.append(label, value, meta);
            el.kpiGrid.appendChild(card);
        });
    }

    function destroyCharts() {
        state.charts.forEach(ch => {
            try { ch.destroy(); } catch (e) {}
        });
        state.charts = [];
    }

    function getThemeColors() {
        const isDark = document.documentElement.getAttribute('data-bs-theme') === 'dark';
        return {
            text: isDark ? '#94a3b8' : '#64748b',
            grid: isDark ? 'rgba(148, 163, 184, 0.12)' : 'rgba(15, 23, 42, 0.06)',
            border: isDark ? '#111827' : '#ffffff',
            empty: isDark ? '#1f2937' : '#e2e8f0'
        };
    }

    function renderCharts(chartSpecs) {
        destroyCharts();
        el.chartsGrid.replaceChildren();
        if (!chartSpecs.length || typeof Chart === 'undefined') return;

        const theme = getThemeColors();
        const colClass = chartSpecs.length === 1 ? 'col-12' : 'col-12 col-lg-6';

        chartSpecs.forEach(spec => {
            const col = document.createElement('div');
            col.className = colClass;

            const card = document.createElement('div');
            card.className = 'dashboard-card p-3 h-100';

            const heading = document.createElement('h6');
            heading.className = 'fw-semibold text-sm mb-3';
            heading.textContent = spec.title || '';

            const box = document.createElement('div');
            box.className = 'report-chart-box';

            const canvas = document.createElement('canvas');
            canvas.id = spec.id || ('chart_' + Math.random().toString(36).slice(2));
            box.appendChild(canvas);
            card.append(heading, box);
            col.appendChild(card);
            el.chartsGrid.appendChild(col);

            const isDoughnut = spec.type === 'doughnut' || spec.type === 'pie';
            const datasets = (spec.datasets || []).map(ds => {
                if (isDoughnut) {
                    const vals = (ds.data || []).map(v => Number(v) || 0);
                    const hasData = vals.some(v => v > 0);
                    return {
                        label: ds.label || '',
                        data: hasData ? vals : [1],
                        backgroundColor: hasData ? (ds.colors || ['#1d4ed8', '#15803d', '#b45309', '#b91c1c', '#475569']) : [theme.empty],
                        borderColor: theme.border,
                        borderWidth: 2
                    };
                }
                const color = ds.color || '#1d4ed8';
                const vals = (ds.data || []).map(v => Number(v) || 0);
                return {
                    label: ds.label || '',
                    data: vals,
                    backgroundColor: spec.type === 'line'
                        ? color + '1A'
                        : (Array.isArray(ds.colors) && ds.colors.length ? ds.colors : color),
                    borderColor: color,
                    borderWidth: spec.type === 'line' ? 2 : 0,
                    borderRadius: spec.type === 'bar' ? 4 : 0,
                    fill: spec.type === 'line',
                    tension: 0.25,
                    pointRadius: spec.type === 'line' ? 3 : 0
                };
            });

            const chartLabels = (isDoughnut && (spec.datasets || [])[0] && !(spec.datasets[0].data || []).some(v => Number(v) > 0))
                ? ['No Data']
                : (spec.labels || ['No Data']);

            const options = {
                responsive: true,
                maintainAspectRatio: false,
                indexAxis: spec.horizontal ? 'y' : 'x',
                plugins: {
                    legend: {
                        display: isDoughnut || (spec.datasets || []).length > 1,
                        position: 'bottom',
                        labels: { color: theme.text, font: { family: 'Inter', size: 11 }, boxWidth: 10, padding: 12 }
                    },
                    tooltip: {
                        callbacks: {
                            label: ctx => {
                                const raw = ctx.raw;
                                if (isDoughnut && chartLabels[0] === 'No Data') return 'No data';
                                return (ctx.dataset.label ? ctx.dataset.label + ': ' : '') + formatValue(raw, spec.format || 'number');
                            }
                        }
                    }
                }
            };

            if (isDoughnut) {
                options.cutout = '68%';
            } else {
                options.scales = {
                    x: {
                        beginAtZero: Boolean(spec.horizontal),
                        grid: { display: Boolean(spec.horizontal), color: theme.grid },
                        border: { display: false },
                        ticks: { color: theme.text, font: { family: 'Inter', size: 11 } }
                    },
                    y: {
                        beginAtZero: !spec.horizontal,
                        suggestedMax: 1,
                        grid: { display: !spec.horizontal, color: theme.grid },
                        border: { display: false },
                        ticks: { color: theme.text, font: { family: 'Inter', size: 11 } }
                    }
                };
            }

            const chartInstance = new Chart(canvas, {
                type: spec.type || 'bar',
                data: { labels: chartLabels, datasets },
                options
            });
            state.charts.push(chartInstance);
        });
    }

    function renderSubtabs(subtabs) {
        el.subtabs.replaceChildren();
        Object.keys(subtabs).forEach(key => {
            const sub = subtabs[key];
            const btn = document.createElement('button');
            btn.type = 'button';
            btn.className = 'report-subtab-btn' + (key === state.activeSubtab ? ' active' : '');
            btn.setAttribute('role', 'tab');
            btn.setAttribute('aria-selected', key === state.activeSubtab ? 'true' : 'false');
            btn.textContent = sub.label + ' (' + (sub.total_rows || 0) + ')';
            btn.addEventListener('click', () => {
                state.activeSubtab = key;
                state.sortKey = null;
                state.sortDir = 'asc';
                state.page = 1;
                renderSubtabs(subtabs);
                renderTable();
            });
            el.subtabs.appendChild(btn);
        });
    }

    function getSortedRows(subtab) {
        let rows = (subtab.rows || []).slice();
        if (state.sortKey) {
            const col = (subtab.columns || []).find(c => c.key === state.sortKey);
            const numeric = col && ['currency', 'int', 'number', 'percent'].includes(col.type);
            rows.sort((a, b) => {
                const av = a[state.sortKey];
                const bv = b[state.sortKey];
                let cmp = 0;
                if (numeric) {
                    cmp = (Number(av) || 0) - (Number(bv) || 0);
                } else {
                    cmp = String(av ?? '').localeCompare(String(bv ?? ''), undefined, { numeric: true, sensitivity: 'base' });
                }
                return state.sortDir === 'asc' ? cmp : -cmp;
            });
        }
        return rows;
    }

    function renderTable() {
        const subtabs = (state.data && state.data.subtabs) || {};
        const sub = subtabs[state.activeSubtab];
        el.thead.replaceChildren();
        el.tbody.replaceChildren();
        el.tfoot.replaceChildren();
        el.pagination.replaceChildren();

        if (!sub) {
            const tr = document.createElement('tr');
            const td = document.createElement('td');
            td.className = 'text-center text-muted py-5';
            td.textContent = 'No report data available.';
            tr.appendChild(td);
            el.tbody.appendChild(tr);
            el.tableMeta.textContent = '0 records';
            el.paginationInfo.textContent = 'Page 0 of 0';
            return;
        }

        const columns = sub.columns || [];
        const allRows = getSortedRows(sub);
        const total = allRows.length;
        const totalPages = Math.max(1, Math.ceil(total / state.pageSize));
        if (state.page > totalPages) state.page = totalPages;
        const startIdx = (state.page - 1) * state.pageSize;
        const pageRows = allRows.slice(startIdx, startIdx + state.pageSize);

        // Header
        const hr = document.createElement('tr');
        columns.forEach(col => {
            const th = document.createElement('th');
            th.className = 'sortable-th' + (col.align === 'end' ? ' text-end' : '');
            th.textContent = col.label;
            const icon = document.createElement('i');
            if (state.sortKey === col.key) {
                icon.className = state.sortDir === 'asc' ? 'fas fa-sort-up ms-1' : 'fas fa-sort-down ms-1';
            } else {
                icon.className = 'fas fa-sort ms-1 opacity-25';
            }
            th.appendChild(icon);
            th.addEventListener('click', () => {
                if (state.sortKey === col.key) {
                    state.sortDir = state.sortDir === 'asc' ? 'desc' : 'asc';
                } else {
                    state.sortKey = col.key;
                    state.sortDir = 'asc';
                }
                renderTable();
            });
            hr.appendChild(th);
        });
        el.thead.appendChild(hr);

        // Body
        if (!pageRows.length) {
            const tr = document.createElement('tr');
            const td = document.createElement('td');
            td.colSpan = Math.max(1, columns.length);
            td.className = 'text-center text-muted py-5';
            td.textContent = 'No records match the selected filters.';
            tr.appendChild(td);
            el.tbody.appendChild(tr);
        } else {
            pageRows.forEach(row => {
                const tr = document.createElement('tr');
                columns.forEach(col => {
                    const td = document.createElement('td');
                    if (col.align === 'end') td.classList.add('text-end', 'tabular-nums');
                    const val = row[col.key];
                    if (col.type === 'badge') {
                        const span = document.createElement('span');
                        span.className = 'status-badge ' + badgeTone(val);
                        span.textContent = val || '—';
                        td.appendChild(span);
                    } else {
                        td.textContent = formatValue(val, col.type);
                    }
                    tr.appendChild(td);
                });
                el.tbody.appendChild(tr);
            });
        }

        // Totals footer
        const footer = sub.footer || {};
        if (total && Object.keys(footer).length) {
            const fr = document.createElement('tr');
            columns.forEach((col, idx) => {
                const td = document.createElement('td');
                if (col.align === 'end') td.classList.add('text-end', 'tabular-nums');
                if (idx === 0 && !(col.key in footer)) {
                    td.textContent = 'TOTAL';
                } else if (col.key in footer) {
                    td.textContent = formatValue(footer[col.key], col.type);
                } else {
                    td.textContent = '';
                }
                fr.appendChild(td);
            });
            el.tfoot.appendChild(fr);
        }

        const shownFrom = total ? startIdx + 1 : 0;
        const shownTo = Math.min(startIdx + state.pageSize, total);
        el.tableMeta.textContent = `Showing ${shownFrom}–${shownTo} of ${total} record${total === 1 ? '' : 's'}`;
        el.paginationInfo.textContent = `Page ${state.page} of ${totalPages}`;

        // Pagination controls
        function addPageBtn(label, targetPage, disabled, active) {
            const li = document.createElement('li');
            li.className = 'page-item' + (disabled ? ' disabled' : '') + (active ? ' active' : '');
            const a = document.createElement('button');
            a.type = 'button';
            a.className = 'page-link';
            a.textContent = label;
            a.disabled = disabled;
            a.addEventListener('click', () => {
                state.page = targetPage;
                renderTable();
            });
            li.appendChild(a);
            el.pagination.appendChild(li);
        }

        addPageBtn('Prev', state.page - 1, state.page <= 1, false);
        const startP = Math.max(1, state.page - 2);
        const endP = Math.min(totalPages, startP + 4);
        for (let p = startP; p <= endP; p++) {
            addPageBtn(String(p), p, false, p === state.page);
        }
        addPageBtn('Next', state.page + 1, state.page >= totalPages, false);
    }

    function applyDatePreset(preset) {
        const today = new Date();
        const iso = d => d.toISOString().slice(0, 10);
        let start = '';
        let end = iso(today);

        if (preset === 'today') {
            start = iso(today);
        } else if (preset === '7d') {
            const d = new Date(today);
            d.setDate(d.getDate() - 6);
            start = iso(d);
        } else if (preset === '30d') {
            const d = new Date(today);
            d.setDate(d.getDate() - 29);
            start = iso(d);
        } else if (preset === 'month') {
            start = iso(new Date(today.getFullYear(), today.getMonth(), 1));
        } else if (preset === 'year') {
            start = iso(new Date(today.getFullYear(), 0, 1));
        } else if (preset === 'all') {
            start = '';
            end = '';
        }

        el.startDate.value = start;
        el.endDate.value = end;
        document.querySelectorAll('.preset-btn').forEach(b => b.classList.toggle('active', b.dataset.preset === preset));
        fetchReport();
    }

    // Event wiring
    el.form.addEventListener('submit', e => {
        e.preventDefault();
        fetchReport();
    });

    el.resetBtn.addEventListener('click', () => {
        el.startDate.value = '';
        el.endDate.value = '';
        el.search.value = '';
        if (el.branch && !el.branch.disabled) el.branch.value = '';
        document.querySelectorAll('.preset-btn').forEach(b => b.classList.remove('active'));
        fetchReport();
    });

    if (el.branch) {
        el.branch.addEventListener('change', fetchReport);
    }

    el.refreshBtn.addEventListener('click', fetchReport);
    el.retryBtn.addEventListener('click', fetchReport);

    document.querySelectorAll('.preset-btn').forEach(btn => {
        btn.addEventListener('click', () => applyDatePreset(btn.dataset.preset));
    });

    el.pageSize.addEventListener('change', () => {
        state.pageSize = parseInt(el.pageSize.value, 10) || 10;
        state.page = 1;
        renderTable();
    });

    document.querySelectorAll('.export-trigger').forEach(link => {
        link.addEventListener('click', e => {
            e.preventDefault();
            const fmt = link.dataset.format || 'csv';
            const params = buildQueryParams(true);
            params.set('format', fmt);
            window.location.href = cfg.exportUrl + '?' + params.toString();
        });
    });

    window.addEventListener('themeChanged', () => {
        if (state.data && state.data.charts) {
            renderCharts(state.data.charts);
        }
    });

    fetchReport();
})();
