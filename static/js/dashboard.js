//DataBrew Dashboard JS
//Charts, filters, sidebar collapse, infinite scroll, tab management.

//──── HTML Escaping (XSS prevention) ────
function esc(str) {
  if (!str) return '';
  var d = document.createElement('div');
  d.textContent = str;
  return d.innerHTML;
}

//──── Tab Management ────
function activateTab(btn) {
  document.querySelectorAll('.tab[role="tab"]').forEach(function(t) {
    t.classList.remove('on');
  });
  btn.classList.add('on');

  //Update URL without reload
  var params = new URLSearchParams(window.location.search);
  params.set('tab', btn.dataset.tab);
  var newUrl = window.location.pathname + '?' + params.toString();
  history.replaceState(null, '', newUrl);

  //Hide filter bar on Pipeline & Exports tabs
  var bar = document.getElementById('filterBar');
  if (bar) {
    var tab = btn.dataset.tab;
    bar.style.display = (tab === 'pipeline' || tab === 'exports') ? 'none' : '';
  }
}

//──── Month Dropdown State (Multi-Select) ────
var _monthDebounce = null;

function _updateMonthState() {
  var wrap = document.getElementById('monthDropdown');
  if (!wrap) return;
  var list = wrap.querySelector('.md-list');
  var btn = wrap.querySelector('.md-btn');
  if (!list || !btn) return;

  var selected = Array.from(list.querySelectorAll('.md-item.on:not([data-value="all"]):not([data-value="custom"])'));
  var allItems = list.querySelectorAll('.md-item:not([data-value="all"]):not([data-value="custom"]):not(.md-custom-range)');
  var allItem = list.querySelector('.md-item[data-value="all"]');
  var label = btn.querySelector('.md-label');

  // If nothing selected, select all
  if (selected.length === 0) {
    allItems.forEach(function(i) { i.classList.add('on'); });
    selected = Array.from(list.querySelectorAll('.md-item.on:not([data-value="all"]):not([data-value="custom"])'));
  }

  var isAll = selected.length === allItems.length;
  if (allItem) {
    if (isAll) allItem.classList.add('on');
    else allItem.classList.remove('on');
  }

  if (isAll) {
    wrap.dataset.value = 'all';
    label.textContent = gettext('All Data');
  } else if (selected.length === 1) {
    wrap.dataset.value = selected[0].dataset.value;
    label.textContent = selected[0].textContent.trim();
  } else {
    selected.sort(function(a, b) { return a.dataset.value.localeCompare(b.dataset.value); });
    var vals = selected.map(function(el) { return el.dataset.value; });
    wrap.dataset.value = vals.join(',');
    label.textContent = selected[0].textContent.trim() + ' \u2013 ' + selected[selected.length - 1].textContent.trim();
  }
}

//──── Custom Month Dropdown (Multi-Select) ────
function initMonthDropdown() {
  var wrap = document.getElementById('monthDropdown');
  if (!wrap) return;
  var btn = wrap.querySelector('.md-btn');
  var list = wrap.querySelector('.md-list');
  if (!btn || !list) return;

  wrap.classList.remove('open');
  var _lastClicked = null;

  function openList() {
    wrap.classList.add('open');
    var active = list.querySelector('.md-item.on');
    if (active) active.scrollIntoView({ block: 'nearest' });
  }

  function closeList() {
    wrap.classList.remove('open');
  }

  btn.addEventListener('click', function(e) {
    e.stopPropagation();
    // Close other open dropdowns
    document.querySelectorAll('.md-wrap.open').forEach(function(w) {
      if (w !== wrap) w.classList.remove('open');
    });
    if (wrap.classList.contains('open')) closeList();
    else openList();
  });

  list.addEventListener('click', function(e) {
    var item = e.target.closest('.md-item');
    if (!item) return;
    if (item.classList.contains('md-custom-range')) return; // handled by showCustomRange

    // Hide custom range panel if open
    var panel = document.getElementById('customRangePanel');
    if (panel) panel.style.display = 'none';

    var monthItems = list.querySelectorAll('.md-item:not([data-value="all"]):not([data-value="custom"]):not(.md-custom-range)');

    if (item.dataset.value === 'all') {
      // Toggle All: if all on → deselect to latest only; else → select all
      var isAllOn = item.classList.contains('on');
      if (isAllOn) {
        monthItems.forEach(function(i) { i.classList.remove('on'); });
        if (monthItems.length) monthItems[monthItems.length - 1].classList.add('on');
      } else {
        monthItems.forEach(function(i) { i.classList.add('on'); });
      }
    } else if (e.shiftKey && _lastClicked && _lastClicked !== item) {
      // Shift+Click: range select between last clicked and current
      var allArr = Array.from(monthItems);
      var startIdx = allArr.indexOf(_lastClicked);
      var endIdx = allArr.indexOf(item);
      if (startIdx >= 0 && endIdx >= 0) {
        var lo = Math.min(startIdx, endIdx);
        var hi = Math.max(startIdx, endIdx);
        for (var i = lo; i <= hi; i++) allArr[i].classList.add('on');
      }
    } else {
      // Toggle individual month
      item.classList.toggle('on');
      // Ensure at least one month stays selected
      var remaining = list.querySelectorAll('.md-item.on:not([data-value="all"]):not([data-value="custom"])');
      if (remaining.length === 0) item.classList.add('on');
    }

    if (item.dataset.value !== 'all') _lastClicked = item;
    _updateMonthState();

    // Debounced refresh -> wait for user to finish clicking
    clearTimeout(_monthDebounce);
    _monthDebounce = setTimeout(function() {
      updateDashboard();
    }, 600);

    // Keep dropdown open for multi-select
    e.stopPropagation();
  });

  // Close on outside click
  document.addEventListener('click', function(e) {
    if (!wrap.contains(e.target)) closeList();
  });

  // Initialize state from server-rendered .on classes
  _updateMonthState();
}

//──── Month Presets (Last 3, Last 6, YTD) ────
function monthPreset(range) {
  var wrap = document.getElementById('monthDropdown');
  if (!wrap) return;
  var list = wrap.querySelector('.md-list');
  if (!list) return;
  var items = Array.from(list.querySelectorAll('.md-item:not([data-value="all"]):not([data-value="custom"]):not(.md-custom-range)'));
  if (!items.length) return;

  items.forEach(function(i) { i.classList.remove('on'); });

  if (range === 'ytd') {
    // Select all periods in the same year as the latest available period
    var latestYear = items[items.length - 1].dataset.value.substring(0, 4);
    items.forEach(function(item) {
      if (item.dataset.value.substring(0, 4) === latestYear) item.classList.add('on');
    });
  } else {
    // Select the last N periods
    var count = Math.min(range, items.length);
    for (var i = items.length - count; i < items.length; i++) {
      items[i].classList.add('on');
    }
  }

  // Ensure at least one selected
  var selected = list.querySelectorAll('.md-item.on:not([data-value="all"]):not([data-value="custom"])');
  if (selected.length === 0) items[items.length - 1].classList.add('on');

  // Hide custom range panel if open
  var panel = document.getElementById('customRangePanel');
  if (panel) panel.style.display = 'none';

  _updateMonthState();
  clearTimeout(_monthDebounce);
  updateDashboard();
  wrap.classList.remove('open');
}

//──── Generic Custom Dropdown (Location, Category, etc.) ────
function _resetDropdownLabel(wrap, defaultLabel) {
  var label = wrap.querySelector('.md-label');
  if (label) label.textContent = defaultLabel;
  wrap.querySelectorAll('.md-item').forEach(function(i) { i.classList.remove('on'); });
  var first = wrap.querySelector('.md-item');
  if (first) first.classList.add('on');
}

function initFilterDropdown(id, onSelect) {
  var wrap = document.getElementById(id);
  if (!wrap) return;
  var btn = wrap.querySelector('.md-btn');
  var list = wrap.querySelector('.md-list');
  if (!btn || !list) return;

  wrap.classList.remove('open');

  btn.addEventListener('click', function(e) {
    e.stopPropagation();
    // Close other open dropdowns
    document.querySelectorAll('.md-wrap.open').forEach(function(w) {
      if (w !== wrap) w.classList.remove('open');
    });
    wrap.classList.toggle('open');
    if (wrap.classList.contains('open')) {
      var active = list.querySelector('.md-item.on');
      if (active) active.scrollIntoView({ block: 'nearest' });
    }
  });

  list.addEventListener('click', function(e) {
    var item = e.target.closest('.md-item');
    if (!item) return;
    list.querySelectorAll('.md-item').forEach(function(i) { i.classList.remove('on'); });
    item.classList.add('on');
    btn.querySelector('.md-label').textContent = item.textContent.trim();
    wrap.dataset.value = item.dataset.value;
    wrap.classList.remove('open');
    if (onSelect) onSelect(item.dataset.value);
  });

  document.addEventListener('click', function(e) {
    if (!wrap.contains(e.target)) wrap.classList.remove('open');
  });
}

//──── Custom Date Range Picker ────
var _customRangeFreq = '';

function showCustomRange(e) {
  if (e) e.stopPropagation();
  var panel = document.getElementById('customRangePanel');
  if (!panel) return;
  panel.style.display = 'block';

  // Fetch date boundaries from filter_options_api
  var pathParts = window.location.pathname.split('/');
  var slugIdx = pathParts.indexOf('c') + 1;
  var slug = pathParts[slugIdx];
  var sourceId = typeof _getSelectedSources === 'function' ? _getSelectedSources() : '';
  var url = '/c/' + slug + '/dashboard/api/filter-options/';
  if (sourceId) url += '?source=' + encodeURIComponent(sourceId);

  fetch(url)
    .then(function(r) { return r.json(); })
    .then(function(data) {
      if (data.date_range) {
        var dpFrom = document.getElementById('dpFrom');
        var dpTo = document.getElementById('dpTo');
        _customRangeFreq = data.date_range.frequency || '';
        if (data.date_range.min) dpFrom.min = data.date_range.min;
        if (data.date_range.max) {
          dpFrom.max = data.date_range.max;
          dpTo.max = data.date_range.max;
        }
        if (data.date_range.min) dpTo.min = data.date_range.min;
        // Default to full range if not already set
        if (!dpFrom.value && data.date_range.min) dpFrom.value = data.date_range.min;
        if (!dpTo.value && data.date_range.max) dpTo.value = data.date_range.max;
        // Show frequency hint
        var hint = document.getElementById('customRangeHint');
        if (hint) {
          if (_customRangeFreq === 'weekly') hint.textContent = gettext('Dates will snap to week boundaries (Mon\u2013Sun)');
          else if (_customRangeFreq === 'monthly') hint.textContent = gettext('Dates will snap to full months');
          else hint.textContent = '';
        }
      }
    })
    .catch(function() {});
}

function cancelCustomRange() {
  var panel = document.getElementById('customRangePanel');
  if (panel) panel.style.display = 'none';
}

function applyCustomRange() {
  var dpFrom = document.getElementById('dpFrom');
  var dpTo = document.getElementById('dpTo');
  if (!dpFrom || !dpTo || !dpFrom.value || !dpTo.value) return;

  var wrap = document.getElementById('monthDropdown');
  if (wrap) {
    wrap.dataset.value = 'custom';
    var label = wrap.querySelector('.md-label');
    if (label) label.textContent = dpFrom.value + ' \u2013 ' + dpTo.value;
    wrap.classList.remove('open');
  }

  var panel = document.getElementById('customRangePanel');
  if (panel) panel.style.display = 'none';

  // Apply custom period via HTMX partial refresh
  var params = _collectParams();
  params.set('period', 'custom');
  params.set('from', dpFrom.value);
  params.set('to', dpTo.value);
  if (_customRangeFreq) params.set('freq', _customRangeFreq);
  params.delete('months');
  _refreshTab(params);
}

//──── Global Controls ────
function _collectParams(overrides) {
  overrides = overrides || {};

  //Month dropdown (custom component)
  var monthWrap = document.getElementById('monthDropdown');
  var monthVal = monthWrap ? monthWrap.dataset.value : 'all';

  //VAT toggle
  var vatActive = document.querySelector('.sub-tab.on');
  var vat = overrides.vat || (vatActive ? (vatActive.textContent.trim().startsWith('Excl') ? 'excl' : 'incl') : 'incl');

  //Source filter -> controlled by sidebar navigation (URL param)
  var sourceId = new URLSearchParams(window.location.search).get('source') || '';

  //Location filter (custom dropdown)
  var locationWrap = document.getElementById('locationDropdown');
  var location = locationWrap ? locationWrap.dataset.value : '';

  //Category filter (custom dropdown)
  var categoryWrap = document.getElementById('categoryDropdown');
  var category = categoryWrap ? categoryWrap.dataset.value : '';

  //Active tab
  var activeTab = document.querySelector('.tab.on[role="tab"]') || document.querySelector('.tab.on');
  var tab = activeTab ? activeTab.dataset.tab : 'overview';

  var params = new URLSearchParams();

  // Check if currently in custom range mode
  if (monthVal === 'custom') {
    var dpFrom = document.getElementById('dpFrom');
    var dpTo = document.getElementById('dpTo');
    if (dpFrom && dpTo && dpFrom.value && dpTo.value) {
      params.set('period', 'custom');
      params.set('from', dpFrom.value);
      params.set('to', dpTo.value);
    } else {
      // Fallback: check URL params
      var cur = new URLSearchParams(window.location.search);
      if (cur.get('period') === 'custom' && cur.get('from') && cur.get('to')) {
        params.set('period', 'custom');
        params.set('from', cur.get('from'));
        params.set('to', cur.get('to'));
      } else {
        params.set('period', 'months');
      }
    }
  } else {
    params.set('period', 'months');
    if (monthVal !== 'all') {
      params.set('months', monthVal);
    } else {
      //All months -> collect from list items
      var allMonths = [];
      var items = monthWrap ? monthWrap.querySelectorAll('.md-item[data-value]:not([data-value="all"]):not([data-value="custom"])') : [];
      items.forEach(function(el) { allMonths.push(el.dataset.value); });
      if (allMonths.length) params.set('months', allMonths.join(','));
    }
  }
  params.set('vat', vat);
  if (sourceId) params.set('source', sourceId);
  if (location) params.set('location', location);
  if (category) params.set('category', category);
  params.set('tab', tab);

  return params;
}

//──── HTMX Partial Refresh (no full page reload) ────
function _refreshTab(params) {
  // Update browser URL without page reload
  var newUrl = window.location.pathname + '?' + params.toString();
  history.replaceState(null, '', newUrl);

  // Update all tab hx-get URLs so tab switching uses new filters
  var qs = params.toString();
  document.querySelectorAll('.tab[role="tab"]').forEach(function(tab) {
    var url = tab.getAttribute('hx-get');
    if (url) {
      tab.setAttribute('hx-get', url.split('?')[0] + '?' + qs);
    }
  });

  // Sync period labels (fullscreen bar + hero)
  var monthWrap = document.getElementById('monthDropdown');
  if (monthWrap) {
    var mdLabel = monthWrap.querySelector('.md-label');
    if (mdLabel) {
      var txt = mdLabel.textContent;
      var fsPeriod = document.getElementById('fsPeriod');
      var heroPeriod = document.getElementById('heroPeriod');
      if (fsPeriod) fsPeriod.textContent = txt;
      if (heroPeriod) heroPeriod.textContent = txt;
    }
  }

  // Re-fetch active tab content via direct HTMX ajax call
  var activeTab = document.querySelector('.tab.on[role="tab"]');
  if (activeTab) {
    var tabUrl = activeTab.getAttribute('hx-get');
    if (tabUrl) {
      htmx.ajax('GET', tabUrl, {target: '#tabContent', swap: 'innerHTML'});
    }
  }
}

function updateDashboard(source) {
  // If source changed, reset location and category (they may not exist for the new source)
  if (source === 'source') {
    var locationWrap = document.getElementById('locationDropdown');
    var categoryWrap = document.getElementById('categoryDropdown');
    if (locationWrap) { locationWrap.dataset.value = ''; _resetDropdownLabel(locationWrap, gettext('All Locations')); }
    if (categoryWrap) { categoryWrap.dataset.value = ''; _resetDropdownLabel(categoryWrap, gettext('All Categories')); }
  }
  // If location changed, reset category (it may not exist at the new location)
  if (source === 'location') {
    var categoryWrap = document.getElementById('categoryDropdown');
    if (categoryWrap) { categoryWrap.dataset.value = ''; _resetDropdownLabel(categoryWrap, gettext('All Categories')); }
  }
  var params = _collectParams();

  // Source/location changes need full page reload to refresh dropdown options.
  // Category changes in aggregate mode need full reload to update hero stat cards.
  if (source === 'source' || source === 'location' || source === 'category') {
    window.location.search = params.toString();
  } else {
    _refreshTab(params);
  }
}

function setVat(val, el) {
  document.querySelectorAll('.sub-tab').forEach(function(p) {
    p.classList.remove('on');
  });
  el.classList.add('on');
  var params = _collectParams({vat: val});
  _refreshTab(params);
}

//──── Product Detail Expand ────
function toggleProductDetail(row, productName) {
  var detailRow = row.nextElementSibling;
  if (!detailRow || !detailRow.classList.contains('product-detail-row')) return;

  if (detailRow.style.display === 'none') {
    detailRow.style.display = 'table-row';
    var detailDiv = detailRow.querySelector('.product-detail');

    //Build query string from current page params
    var params = new URLSearchParams(window.location.search);
    params.set('product', productName);

    //Get the tenant slug from URL path
    var pathParts = window.location.pathname.split('/');
    var slugIdx = pathParts.indexOf('c') + 1;
    var slug = pathParts[slugIdx];

    detailDiv.innerHTML = '<div style="text-align:center;padding:var(--sp-3);color:var(--ink-3);">' + gettext('Loading...') + '</div>';

    fetch('/c/' + slug + '/dashboard/api/product/?' + params.toString())
      .then(function(r) { return r.json(); })
      .then(function(data) {
        var html = '<div style="display:grid;grid-template-columns:1fr 1fr;gap:var(--sp-4);">';

        //Periodic mini chart
        if (data.periodic && data.periodic.length) {
          html += '<div>';
          html += '<h4 style="font-size:.82rem;font-weight:600;margin-bottom:var(--sp-2);color:var(--ink-2);">' + gettext('Trend') + '</h4>';
          html += '<canvas id="prodChart-' + Date.now() + '" height="120"></canvas>';
          html += '</div>';
        }

        //By location
        if (data.by_location && data.by_location.length) {
          html += '<div>';
          html += '<h4 style="font-size:.82rem;font-weight:600;margin-bottom:var(--sp-2);color:var(--ink-2);">' + gettext('By Location') + '</h4>';
          data.by_location.forEach(function(l, i) {
            html += '<div style="display:flex;justify-content:space-between;padding:.25rem 0;font-size:.82rem;">';
            html += '<span>' + esc(l.name) + '</span>';
            html += '<span style="color:var(--ink-2);">' + Math.round(l.qty).toLocaleString() + ' ' + gettext('units') + '</span>';
            html += '</div>';
          });
          html += '</div>';
        }

        html += '</div>';
        detailDiv.innerHTML = html;

        //Render mini chart
        if (data.periodic && data.periodic.length) {
          var canvas = detailDiv.querySelector('canvas');
          if (canvas) {
            var style = getComputedStyle(document.documentElement);
            var bg2 = style.getPropertyValue('--bg-2').trim();
            var ink2 = style.getPropertyValue('--ink-2').trim();
            var brandColor = style.getPropertyValue('--brand').trim() || '#e8740c';
            new Chart(canvas, {
              type: 'line',
              data: {
                labels: data.periodic.map(function(m) { return m.label; }),
                datasets: [{
                  data: data.periodic.map(function(m) { return m.revenue; }),
                  borderColor: brandColor,
                  backgroundColor: brandColor + '1a',
                  fill: true, tension: .3, pointRadius: 2,
                }]
              },
              options: {
                responsive: true, maintainAspectRatio: false,
                plugins: { legend: { display: false } },
                scales: {
                  y: { beginAtZero: true, grid: { color: bg2 }, ticks: { color: ink2, font: { size: 10 } } },
                  x: { grid: { display: false }, ticks: { color: ink2, font: { size: 10 } } }
                }
              }
            });
          }
        }
      })
      .catch(function() {
        detailDiv.innerHTML = '<p style="color:var(--danger);font-size:.82rem;">' + gettext('Failed to load details.') + '</p>';
      });
  } else {
    detailRow.style.display = 'none';
  }
}

//──── Location Modal ────
function openLocationModal(locationId, locationName) {
  var modal = document.getElementById('locationModal');
  if (!modal) return;
  modal.classList.add('open');
  document.getElementById('locModalTitle').textContent = locationName;
  document.body.style.overflow = 'hidden';

  var content = document.getElementById('locModalContent');
  content.innerHTML = '<div style="text-align:center;padding:var(--sp-5);color:var(--ink-3);">' + gettext('Loading...') + '</div>';

  var params = new URLSearchParams(window.location.search);
  params.set('name', locationName);
  var pathParts = window.location.pathname.split('/');
  var slugIdx = pathParts.indexOf('c') + 1;
  var slug = pathParts[slugIdx];

  fetch('/c/' + slug + '/dashboard/api/location-by-name/?' + params.toString())
    .then(function(r) {
      if (!r.ok) throw new Error('Not found');
      return r.json();
    })
    .then(function(data) {
      var html = '';

      //KPIs
      html += '<div style="display:grid;grid-template-columns:repeat(3,1fr);gap:var(--sp-3);margin-bottom:var(--sp-4);">';
      html += '<div style="background:var(--bg-2);padding:var(--sp-3);border-radius:var(--r1);">';
      html += '<div style="font-size:.72rem;color:var(--ink-3);text-transform:uppercase;">' + gettext('Revenue') + '</div>';
      html += '<div style="font-size:1.2rem;font-weight:700;">' + (window._currencySymbol || 'R') + Math.round(data.totals.revenue).toLocaleString() + '</div>';
      html += '</div>';
      html += '<div style="background:var(--bg-2);padding:var(--sp-3);border-radius:var(--r1);">';
      html += '<div style="font-size:.72rem;color:var(--ink-3);text-transform:uppercase;">' + gettext('Units') + '</div>';
      html += '<div style="font-size:1.2rem;font-weight:700;">' + Math.round(data.totals.qty).toLocaleString() + '</div>';
      html += '</div>';
      html += '<div style="background:var(--bg-2);padding:var(--sp-3);border-radius:var(--r1);">';
      html += '<div style="font-size:.72rem;color:var(--ink-3);text-transform:uppercase;">' + gettext('Rows') + '</div>';
      html += '<div style="font-size:1.2rem;font-weight:700;">' + data.totals.rows.toLocaleString() + '</div>';
      html += '</div>';
      html += '</div>';

      //Two columns: chart + products
      html += '<div style="display:grid;grid-template-columns:1fr 1fr;gap:var(--sp-4);">';

      //Periodic chart
      if (data.periodic && data.periodic.length) {
        html += '<div>';
        html += '<h4 style="font-size:.85rem;font-weight:600;margin-bottom:var(--sp-2);">' + gettext('Trend') + '</h4>';
        html += '<div style="position:relative;height:220px;">';
        html += '<canvas id="locModalChart"></canvas>';
        html += '</div></div>';
      }

      //Top products
      if (data.top_products && data.top_products.length) {
        html += '<div>';
        html += '<h4 style="font-size:.85rem;font-weight:600;margin-bottom:var(--sp-2);">' + gettext('Top Products') + '</h4>';
        data.top_products.forEach(function(p, i) {
          html += '<div style="display:flex;align-items:center;gap:var(--sp-2);padding:.3rem 0;font-size:.82rem;">';
          html += '<span style="font-weight:700;color:var(--ink-3);width:1.5rem;">#' + (i+1) + '</span>';
          html += '<span style="flex:1;">' + esc(p.name) + '</span>';
          html += '<span style="color:var(--ink-2);font-size:.78rem;">' + Math.round(p.qty).toLocaleString() + '</span>';
          html += '</div>';
        });
        html += '</div>';
      }

      html += '</div>';

      //Categories
      if (data.categories && data.categories.length) {
        html += '<div style="margin-top:var(--sp-4);">';
        html += '<h4 style="font-size:.85rem;font-weight:600;margin-bottom:var(--sp-2);">' + gettext('Categories') + '</h4>';
        html += '<div style="display:flex;flex-wrap:wrap;gap:var(--sp-2);">';
        data.categories.forEach(function(c) {
          html += '<span style="background:var(--bg-2);padding:.25rem .6rem;border-radius:var(--r1);font-size:.78rem;">';
          html += esc(c.name) + ' &middot; ' + Math.round(c.qty).toLocaleString() + ' ' + gettext('units');
          html += '</span>';
        });
        html += '</div></div>';
      }

      content.innerHTML = html;

      //Render chart
      var canvas = document.getElementById('locModalChart');
      if (canvas && data.periodic && data.periodic.length) {
        var style = getComputedStyle(document.documentElement);
        var bg2 = style.getPropertyValue('--bg-2').trim();
        var ink2 = style.getPropertyValue('--ink-2').trim();
        var brandColor = style.getPropertyValue('--brand').trim() || '#e8740c';
        if (window._locModalChart) { window._locModalChart.destroy(); }
        window._locModalChart = new Chart(canvas, {
          type: 'line',
          data: {
            labels: data.periodic.map(function(m) { return m.label; }),
            datasets: [{
              label: gettext('Revenue'),
              data: data.periodic.map(function(m) { return m.revenue; }),
              borderColor: brandColor, backgroundColor: brandColor + '1a',
              fill: true, tension: .3, pointRadius: 3,
            }]
          },
          options: {
            responsive: true, maintainAspectRatio: false,
            plugins: { legend: { display: false } },
            scales: {
              y: { beginAtZero: true, grid: { color: bg2 }, ticks: { color: ink2 } },
              x: { grid: { display: false }, ticks: { color: ink2 } }
            }
          }
        });
      }
    })
    .catch(function() {
      content.innerHTML = '<p style="color:var(--danger);font-size:.85rem;text-align:center;padding:var(--sp-4);">' + gettext('No data found for this location.') + '</p>';
    });
}

function closeLocationModal() {
  var modal = document.getElementById('locationModal');
  if (modal) modal.classList.remove('open');
  document.body.style.overflow = '';
  if (window._locModalChart) { window._locModalChart.destroy(); window._locModalChart = null; }
}

//Close modal on Escape
document.addEventListener('keydown', function(e) {
  if (e.key === 'Escape') {
    closeLocationModal();
    closeVolumeModal();
  }
});

//──── Volume / Weight Drill-Down Modal ────
var _volCache = null;  // cached API response

function openVolumeModal(type, title) {
  var modal = document.getElementById('volumeModal');
  if (!modal) return;
  modal.classList.add('open');
  document.getElementById('volModalTitle').textContent = title;
  document.body.style.overflow = 'hidden';

  var content = document.getElementById('volModalContent');
  content.innerHTML = '<div style="text-align:center;padding:var(--sp-5);color:var(--ink-3);">' + gettext('Loading...') + '</div>';

  // Reset filters
  var searchEl = document.getElementById('volSearch');
  if (searchEl) searchEl.value = '';
  var companyEl = document.getElementById('volCompanyFilter');
  if (companyEl) { companyEl.innerHTML = '<option value="">' + gettext('All Companies') + '</option>'; }

  var params = new URLSearchParams(window.location.search);
  params.set('type', type);
  var pathParts = window.location.pathname.split('/');
  var slugIdx = pathParts.indexOf('c') + 1;
  var slug = pathParts[slugIdx];

  fetch('/c/' + slug + '/dashboard/api/volume-breakdown/?' + params.toString())
    .then(function(r) { return r.json(); })
    .then(function(data) {
      _volCache = data;
      // Populate company dropdown
      if (companyEl && data.companies && data.companies.length > 1) {
        data.companies.forEach(function(c) {
          var opt = document.createElement('option');
          opt.value = c;
          opt.textContent = c;
          companyEl.appendChild(opt);
        });
      }
      renderVolumeModal();
    })
    .catch(function() {
      content.innerHTML = '<p style="color:var(--danger);font-size:.85rem;text-align:center;padding:var(--sp-4);">' + gettext('Failed to load breakdown data.') + '</p>';
    });
}

function closeVolumeModal() {
  var modal = document.getElementById('volumeModal');
  if (modal) modal.classList.remove('open');
  document.body.style.overflow = '';
  _volCache = null;
}

function filterVolumeModal() {
  renderVolumeModal();
}

function _fmtVol(val, unit) {
  if (val >= 1000000) return (val / 1000000).toFixed(1) + 'M ' + unit;
  if (val >= 1000) return (val / 1000).toFixed(1) + 'K ' + unit;
  return val.toFixed(1) + ' ' + unit;
}

function renderVolumeModal() {
  var data = _volCache;
  if (!data) return;
  var content = document.getElementById('volModalContent');
  var searchVal = (document.getElementById('volSearch').value || '').toLowerCase();
  var companyVal = document.getElementById('volCompanyFilter').value;
  var unit = data.unit;

  var h = '';
  var filteredGroups = data.groups;
  if (companyVal) {
    filteredGroups = filteredGroups.filter(function(g) { return g.company === companyVal; });
  }

  if (!filteredGroups.length) {
    content.innerHTML = '<p style="color:var(--ink-3);font-size:.82rem;text-align:center;padding:var(--sp-4);">' + gettext('No data found.') + '</p>';
    return;
  }

  // Total header
  h += '<div style="padding:.5rem .2rem .7rem;font-size:.72rem;color:var(--ink-3);border-bottom:1px solid var(--edge-0);">';
  h += gettext('Total:') + ' <strong style="color:var(--ink-0);font-size:.85rem;">' + _fmtVol(data.total, unit) + '</strong></div>';

  filteredGroups.forEach(function(group) {
    var companyHasMatch = false;
    var catsHtml = '';

    group.categories.forEach(function(cat) {
      var products = cat.products;
      if (searchVal) {
        products = products.filter(function(p) { return p.name.toLowerCase().indexOf(searchVal) >= 0; });
      }
      if (!products.length) return;
      companyHasMatch = true;
      var catTotal = 0;
      products.forEach(function(p) { catTotal += p.converted; });

      var catId = 'vc-' + esc(group.company + '-' + cat.name).replace(/[^a-zA-Z0-9]/g, '_');
      catsHtml += '<div class="vol-cat" style="margin-left:.6rem;">';
      catsHtml += '<div class="vol-cat-hd" onclick="toggleVolCat(this)" style="display:flex;align-items:center;justify-content:space-between;padding:.35rem 0;cursor:pointer;font-size:.72rem;font-weight:500;border-bottom:1px solid var(--edge-0,rgba(0,0,0,.06));">';
      catsHtml += '<span><svg width="8" height="8" viewBox="0 0 12 12" fill="none" stroke="currentColor" stroke-width="2" style="margin-right:.3rem;transition:transform .15s;"><polyline points="4 2 8 6 4 10"/></svg>' + esc(cat.name) + ' <span style="color:var(--ink-3);font-weight:400;">(' + products.length + ')</span></span>';
      catsHtml += '<span style="font-family:var(--font-mono,monospace);color:var(--ink-2);">' + _fmtVol(catTotal, unit) + '</span>';
      catsHtml += '</div>';
      catsHtml += '<div class="vol-cat-body" style="display:none;">';
      products.forEach(function(p) {
        catsHtml += '<div style="display:flex;justify-content:space-between;align-items:center;padding:.3rem .4rem;font-size:.68rem;border-bottom:1px solid var(--edge-0,rgba(0,0,0,.04));">';
        catsHtml += '<span style="flex:1;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;">' + esc(p.name) + ' <span style="color:var(--ink-3);font-size:.6rem;">(' + esc(p.unit_desc) + ')</span></span>';
        catsHtml += '<span style="display:flex;gap:.6rem;flex-shrink:0;margin-left:.5rem;">';
        catsHtml += '<span style="color:var(--ink-2);font-size:.64rem;">' + p.qty.toLocaleString() + ' ' + gettext('units') + '</span>';
        catsHtml += '<span style="font-family:var(--font-mono,monospace);font-weight:600;min-width:4.5rem;text-align:right;">' + p.converted.toFixed(1) + ' ' + unit + '</span>';
        catsHtml += '</span></div>';
      });
      catsHtml += '</div></div>';
    });

    if (!companyHasMatch) return;

    // Company header
    h += '<div class="vol-company" style="margin-top:.5rem;">';
    h += '<div style="display:flex;align-items:center;justify-content:space-between;padding:.45rem .2rem;font-size:.78rem;font-weight:600;border-bottom:1px solid var(--edge-0);background:var(--bg-2,rgba(0,0,0,.03));border-radius:var(--r1,6px);padding:.45rem .6rem;">';
    h += '<span>' + esc(group.company) + '</span>';
    h += '<span style="font-family:var(--font-mono,monospace);color:var(--brand);">' + _fmtVol(group.total, unit) + '</span>';
    h += '</div>';
    h += catsHtml;
    h += '</div>';
  });

  if (!h || h.indexOf('vol-company') < 0) {
    h = '<p style="color:var(--ink-3);font-size:.82rem;text-align:center;padding:var(--sp-4);">' + gettext('No matching products.') + '</p>';
  }

  content.innerHTML = h;
}

function toggleVolCat(el) {
  var body = el.nextElementSibling;
  if (!body) return;
  var arrow = el.querySelector('svg');
  if (body.style.display === 'none') {
    body.style.display = 'block';
    if (arrow) arrow.style.transform = 'rotate(90deg)';
  } else {
    body.style.display = 'none';
    if (arrow) arrow.style.transform = '';
  }
}
