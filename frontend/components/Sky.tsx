"use client";
import { useEffect, useRef } from "react";

// Paint the filaments once per resize. Only the composited layer moves.
export default function Sky() {
  const ref = useRef<HTMLCanvasElement>(null);
  useEffect(() => {
    const canvas = ref.current!;
    const ctx = canvas.getContext("2d");
    if (!ctx) return;
    function draw() {
      const w = canvas.clientWidth,
        h = canvas.clientHeight;
      const scale = Math.min(2, devicePixelRatio);
      canvas.width = w * scale;
      canvas.height = h * scale;
      const c = ctx!;
      c.scale(scale, scale);
      let seed = 275;
      const random = () => (seed = (seed * 16807) % 2147483647) / 2147483647;
      c.globalCompositeOperation = "lighter";
      for (let i = 0; i < (w * h) / 2100; i++) {
        const x = random() * w,
          y = random() * h,
          r = random() ** 4 * 1.1 + 0.25;
        c.fillStyle = "rgba(199,183,255," + (0.14 + random() * 0.64) + ")";
        c.beginPath();
        c.arc(x, y, r, 0, Math.PI * 2);
        c.fill();
        if (r > 1.25) {
          c.fillRect(x - 0.35, y - 3, 0.7, 6);
          c.fillRect(x - 3, y - 0.35, 6, 0.7);
        }
      }
      for (const right of [false, true]) {
        c.save();
        if (right) {
          c.translate(w, 0);
          c.scale(-1, 1);
        }
        c.scale(w / 1440, Math.min(h / 860, w / 900));
        const mid = h / 2 / Math.min(h / 860, w / 900);
        c.translate(0, mid);
        const grad = c.createLinearGradient(0, 0, 650, 0);
        grad.addColorStop(0, right ? "#974cff" : "#603cff");
        grad.addColorStop(0.25, right ? "#ce73ff" : "#a16aff");
        grad.addColorStop(0.59, "#6733eacc");
        grad.addColorStop(1, "#4513aa00");
        c.strokeStyle = grad;
        for (let layer = 0; layer < 2; layer++) {
          for (let i = 0; i < 88; i++) {
            const t = i / 87;
            c.beginPath();
            if (!layer) {
              c.moveTo(-20, (right ? 115 : -110) + t * 155);
              if (right)
                c.bezierCurveTo(
                  150,
                  -255 + t * 95,
                  252,
                  127 - t * 310,
                  690,
                  45,
                );
              else
                c.bezierCurveTo(
                  188,
                  -55 + t * 265,
                  240,
                  240 - t * 280,
                  690,
                  35,
                );
            } else {
              c.moveTo(-20, (right ? -55 : 195) + t * 110);
              if (right)
                c.bezierCurveTo(
                  175,
                  142 - t * 254,
                  254,
                  -248 + t * 304,
                  660,
                  12,
                );
              else
                c.bezierCurveTo(
                  176,
                  -188 + t * 110,
                  290,
                  214 - t * 200,
                  652,
                  60,
                );
            }
            c.globalAlpha = (layer ? 0.14 : 0.24) * (1 - t * 0.85);
            c.lineWidth = 0.75;
            c.stroke();
            if (i % 4 === 0) {
              c.globalAlpha = (layer ? 0.012 : 0.028) * (1 - t);
              c.lineWidth = 32;
              c.stroke();
            }
          }
        }
        c.restore();
      }
    }
    draw();
    window.addEventListener("resize", draw);
    return () => window.removeEventListener("resize", draw);
  }, []);
  return <canvas aria-hidden ref={ref} />;
}
