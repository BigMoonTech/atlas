// Applied before first paint so a remembered theme never flashes the other one.
// Dark is the default; the system preference is followed until the owner picks.
(function () {
  var choice = null;
  try { choice = window.localStorage.getItem('factory-theme'); } catch (e) { /* storage blocked */ }
  if (choice === 'light' || choice === 'dark') document.documentElement.dataset.theme = choice;
}());
