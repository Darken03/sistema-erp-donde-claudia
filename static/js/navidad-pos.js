/* Navidad POS: nieve + lluvia de emojis al mostrar el ticket.
   Sin audio (para no molestar en la tienda). Se dispara en ventas online
   y offline. Clic en la guirnalda activa/silencia la nieve. */
(function(){
  var KEY = 'bizm_nav_snow';
  function enabled(){
    try { return localStorage.getItem(KEY) !== 'off'; } catch(e){ return true; }
  }
  function setEnabled(v){
    try { localStorage.setItem(KEY, v ? 'on' : 'off'); } catch(e){}
  }

  function navRain(){
    if (!enabled()) return;
    try {
      var shell = document.getElementById('posShell');
      if (!shell) return;
      var flakes = ['❄','❅','❆','🎄','⭐','🎁','🔔'];
      for (var i = 0; i < 16; i++){
        (function(i){
          var s = document.createElement('span');
          s.className = 'nav-flake';
          s.textContent = flakes[i % flakes.length];
          s.style.left = (3 + Math.random() * 94) + '%';
          s.style.animationDelay = (Math.random() * .7) + 's';
          s.style.fontSize = (14 + Math.random() * 18) + 'px';
          shell.appendChild(s);
          setTimeout(function(){ s.remove(); }, 4200);
        })(i);
      }
    } catch(e){}
  }

  window.navCelebrate = navRain;

  document.addEventListener('DOMContentLoaded', function(){
    var modal = document.getElementById('ticketModal');
    if (modal){ modal.addEventListener('shown.bs.modal', navRain); }
    var gar = document.querySelector('.nav-garland');
    if (gar){
      gar.style.cursor = 'pointer';
      gar.title = 'Clic para activar/silenciar la nieve';
      var paint = function(){ gar.style.opacity = enabled() ? '1' : '.35'; };
      gar.addEventListener('click', function(){ setEnabled(!enabled()); paint(); });
      paint();
    }
  });
})();
