import { useEffect, useRef } from "react";

interface RainDrop {
  x: number;
  y: number;
  len: number;
  speed: number;
  alpha: number;
  width: number;
  layer: 0 | 1;
}

interface GlassBead {
  x: number;
  y: number;
  r: number;
  alpha: number;
  speed: number;
  driftPhase: number;
  pausedFor: number;
  hue: "sky" | "lilac" | "amber";
}

interface Ripple {
  x: number;
  y: number;
  r: number;
  maxR: number;
  alpha: number;
}

/**
 * Subtle, atmospheric dusk-rain canvas rendered behind Amayadori's frosted panels.
 * Combines two parallax layers of gentle falling rain, slow condensation beads
 * clinging to the "windowpane", and occasional faint ripples near the bottom eaves.
 */
export function RainBackdrop() {
  const canvasRef = useRef<HTMLCanvasElement | null>(null);

  useEffect(() => {
    const canvas = canvasRef.current;
    if (!canvas) return;
    const ctx = canvas.getContext("2d");
    if (!ctx) return;

    const reduceMotion = window.matchMedia("(prefers-reduced-motion: reduce)").matches;

    let width = window.innerWidth;
    let height = window.innerHeight;
    let rafId = 0;
    let lastTs = performance.now();

    const drops: RainDrop[] = [];
    const beads: GlassBead[] = [];
    const ripples: Ripple[] = [];

    function seedScene() {
      drops.length = 0;
      beads.length = 0;
      const dropCount = Math.min(115, Math.max(48, Math.floor((width * height) / 14500)));
      for (let i = 0; i < dropCount; i++) {
        const layer: 0 | 1 = i % 3 === 0 ? 1 : 0;
        drops.push({
          x: Math.random() * (width + 180) - 90,
          y: Math.random() * height,
          len: layer === 1 ? 26 + Math.random() * 28 : 13 + Math.random() * 16,
          speed: layer === 1 ? 390 + Math.random() * 190 : 210 + Math.random() * 120,
          alpha: layer === 1 ? 0.14 + Math.random() * 0.1 : 0.055 + Math.random() * 0.06,
          width: layer === 1 ? 1.15 : 0.75,
          layer
        });
      }

      const beadCount = Math.min(24, Math.max(10, Math.floor(width / 75)));
      const hues: Array<"sky" | "lilac" | "amber"> = ["sky", "sky", "lilac", "amber"];
      for (let i = 0; i < beadCount; i++) {
        beads.push({
          x: Math.random() * width,
          y: Math.random() * height,
          r: 1.5 + Math.random() * 2.7,
          alpha: 0.14 + Math.random() * 0.2,
          speed: 4 + Math.random() * 12,
          driftPhase: Math.random() * Math.PI * 2,
          pausedFor: Math.random() * 3.5,
          hue: hues[i % hues.length]
        });
      }
    }

    function resize() {
      width = window.innerWidth;
      height = window.innerHeight;
      const dpr = Math.min(window.devicePixelRatio || 1, 2);
      canvas!.width = Math.floor(width * dpr);
      canvas!.height = Math.floor(height * dpr);
      canvas!.style.width = `${width}px`;
      canvas!.style.height = `${height}px`;
      ctx!.setTransform(dpr, 0, 0, dpr, 0, 0);
      seedScene();
    }

    const angleX = -0.17; // subtle diagonal slant (~10°)

    function drawStaticOrStep(dt: number) {
      ctx!.clearRect(0, 0, width, height);

      // 1. Falling rain streaks (two parallax layers)
      ctx!.lineCap = "round";
      for (const d of drops) {
        if (!reduceMotion) {
          d.y += d.speed * dt;
          d.x += d.speed * angleX * dt;
          if (d.y - d.len > height) {
            d.y = -d.len - Math.random() * 80;
            d.x = Math.random() * (width + 200) - 60;
          }
          if (d.x < -120) d.x += width + 240;
        }
        const grad = ctx!.createLinearGradient(d.x, d.y, d.x + d.len * angleX, d.y + d.len);
        grad.addColorStop(0, "rgba(155, 206, 255, 0)");
        grad.addColorStop(0.75, `rgba(182, 218, 255, ${d.alpha})`);
        grad.addColorStop(1, `rgba(232, 244, 255, ${d.alpha * 1.25})`);
        ctx!.strokeStyle = grad;
        ctx!.lineWidth = d.width;
        ctx!.beginPath();
        ctx!.moveTo(d.x, d.y);
        ctx!.lineTo(d.x + d.len * angleX, d.y + d.len);
        ctx!.stroke();
      }

      // 2. Soft glass condensation droplets slowly gliding down
      for (const b of beads) {
        if (!reduceMotion) {
          if (b.pausedFor > 0) {
            b.pausedFor -= dt;
          } else {
            b.driftPhase += dt * 0.9;
            b.y += b.speed * dt;
            b.x += Math.sin(b.driftPhase) * 3.2 * dt;
            if (Math.random() < dt * 0.28) b.pausedFor = 0.8 + Math.random() * 2.4;
          }
          if (b.y > height + 20) {
            b.y = -12 - Math.random() * 40;
            b.x = Math.random() * width;
          }
        }

        // Faint wet vertical trail behind moving bead
        const trail = ctx!.createLinearGradient(b.x, b.y - b.r * 9, b.x, b.y);
        trail.addColorStop(0, "rgba(170, 210, 255, 0)");
        trail.addColorStop(1, `rgba(188, 222, 255, ${b.alpha * 0.35})`);
        ctx!.strokeStyle = trail;
        ctx!.lineWidth = Math.max(0.7, b.r * 0.55);
        ctx!.beginPath();
        ctx!.moveTo(b.x, b.y - b.r * 9);
        ctx!.lineTo(b.x, b.y);
        ctx!.stroke();

        // Droplet body + tiny specular glint
        const tint =
          b.hue === "amber"
            ? `rgba(243, 198, 143, ${b.alpha})`
            : b.hue === "lilac"
              ? `rgba(199, 166, 255, ${b.alpha})`
              : `rgba(155, 212, 255, ${b.alpha})`;
        const g = ctx!.createRadialGradient(b.x - b.r * 0.32, b.y - b.r * 0.32, 0.2, b.x, b.y, b.r);
        g.addColorStop(0, "rgba(248, 252, 255, 0.6)");
        g.addColorStop(0.55, tint);
        g.addColorStop(1, "rgba(120, 168, 230, 0)");
        ctx!.fillStyle = g;
        ctx!.beginPath();
        ctx!.arc(b.x, b.y, b.r * 1.15, 0, Math.PI * 2);
        ctx!.fill();
      }

      // 3. Occasional gentle ripples near the lower dusk horizon
      if (!reduceMotion && ripples.length < 5 && Math.random() < dt * 0.95) {
        ripples.push({
          x: Math.random() * width,
          y: height * (0.68 + Math.random() * 0.3),
          r: 4,
          maxR: 38 + Math.random() * 44,
          alpha: 0.16
        });
      }

      for (let i = ripples.length - 1; i >= 0; i--) {
        const rp = ripples[i];
        rp.r += 26 * dt;
        rp.alpha = 0.16 * (1 - rp.r / rp.maxR);
        if (rp.r >= rp.maxR || rp.alpha <= 0.004) {
          ripples.splice(i, 1);
          continue;
        }
        ctx!.strokeStyle = `rgba(165, 208, 255, ${rp.alpha})`;
        ctx!.lineWidth = 1;
        ctx!.beginPath();
        ctx!.ellipse(rp.x, rp.y, rp.r, rp.r * 0.32, 0, 0, Math.PI * 2);
        ctx!.stroke();
      }
    }

    function frame(ts: number) {
      const dt = Math.min(0.05, Math.max(0.001, (ts - lastTs) / 1000));
      lastTs = ts;
      drawStaticOrStep(dt);
      if (!reduceMotion) {
        rafId = requestAnimationFrame(frame);
      }
    }

    resize();
    window.addEventListener("resize", resize);
    rafId = requestAnimationFrame(frame);

    return () => {
      cancelAnimationFrame(rafId);
      window.removeEventListener("resize", resize);
    };
  }, []);

  return <canvas ref={canvasRef} className="rain-canvas" aria-hidden="true" />;
}
