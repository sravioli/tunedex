// Basecoat goes dark by a class: follow the computer's setting.
{ const dark = matchMedia('(prefers-color-scheme: dark)'), set = () => document.documentElement.classList.toggle('dark', dark.matches); dark.addEventListener('change', set); set(); }
