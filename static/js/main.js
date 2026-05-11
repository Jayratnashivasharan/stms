/* Smart Tree Management System — main.js */

// ── Sidebar toggle ──
const sidebar = document.getElementById('sidebar');
const sidebarToggle = document.getElementById('sidebarToggle');

if (sidebarToggle) {
  sidebarToggle.addEventListener('click', () => {
    if (window.innerWidth <= 992) {
      sidebar.classList.toggle('mobile-open');
    } else {
      sidebar.classList.toggle('collapsed');
      localStorage.setItem('sb-col', sidebar.classList.contains('collapsed'));
    }
  });
}

window.addEventListener('DOMContentLoaded', () => {
  if (localStorage.getItem('sb-col') === 'true' && window.innerWidth > 992) {
    sidebar?.classList.add('collapsed');
  }
});

document.addEventListener('click', e => {
  if (window.innerWidth <= 992 && sidebar?.classList.contains('mobile-open') &&
      !sidebar.contains(e.target) && !sidebarToggle?.contains(e.target)) {
    sidebar.classList.remove('mobile-open');
  }
});

// ── Theme toggle ──
const themeToggle = document.getElementById('themeToggle');
const themeIcon   = document.getElementById('themeIcon');
const html        = document.documentElement;
const saved       = localStorage.getItem('stms-theme') || 'dark';
html.setAttribute('data-theme', saved);
updateIcon(saved);

if (themeToggle) {
  themeToggle.addEventListener('click', () => {
    const next = html.getAttribute('data-theme') === 'dark' ? 'light' : 'dark';
    html.setAttribute('data-theme', next);
    localStorage.setItem('stms-theme', next);
    updateIcon(next);
  });
}
function updateIcon(t) {
  if (themeIcon) themeIcon.className = t === 'dark' ? 'bi bi-sun-fill' : 'bi bi-moon-fill';
}

// ── Toast notifications ──
function dismissToast(id) {
  const el = document.getElementById(id);
  if (!el) return;
  el.style.opacity = '0'; el.style.transform = 'translateX(120%)';
  el.style.transition = 'all 0.3s ease';
  setTimeout(() => el.remove(), 300);
}

function showToast(msg, type = 'info') {
  let c = document.getElementById('flashContainer');
  if (!c) { c = document.createElement('div'); c.id = 'flashContainer'; c.className = 'flash-container'; document.body.appendChild(c); }
  const icons = { success:'check-circle-fill', danger:'x-circle-fill', warning:'exclamation-triangle-fill', info:'info-circle-fill' };
  const id = 'dt-' + Date.now();
  const el = document.createElement('div');
  el.id = id; el.className = `toast-notification toast-${type}`;
  el.innerHTML = `<span class="toast-icon"><i class="bi bi-${icons[type]||'info-circle-fill'}"></i></span><span>${msg}</span><button class="toast-close" onclick="dismissToast('${id}')">&times;</button>`;
  c.appendChild(el);
  setTimeout(() => dismissToast(id), 5000);
}

// Auto-dismiss server-flashed toasts
document.querySelectorAll('.toast-notification').forEach((el, i) => {
  setTimeout(() => dismissToast(el.id), 5000 + i * 500);
});

// ── Loading overlay ──
function showLoading() { document.getElementById('loadingOverlay')?.classList.add('active'); }
function hideLoading() { document.getElementById('loadingOverlay')?.classList.remove('active'); }
window.addEventListener('load', hideLoading);

// ── Chart.js defaults ──
if (typeof Chart !== 'undefined') {
  Chart.defaults.color = '#a8a8b3';
  Chart.defaults.borderColor = 'rgba(255,255,255,0.05)';
  Chart.defaults.font.family = "'DM Sans', sans-serif";
}
