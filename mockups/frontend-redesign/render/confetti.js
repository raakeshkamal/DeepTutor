/* Confetti, ported from web/components/space/learning/LevelUpCelebration.tsx
 * so the render celebrates exactly like the product does: three cannons from
 * the bottom edge, tumbling paper with flutter and split drag, 3.2s run. */
(function () {
  var COLORS = ["#FF4D6D", "#FF8A3D", "#FFC53D", "#3DD68C", "#38BDF8", "#7C7CFF", "#F472B6"];
  var DURATION = 3200;
  var TAIL_FADE = 550;
  var BASE_FRAME_MS = 1000 / 60;
  var GRAVITY = 0.42;
  var DRAG_X = 0.968;
  var DRAG_Y = 0.995;
  var TERMINAL_VY = 9;

  function makeParticle(cannon) {
    var nearField = Math.random() < 0.18;
    var speed = nearField ? 6 + Math.random() * 7 : 17 + Math.sqrt(Math.random()) * 17;
    var angle = -Math.PI / 2 + cannon.aim + (Math.random() - 0.5) * cannon.spread;
    var roll = Math.random();
    var shape = roll < 0.66 ? "paper" : roll < 0.88 ? "sequin" : "streamer";
    var w = shape === "streamer" ? 3 + Math.random() * 2 : 7 + Math.random() * 5;
    var h = shape === "streamer" ? 14 + Math.random() * 10 : shape === "sequin" ? w : w * (0.5 + Math.random() * 0.35);
    return {
      x: cannon.x + (Math.random() - 0.5) * 26,
      y: cannon.y + (Math.random() - 0.5) * 14,
      vx: Math.cos(angle) * speed,
      vy: Math.sin(angle) * speed,
      w: w, h: h,
      color: COLORS[Math.floor(Math.random() * COLORS.length)],
      shape: shape,
      tilt: Math.random() * Math.PI * 2,
      tiltSpin: (Math.random() - 0.5) * 0.24,
      flip: Math.random() * Math.PI * 2,
      flipSpeed: (shape === "sequin" ? 0.18 : 0.09) * (0.6 + Math.random() * 0.9),
      wobble: Math.random() * Math.PI * 2,
      wobbleSpeed: 0.04 + Math.random() * 0.05,
      wobbleStrength: 0.35 + Math.random() * 0.9,
      life: 1,
      decay: (nearField ? 0.0026 : 0.0034) + Math.random() * 0.0028
    };
  }

  window.fireConfetti = function fireConfetti() {
    if (matchMedia("(prefers-reduced-motion: reduce)").matches) return;
    var canvas = document.createElement("canvas");
    canvas.style.cssText = "position:fixed;inset:0;width:100%;height:100%;pointer-events:none;z-index:999";
    document.body.appendChild(canvas);
    var ctx = canvas.getContext("2d");
    var width = window.innerWidth, height = window.innerHeight;
    var dpr = Math.min(window.devicePixelRatio || 1, 2);
    canvas.width = width * dpr;
    canvas.height = height * dpr;
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);

    var cannons = [
      { x: width * 0.14, y: height * 0.88, aim: 0.42, spread: 0.72, count: 62, delay: 0 },
      { x: width * 0.86, y: height * 0.88, aim: -0.42, spread: 0.72, count: 62, delay: 110 },
      { x: width * 0.5, y: height * 0.94, aim: 0, spread: 1.0, count: 56, delay: 260 }
    ];
    var particles = [], fired = cannons.map(function () { return false; });
    var last = performance.now(), start = last;

    function tick(now) {
      var elapsed = now - start;
      var step = Math.min((now - last) / BASE_FRAME_MS, 3);
      last = now;

      cannons.forEach(function (c, i) {
        if (!fired[i] && elapsed >= c.delay) {
          fired[i] = true;
          for (var n = 0; n < c.count; n++) particles.push(makeParticle(c));
        }
      });

      ctx.clearRect(0, 0, width, height);
      var tailStart = DURATION - TAIL_FADE;
      var tailFade = elapsed > tailStart ? Math.max(0, 1 - (elapsed - tailStart) / TAIL_FADE) : 1;

      for (var i = particles.length - 1; i >= 0; i--) {
        var p = particles[i];
        p.vx *= Math.pow(DRAG_X, step);
        p.vy *= Math.pow(DRAG_Y, step);
        p.vy += GRAVITY * step;
        if (p.vy > TERMINAL_VY) p.vy = TERMINAL_VY;
        p.wobble += p.wobbleSpeed * step;
        var settled = Math.max(0, 1 - Math.abs(p.vx) / 6);
        p.x += (p.vx + Math.cos(p.wobble) * p.wobbleStrength * settled) * step;
        p.y += p.vy * step;
        p.tilt += p.tiltSpin * step;
        p.flip += p.flipSpeed * step;
        p.life -= p.decay * step;
        if (p.life <= 0 || p.y - 40 > height) { particles.splice(i, 1); continue; }
        if (p.x < -60 || p.x > width + 60) continue;
        var alpha = Math.min(1, p.life * 2.2);
        var squash = Math.cos(p.flip);
        var facing = squash < 0 ? 0.76 : 1;
        ctx.save();
        ctx.globalAlpha = alpha * facing * tailFade;
        ctx.translate(p.x, p.y);
        ctx.rotate(p.tilt);
        ctx.scale(1, squash);
        ctx.fillStyle = p.color;
        if (p.shape === "sequin") {
          ctx.beginPath();
          ctx.arc(0, 0, p.w / 2, 0, Math.PI * 2);
          ctx.fill();
        } else {
          ctx.fillRect(-p.w / 2, -p.h / 2, p.w, p.h);
        }
        ctx.restore();
      }

      if (elapsed < DURATION && (particles.length > 0 || elapsed < 400)) {
        requestAnimationFrame(tick);
      } else {
        canvas.remove();
      }
    }
    requestAnimationFrame(tick);
  };

  // Fire once when the first cleared gate scrolls into view; click to replay.
  var cleared = document.querySelectorAll('[data-celebrate]');
  var seen = false;
  if (cleared.length) {
    var io = new IntersectionObserver(function (entries) {
      entries.forEach(function (e) {
        if (e.isIntersecting && !seen) { seen = true; window.fireConfetti(); }
      });
    }, { threshold: 0.9 });
    io.observe(cleared[0]);
  }
  document.addEventListener("click", function (e) {
    var el = e.target.closest("[data-celebrate]");
    if (el) window.fireConfetti();
  });
})();
