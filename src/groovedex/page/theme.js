// Basecoat goes dark by a class: follow the computer's setting, until the person chooses the other theme with the button.
{
  const dark = matchMedia('(prefers-color-scheme: dark)'), root = document.documentElement.classList;
  let chosen = null;
  try { chosen = localStorage.getItem('theme'); } catch { /* The browser keeps nothing: the choice lasts until a reload. */ }
  const set = () => root.toggle('dark', chosen ? chosen === 'dark' : dark.matches);
  dark.addEventListener('change', set);
  document.addEventListener('click', event => {
    if (!event.target.closest('#theme')) return;
    const next = root.contains('dark') ? 'light' : 'dark';
    chosen = next === (dark.matches ? 'dark' : 'light') ? null : next;  // The computer's own theme: follow it again.
    set();
    try { if (chosen) localStorage.setItem('theme', chosen); else localStorage.removeItem('theme'); } catch { /* As above. */ }
  });
  set();
}
