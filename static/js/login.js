// ==========================================================
//   LOGIN PAGE -> Password toggle, form switching, carousel
// ==========================================================

// ===== PASSWORD TOGGLE =====
function togglePassword() {
  var pw = document.getElementById('password');
  var eyeShow = document.getElementById('eyeShow');
  var eyeHide = document.getElementById('eyeHide');
  if (pw.type === 'password') {
    pw.type = 'text';
    eyeShow.style.display = 'none';
    eyeHide.style.display = 'block';
  } else {
    pw.type = 'password';
    eyeShow.style.display = 'block';
    eyeHide.style.display = 'none';
  }
}

// ===== FORM SWITCHING =====
function showLogin() {
  document.getElementById('loginForm').style.display = 'block';
  document.getElementById('forgotForm').style.display = 'none';
  document.getElementById('successCard').style.display = 'none';
}

function showForgot() {
  document.getElementById('loginForm').style.display = 'none';
  document.getElementById('forgotForm').style.display = 'block';
  document.getElementById('successCard').style.display = 'none';
}

// ===== LOGIN HANDLER =====
document.getElementById('loginForm').addEventListener('submit', function(e) {
  var btn = document.getElementById('submitBtn');
  btn.classList.add('loading');
});

// ===== ERROR TOAST =====
function showError() {
  var toast = document.getElementById('errorToast');
  toast.classList.add('show');
  setTimeout(function() { toast.classList.remove('show'); }, 4000);
}

// ===== CAROUSEL SLIDESHOW =====
var slideIdx = 0;
var slideTimer = null;
var SLIDE_INTERVAL = 6000;
var totalSlides = 4;

function goSlide(n) {
  slideIdx = n;
  var track = document.getElementById('carouselTrack');
  if (track) track.style.transform = 'translateX(-' + n * 100 + '%)';
  document.querySelectorAll('.carousel-dot').forEach(function(d, i) {
    d.classList.toggle('on', i === n);
  });
  resetTimer();
}

function nextSlide() {
  goSlide((slideIdx + 1) % totalSlides);
}

function resetTimer() {
  clearInterval(slideTimer);
  slideTimer = setInterval(nextSlide, SLIDE_INTERVAL);
}

// Touch/drag support
(function() {
  var el = document.getElementById('carousel');
  if (!el) return;
  var startX = 0, dragging = false;
  el.addEventListener('pointerdown', function(e) { startX = e.clientX; dragging = true; });
  el.addEventListener('pointerup', function(e) {
    if (!dragging) return;
    dragging = false;
    var diff = e.clientX - startX;
    if (Math.abs(diff) > 50) {
      if (diff < 0) goSlide(Math.min(slideIdx + 1, totalSlides - 1));
      else goSlide(Math.max(slideIdx - 1, 0));
    }
  });
  el.addEventListener('pointerleave', function() { dragging = false; });
  el.style.touchAction = 'pan-y';
})();

// Start auto-advance
resetTimer();

// Clean up timer on page unload
window.addEventListener('pagehide', function() { clearInterval(slideTimer); });