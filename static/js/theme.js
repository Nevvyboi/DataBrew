// ==========================================================
//   THEME — Shared across all DataBrew pages
//   Accent presets + favicon + settings panel
// ==========================================================

// ===== DYNAMIC FAVICON =====
var _faviconColors = {blue:'#3b82f6',emerald:'#10b981',violet:'#8b5cf6',rose:'#f43f5e'};
function updateFavicon() {
  var accent = document.documentElement.getAttribute('data-accent');
  var brand = _faviconColors[accent] || '#e8740c';
  var s = 32, c = document.createElement('canvas');
  c.width = s; c.height = s;
  var x = c.getContext('2d');
  /* rounded-rect bg */
  x.fillStyle = brand;
  x.beginPath();
  x.moveTo(8,0); x.lineTo(24,0); x.quadraticCurveTo(32,0,32,8);
  x.lineTo(32,24); x.quadraticCurveTo(32,32,24,32);
  x.lineTo(8,32); x.quadraticCurveTo(0,32,0,24);
  x.lineTo(0,8); x.quadraticCurveTo(0,0,8,0);
  x.fill();
  /* cup icon */
  x.strokeStyle = '#fff'; x.lineWidth = 2; x.lineCap = 'round'; x.lineJoin = 'round';
  x.beginPath(); x.arc(23,16,3.2,-1.2,1.2); x.stroke();
  x.beginPath(); x.moveTo(7,12); x.lineTo(21,12); x.lineTo(21,22);
  x.quadraticCurveTo(21,26,17,26); x.lineTo(11,26);
  x.quadraticCurveTo(7,26,7,22); x.closePath(); x.stroke();
  x.beginPath(); x.moveTo(10,6); x.lineTo(10,9); x.moveTo(14,6);
  x.lineTo(14,9); x.moveTo(18,6); x.lineTo(18,9); x.stroke();
  /* apply to tab */
  var old = document.getElementById('dynFavicon');
  if (old) old.parentNode.removeChild(old);
  var link = document.createElement('link');
  link.id = 'dynFavicon'; link.rel = 'icon'; link.type = 'image/png';
  link.href = c.toDataURL('image/png');
  document.head.appendChild(link);
}
// Run on load
updateFavicon();

// ===== SETTINGS PANEL =====
function toggleSettings() {
  var t = document.getElementById('settingsTrigger');
  var p = document.getElementById('settingsPanel');
  if (!t || !p) return;
  var o = p.classList.contains('open');
  t.classList.toggle('open', !o);
  p.classList.toggle('open', !o);
}

// Close settings when clicking outside
document.addEventListener('click', function(e) {
  var t = document.getElementById('settingsTrigger');
  var p = document.getElementById('settingsPanel');
  if (t && p && !t.contains(e.target) && !p.contains(e.target)) {
    t.classList.remove('open');
    p.classList.remove('open');
  }
});

// ===== ACCENT PRESETS =====
function setAccent(accent) {
  document.documentElement.setAttribute('data-accent', accent === 'orange' ? '' : accent);
  if (accent === 'orange') document.documentElement.removeAttribute('data-accent');
  document.querySelectorAll('.accent-dot').forEach(function(d) {
    d.classList.remove('active');
  });
  var dot = document.querySelector('.accent-dot[data-accent="' + accent + '"]');
  if (dot) dot.classList.add('active');
  savePreference('accent', accent);
  updateFavicon();
}

// Load accent from localStorage ONLY if the server didn't already set one.
// On authenticated pages, data-accent is set via the HTML template from the DB.
// This block is a fallback for unauthenticated pages (login, etc.).
try {
  var _htmlAccent = document.documentElement.getAttribute('data-accent');
  if (!_htmlAccent) {
    var _lsAccent = localStorage.getItem('databrew-accent');
    if (_lsAccent && _lsAccent !== 'orange') {
      document.documentElement.setAttribute('data-accent', _lsAccent);
      updateFavicon();
    }
  }
} catch(e) {}

// ===== PREFERENCE PERSISTENCE =====
function savePreference(key, value) {
  // Always cache in localStorage (fast, offline-safe)
  try { localStorage.setItem('databrew-' + key, value); } catch(e) {}

  // Persist to DB via API (authoritative source)
  fetch('/api/preferences/', {
    method: 'PATCH',
    headers: {
      'Content-Type': 'application/json',
      'X-CSRFToken': getCookie('__db_csrf') || getCookie('csrftoken'),
    },
    body: JSON.stringify({ [key]: value }),
  }).then(function(r) {
    // Ignore non-JSON responses (e.g. redirects during forced password change)
    if (!r.ok || !r.headers.get('content-type')?.includes('json')) return;
    return r.json();
  }).catch(function() {}); // Silent fail — localStorage still has it
}

function getCookie(name) {
  var v = document.cookie.match('(^|;)\\s*' + name + '\\s*=\\s*([^;]+)');
  return v ? v.pop() : '';
}

// ===== ESCAPE KEY =====
document.addEventListener('keydown', function(e) {
  if (e.key === 'Escape') {
    var t = document.getElementById('settingsTrigger');
    var p = document.getElementById('settingsPanel');
    if (t) t.classList.remove('open');
    if (p) p.classList.remove('open');
  }
});
