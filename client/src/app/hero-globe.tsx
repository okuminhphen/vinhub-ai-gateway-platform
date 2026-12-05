"use client";

import { useEffect, useRef } from "react";
import styles from "./landing.module.css";

/**
 * Quả cầu mạng lưới 3D vẽ bằng canvas 2D (không cần thư viện): các điểm phân bố đều trên mặt cầu,
 * điểm gần nhau nối bằng đường mờ, vài "request" chạy dọc cung giữa hai điểm. Xoay chậm theo thời gian
 * và nghiêng theo chuột. Tắt chuyển động khi người dùng bật giảm chuyển động; dừng vẽ khi khuất màn hình.
 */
export function HeroGlobe() {
  const canvas = useRef<HTMLCanvasElement>(null);

  useEffect(() => {
    const el = canvas.current;
    const ctx = el?.getContext("2d");
    if (!el || !ctx) return;
    const reduce = matchMedia("(prefers-reduced-motion: reduce)").matches;

    const N = 260;
    const golden = Math.PI * (3 - Math.sqrt(5));
    const points = Array.from({ length: N }, (_, i) => {
      const y = 1 - (i / (N - 1)) * 2;
      const r = Math.sqrt(1 - y * y);
      return [Math.cos(golden * i) * r, y, Math.sin(golden * i) * r] as const;
    });
    // Cặp điểm gần nhau để vẽ lưới
    const links: [number, number][] = [];
    for (let a = 0; a < N; a++) for (let b = a + 1; b < N; b++) {
      const [x1, y1, z1] = points[a], [x2, y2, z2] = points[b];
      if ((x1 - x2) ** 2 + (y1 - y2) ** 2 + (z1 - z2) ** 2 < 0.045) links.push([a, b]);
    }
    const arcs = Array.from({ length: 7 }, (_, i) => ({ from: (i * 37) % N, to: (i * 89 + 120) % N, t: i / 7 }));

    let width = 0, height = 0, dpr = 1, frame = 0, visible = true;
    let tiltX = 0, tiltY = 0, targetX = 0, targetY = 0, angle = 0, last = performance.now();
    const resize = () => {
      dpr = Math.min(2, window.devicePixelRatio || 1);
      width = el.clientWidth; height = el.clientHeight;
      el.width = width * dpr; el.height = height * dpr;
      ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    };
    const project = ([x, y, z]: readonly [number, number, number]) => {
      const cy = Math.cos(angle), sy = Math.sin(angle);
      let px = x * cy + z * sy, pz = -x * sy + z * cy;
      const cx = Math.cos(tiltX), sx = Math.sin(tiltX);
      const py = y * cx - pz * sx; pz = y * sx + pz * cx;
      const cz = Math.cos(tiltY), sz = Math.sin(tiltY);
      const qx = px * cz - py * sz, qy = px * sz + py * cz; px = qx;
      const radius = Math.min(width, height) * 0.36, depth = 3.6, scale = depth / (depth - pz);
      return { x: width / 2 + px * radius * scale, y: height / 2 + qy * radius * scale, z: pz, s: scale };
    };
    const draw = (now: number) => {
      const dt = Math.min(64, now - last); last = now;
      if (!reduce) angle += dt * 0.00012;
      tiltX += (targetX - tiltX) * 0.05; tiltY += (targetY - tiltY) * 0.05;
      ctx.clearRect(0, 0, width, height);
      const p = points.map(project);
      ctx.lineWidth = 0.6;
      for (const [a, b] of links) {
        const z = (p[a].z + p[b].z) / 2;
        ctx.strokeStyle = `rgba(167,139,250,${0.05 + Math.max(0, z) * 0.22})`;
        ctx.beginPath(); ctx.moveTo(p[a].x, p[a].y); ctx.lineTo(p[b].x, p[b].y); ctx.stroke();
      }
      for (const q of p) {
        const front = (q.z + 1) / 2;
        ctx.fillStyle = `rgba(${Math.round(103 + 64 * (1 - front))},${Math.round(232 - 90 * (1 - front))},249,${0.15 + front * 0.75})`;
        ctx.beginPath(); ctx.arc(q.x, q.y, 0.6 + front * 1.6 * q.s, 0, Math.PI * 2); ctx.fill();
      }
      // Các request chạy theo cung lớn giữa hai điểm
      for (const arc of arcs) {
        if (!reduce) arc.t = (arc.t + dt * 0.00035) % 1;
        const [a, b] = [points[arc.from], points[arc.to]];
        const steps = 24, head = arc.t;
        ctx.beginPath();
        for (let k = 0; k <= steps; k++) {
          const u = head * (k / steps);
          const v = [a[0] + (b[0] - a[0]) * u, a[1] + (b[1] - a[1]) * u, a[2] + (b[2] - a[2]) * u];
          const len = Math.hypot(v[0], v[1], v[2]) || 1, lift = 1 + Math.sin(Math.PI * u) * 0.25;
          const q = project([(v[0] / len) * lift, (v[1] / len) * lift, (v[2] / len) * lift]);
          if (k === 0) ctx.moveTo(q.x, q.y); else ctx.lineTo(q.x, q.y);
          if (k === steps) {
            ctx.strokeStyle = "rgba(240,171,252,.55)"; ctx.lineWidth = 1.4; ctx.stroke();
            ctx.fillStyle = "#f0abfc"; ctx.beginPath(); ctx.arc(q.x, q.y, 2.6, 0, Math.PI * 2); ctx.fill();
          }
        }
      }
      if (visible && !reduce) frame = requestAnimationFrame(draw);
    };

    const onPointer = (event: PointerEvent) => {
      targetX = ((event.clientY / window.innerHeight) - 0.5) * 0.5;
      targetY = ((event.clientX / window.innerWidth) - 0.5) * 0.3;
    };
    const observer = new IntersectionObserver(([entry]) => {
      visible = entry.isIntersecting;
      cancelAnimationFrame(frame);
      if (visible) { last = performance.now(); frame = requestAnimationFrame(draw); }
    });
    resize();
    observer.observe(el);
    window.addEventListener("resize", resize);
    if (!reduce) window.addEventListener("pointermove", onPointer, { passive: true });
    frame = requestAnimationFrame(draw);
    return () => {
      cancelAnimationFrame(frame);
      observer.disconnect();
      window.removeEventListener("resize", resize);
      window.removeEventListener("pointermove", onPointer);
    };
  }, []);

  return <canvas ref={canvas} className={styles.globe} aria-hidden="true" />;
}
