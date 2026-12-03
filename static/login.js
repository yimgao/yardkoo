(() => {
'use strict';
// Password visibility toggle. Purely presentational: no auth, CSRF or
// form-field behaviour is touched.
const toggle = document.getElementById('password-toggle');
if (!toggle) return;
const input = document.getElementById('password');
toggle.addEventListener('click', () => {
  const show = input.type === 'password';
  input.type = show ? 'text' : 'password';
  toggle.textContent = show ? 'Hide' : 'Show';
  toggle.setAttribute('aria-label', show ? 'Hide password' : 'Show password');
  toggle.setAttribute('aria-pressed', String(show));
});
})();
