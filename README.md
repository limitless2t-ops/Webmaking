# Attar de Astana — 3D Parallax Experience

A luxury, single-page marketing site for the fragrance house **Attar de Astana**
(*The ancient art of attar-making, est. 1973 — Assam → Dubai*), built with
**vanilla HTML, CSS and JavaScript** — no frameworks, no build step.

## ✨ Features

- **3D perfume bottles** rendered entirely in CSS (glass, liquid, label, cap,
  reflection) with per-scent color palettes — no external image dependencies.
- **Multi-layer parallax** hero (glow orbs, mist, floating bottle) driven by scroll.
- **Horizontal scroll showcase** — the Signature Edit pins and scrolls sideways
  as you scroll down (falls back to a vertical stack on mobile).
- **Scroll-reveal** animations with staggered timing (IntersectionObserver).
- **3D tilt** on bottles & cards, **magnetic** buttons, **glow-follow** hover.
- **Custom cursor**, **scroll progress bar**, animated **gold particle field**.
- **Count-up** heritage stats, animated marquee, elegant **preloader**.
- Fully **responsive** and respects **`prefers-reduced-motion`**.

## 📁 Structure

```
index.html        # markup & content
css/styles.css    # design system, 3D bottles, layout, animations
js/main.js        # parallax, scroll sync, tilt, particles, reveals
```

## 🚀 Run locally

It's a static site — just open `index.html`, or serve it:

```bash
python3 -m http.server 8000
# then visit http://localhost:8000
```

## 🎨 Content & brand

Brand story, collections (Organica, Oud & Mountain, Gourmand, Wadi), product
names, fragrance notes and prices are sourced from
[attardeastana.com](https://attardeastana.com). Because the live site blocks
automated image access, all product visuals are recreated as bespoke CSS art so
the experience is self-contained and never shows broken images.
