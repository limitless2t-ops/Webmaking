/* ============================================================
   ATTAR de ASTANA — Interactions & Animations
   ============================================================ */
(() => {
  'use strict';
  const reduceMotion = window.matchMedia('(prefers-reduced-motion: reduce)').matches;
  const lerp = (a, b, t) => a + (b - a) * t;
  const clamp = (v, min, max) => Math.min(Math.max(v, min), max);

  document.body.classList.add('loading');

  /* ---------- Preloader ---------- */
  window.addEventListener('load', () => {
    setTimeout(() => {
      const pl = document.getElementById('preloader');
      pl.classList.add('done');
      document.body.classList.remove('loading');
      document.body.classList.add('is-loaded');
    }, reduceMotion ? 0 : 1700);
  });

  /* ---------- Custom cursor ---------- */
  const cursor = document.getElementById('cursor');
  const dot = document.getElementById('cursorDot');
  if (cursor && window.matchMedia('(hover:hover)').matches) {
    let cx = innerWidth / 2, cy = innerHeight / 2, tx = cx, ty = cy;
    addEventListener('mousemove', e => { tx = e.clientX; ty = e.clientY;
      dot.style.transform = `translate(${tx}px,${ty}px) translate(-50%,-50%)`; });
    const ring = () => {
      cx = lerp(cx, tx, 0.18); cy = lerp(cy, ty, 0.18);
      cursor.style.transform = `translate(${cx}px,${cy}px) translate(-50%,-50%)`;
      requestAnimationFrame(ring);
    };
    ring();
    document.querySelectorAll('a,button,[data-tilt],[data-magnetic],.coll-card').forEach(el => {
      el.addEventListener('mouseenter', () => cursor.classList.add('is-hover'));
      el.addEventListener('mouseleave', () => cursor.classList.remove('is-hover'));
    });
  }

  /* ---------- Nav ---------- */
  const nav = document.getElementById('nav');
  const toggle = document.getElementById('navToggle');
  const links = document.getElementById('navLinks');
  toggle.addEventListener('click', () => {
    toggle.classList.toggle('open');
    links.classList.toggle('open');
  });
  links.querySelectorAll('a').forEach(a => a.addEventListener('click', () => {
    toggle.classList.remove('open'); links.classList.remove('open');
  }));

  /* ---------- Smooth anchor scroll ---------- */
  document.querySelectorAll('a[href^="#"]').forEach(a => {
    a.addEventListener('click', e => {
      const id = a.getAttribute('href');
      if (id.length < 2) return;
      const target = document.querySelector(id);
      if (!target) return;
      e.preventDefault();
      target.scrollIntoView({ behavior: reduceMotion ? 'auto' : 'smooth' });
    });
  });

  /* ---------- Scroll progress + nav state + parallax ---------- */
  const progress = document.getElementById('scrollProgress');
  const parallaxEls = [...document.querySelectorAll('[data-parallax]')];
  const heroContent = document.getElementById('heroContent');
  const heroBottle = document.getElementById('heroBottle');

  let scrollY = window.scrollY, raf = false;
  const onScroll = () => {
    scrollY = window.scrollY;
    if (!raf) { raf = true; requestAnimationFrame(render); }
  };
  const render = () => {
    raf = false;
    const docH = document.documentElement.scrollHeight - innerHeight;
    progress.style.width = (scrollY / docH * 100) + '%';
    nav.classList.toggle('scrolled', scrollY > 60);

    if (!reduceMotion) {
      // layered parallax
      parallaxEls.forEach(el => {
        const speed = parseFloat(el.dataset.speed) || 0.3;
        el.style.transform = `translate3d(0, ${scrollY * speed}px, 0)`;
      });
      // hero fade + drift on scroll
      if (scrollY < innerHeight) {
        const p = scrollY / innerHeight;
        heroContent.style.opacity = 1 - p * 1.4;
        heroContent.style.transform = `translateY(${p * 60}px)`;
        if (heroBottle) heroBottle.style.opacity = 1 - p * 1.2;
      }
    }
    updateShowcase();
  };
  addEventListener('scroll', onScroll, { passive: true });
  addEventListener('resize', render);

  /* ---------- Horizontal showcase scroll ---------- */
  const showTrack = document.getElementById('showcaseTrack');
  const showRail = document.getElementById('showcaseRail');
  function updateShowcase() {
    if (!showTrack || !showRail || innerWidth <= 720) { if (showRail) showRail.style.transform = ''; return; }
    const rect = showTrack.getBoundingClientRect();
    const total = showTrack.offsetHeight - innerHeight;
    const progressed = clamp(-rect.top / total, 0, 1);
    const distance = showRail.scrollWidth - innerWidth;
    showRail.style.transform = `translate3d(${-progressed * distance}px,0,0)`;
  }

  /* ---------- Reveal on scroll ---------- */
  const io = new IntersectionObserver((entries) => {
    entries.forEach((en, i) => {
      if (en.isIntersecting) {
        en.target.style.transitionDelay = (en.target.dataset.delay || (i % 4) * 0.08) + 's';
        en.target.classList.add('in');
        io.unobserve(en.target);
      }
    });
  }, { threshold: 0.16, rootMargin: '0px 0px -8% 0px' });
  document.querySelectorAll('.reveal').forEach(el => io.observe(el));

  /* ---------- Count-up stats ---------- */
  const counters = document.querySelectorAll('[data-count]');
  const cio = new IntersectionObserver((entries) => {
    entries.forEach(en => {
      if (!en.isIntersecting) return;
      const el = en.target, end = +el.dataset.count;
      let cur = 0; const step = Math.max(1, Math.round(end / 45));
      const tick = () => {
        cur = Math.min(end, cur + step);
        el.textContent = cur + (end >= 100 ? '' : '+');
        if (cur < end) requestAnimationFrame(tick);
        else el.textContent = end + (end === 100 ? '' : '+');
      };
      tick(); cio.unobserve(el);
    });
  }, { threshold: 0.6 });
  counters.forEach(c => cio.observe(c));

  /* ---------- 3D tilt ---------- */
  if (!reduceMotion && window.matchMedia('(hover:hover)').matches) {
    document.querySelectorAll('[data-tilt]').forEach(el => {
      let r = false;
      const move = e => {
        if (r) return; r = true;
        requestAnimationFrame(() => {
          r = false;
          const b = el.getBoundingClientRect();
          const px = (e.clientX - b.left) / b.width - 0.5;
          const py = (e.clientY - b.top) / b.height - 0.5;
          el.style.transform = `perspective(1000px) rotateY(${px * 16}deg) rotateX(${-py * 16}deg) translateZ(10px)`;
        });
      };
      el.addEventListener('mousemove', move);
      el.addEventListener('mouseleave', () => { el.style.transform = ''; });
    });
  }

  /* ---------- Glow follow ---------- */
  document.querySelectorAll('[data-glow]').forEach(el => {
    el.addEventListener('mousemove', e => {
      const b = el.getBoundingClientRect();
      el.style.setProperty('--mx', (e.clientX - b.left) + 'px');
      el.style.setProperty('--my', (e.clientY - b.top) + 'px');
    });
  });

  /* ---------- Magnetic buttons ---------- */
  if (!reduceMotion && window.matchMedia('(hover:hover)').matches) {
    document.querySelectorAll('[data-magnetic]').forEach(el => {
      el.addEventListener('mousemove', e => {
        const b = el.getBoundingClientRect();
        const x = e.clientX - b.left - b.width / 2;
        const y = e.clientY - b.top - b.height / 2;
        el.style.transform = `translate(${x * 0.3}px, ${y * 0.4}px)`;
      });
      el.addEventListener('mouseleave', () => { el.style.transform = ''; });
    });
  }

  /* ---------- Particle field ---------- */
  const canvas = document.getElementById('particles');
  if (canvas && !reduceMotion) {
    const ctx = canvas.getContext('2d');
    let w, h, parts = [];
    const resize = () => {
      w = canvas.width = innerWidth; h = canvas.height = innerHeight;
      const count = Math.min(70, Math.floor(w / 22));
      parts = Array.from({ length: count }, () => ({
        x: Math.random() * w, y: Math.random() * h,
        r: Math.random() * 1.8 + 0.4,
        vx: (Math.random() - 0.5) * 0.25,
        vy: -Math.random() * 0.4 - 0.1,
        a: Math.random() * 0.5 + 0.1
      }));
    };
    resize(); addEventListener('resize', resize);
    const draw = () => {
      ctx.clearRect(0, 0, w, h);
      parts.forEach(p => {
        p.x += p.vx; p.y += p.vy;
        if (p.y < -10) { p.y = h + 10; p.x = Math.random() * w; }
        if (p.x < -10) p.x = w + 10; if (p.x > w + 10) p.x = -10;
        ctx.beginPath();
        ctx.arc(p.x, p.y, p.r, 0, Math.PI * 2);
        ctx.fillStyle = `rgba(231,200,122,${p.a})`;
        ctx.shadowBlur = 8; ctx.shadowColor = 'rgba(231,200,122,.6)';
        ctx.fill();
      });
      requestAnimationFrame(draw);
    };
    draw();
  }

  render();
})();
