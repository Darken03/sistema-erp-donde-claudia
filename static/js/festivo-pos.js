/* Lluvia festiva del POS: usa el emoji del tema vigente (core.temas).
   Se activa solo cuando html tiene data-festivo; sin audio. */
(function(){
  var KEY = 'bizm_festivo_fx';
  function enabled(){
    try { return localStorage.getItem(KEY) !== 'off'; } catch(e){ return true; }
  }
  function setEnabled(v){
    try { localStorage.setItem(KEY, v ? 'on' : 'off'); } catch(e){}
  }
  function lluvia(){
    if (!enabled()) return;
    try {
      var shell = document.getElementById('posShell');
      var emoji = document.documentElement.dataset.festivoEmoji || '✨';
      if (!shell) return;
      var simbolos = [emoji, '✨', emoji, '🎉', emoji];
      for (var i = 0; i < 14; i++){
        (function(i){
          var s = document.createElement('span');
          s.className = 'nav-flake';
          s.textContent = simbolos[i % simbolos.length];
          s.style.left = (3 + Math.random() * 94) + '%';
          s.style.animationDelay = (Math.random() * .7) + 's';
          s.style.fontSize = (14 + Math.random() * 18) + 'px';
          shell.appendChild(s);
          setTimeout(function(){ s.remove(); }, 4200);
        })(i);
      }
    } catch(e){}
  }
  window.festivoCelebrate = lluvia;
  document.addEventListener('DOMContentLoaded', function(){
    var modal = document.getElementById('ticketModal');
    if (modal){ modal.addEventListener('shown.bs.modal', lluvia); }
    var gar = document.querySelector('.festivo-garland');
    if (gar){
      gar.style.cursor = 'pointer';
      gar.title = 'Clic para activar/silenciar la animación';
      var paint = function(){ gar.style.opacity = enabled() ? '1' : '.35'; };
      gar.addEventListener('click', function(){ setEnabled(!enabled()); paint(); });
      paint();
    }
  });
})();
