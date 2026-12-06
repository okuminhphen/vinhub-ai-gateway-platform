"use client";

import { useEffect, useRef } from "react";
import type { SceneLabels } from "./content";
import styles from "./flow.module.css";

type Vec = [number, number, number];

/** Ứng dụng bên trái, SmartRoute ở giữa, các mô hình bên phải. */
const APPS: Vec[] = [[-2, -0.8, 0.35], [-2, 0, -0.3], [-2, 0.8, 0.35]];
const HUB: Vec = [0, 0, 0];
const MODELS: Vec[] = [[2, -0.95, -0.3], [2, -0.32, 0.35], [2, 0.32, -0.3], [2, 0.95, 0.35]];
const FLOOR = 1.45;

/** Hai góc nhìn: bước 1 nhìn về phía ứng dụng, bước 2 nhìn toàn cảnh tới các mô hình. */
const CAMERAS = [
  { yaw: -0.45, pitch: 0.32, zoom: 1.15, cx: -0.7 },
  { yaw: 0.35, pitch: 0.28, zoom: 1, cx: 0.35 },
];

type Packet = { app: number; model: number; t: number };

const lerp = (a: number, b: number, t: number) => a + (b - a) * t;
/** Đường cong nhẹ giữa hai điểm để gói tin bay theo cung. */
const arc = (a: Vec, b: Vec, t: number, lift = 0.28): Vec => [
  lerp(a[0], b[0], t), lerp(a[1], b[1], t) - Math.sin(Math.PI * t) * lift, lerp(a[2], b[2], t),
];

/**
 * Cảnh 3D vẽ bằng canvas 2D: các gói yêu cầu chạy từ ứng dụng qua SmartRoute tới mô hình,
 * góc máy đổi theo bước đang xem. Tắt chuyển động khi người dùng bật giảm chuyển động.
 */
export function FlowScene({ step, labels }: { step: number; labels: SceneLabels }) {
  const canvas = useRef<HTMLCanvasElement>(null);
  const stepRef = useRef(step);
  const labelsRef = useRef(labels);
  const redraw = useRef<() => void>(() => {});

  useEffect(() => {
    stepRef.current = step;
    labelsRef.current = labels;
    redraw.current();
  }, [step, labels]);

  useEffect(() => {
    const el = canvas.current;
    const ctx = el?.getContext("2d");
    if (!el || !ctx) return;
    const reduce = matchMedia("(prefers-reduced-motion: reduce)").matches;

    let width = 0, height = 0, frame = 0, visible = true, last = performance.now(), clock = 0, spawn = 0;
    let pointerX = 0, pointerY = 0;
    const cam = { ...CAMERAS[0] };
    const glow = { apps: 1, models: 0.4 };
    let packets: Packet[] = [];

    const resize = () => {
      const dpr = Math.min(2, window.devicePixelRatio || 1);
      width = el.clientWidth; height = el.clientHeight;
      el.width = width * dpr; el.height = height * dpr;
      ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    };

    const project = ([x, y, z]: Vec) => {
      const wide = width > 832;
      const yaw = cam.yaw + pointerX * 0.12 + (reduce ? 0 : Math.sin(clock * 0.00025) * 0.05);
      const pitch = cam.pitch + pointerY * 0.08;
      const px = x - cam.cx * (wide ? 1 : 0.35);
      const cy = Math.cos(yaw), sy = Math.sin(yaw);
      const rx = px * cy - z * sy, rz = px * sy + z * cy;
      const cp = Math.cos(pitch), sp = Math.sin(pitch);
      const ry = y * cp - rz * sp, depth = y * sp + rz * cp;
      const unit = (wide ? Math.min(width * 0.13, height * 0.3) : Math.min(width * 0.15, height * 0.17)) * cam.zoom;
      const s = 6 / (6 - depth);
      // Màn rộng: chữ bên trái nên tâm cảnh lệch phải. Màn hẹp: cảnh nằm giữa thanh menu và thẻ chữ.
      const ox = wide ? width * 0.64 : width / 2, oy = wide ? height / 2 : height * 0.45;
      return { x: ox + rx * unit * s, y: oy + ry * unit * s, z: depth, s, unit };
    };

    const node = (pos: Vec, radius: number, [cr, cg, cb]: [number, number, number], strength: number, label: string, below = true) => {
      const p = project(pos);
      const r = radius * p.unit * p.s;
      const halo = ctx.createRadialGradient(p.x, p.y, r * 0.2, p.x, p.y, r * 3.2);
      halo.addColorStop(0, `rgba(${cr},${cg},${cb},${0.35 * strength})`);
      halo.addColorStop(1, `rgba(${cr},${cg},${cb},0)`);
      ctx.fillStyle = halo;
      ctx.beginPath(); ctx.arc(p.x, p.y, r * 3.2, 0, Math.PI * 2); ctx.fill();
      const body = ctx.createRadialGradient(p.x - r * 0.35, p.y - r * 0.4, r * 0.1, p.x, p.y, r);
      body.addColorStop(0, `rgba(255,255,255,${0.35 + 0.55 * strength})`);
      body.addColorStop(0.45, `rgba(${cr},${cg},${cb},${0.45 + 0.55 * strength})`);
      body.addColorStop(1, `rgba(${Math.round(cr * 0.35)},${Math.round(cg * 0.35)},${Math.round(cb * 0.45)},${0.6 + 0.4 * strength})`);
      ctx.fillStyle = body;
      ctx.beginPath(); ctx.arc(p.x, p.y, r, 0, Math.PI * 2); ctx.fill();
      ctx.font = `600 ${Math.max(11, Math.min(14, 12 * p.s))}px system-ui, sans-serif`;
      ctx.textAlign = "center";
      ctx.fillStyle = `rgba(241,239,255,${0.35 + 0.65 * strength})`;
      ctx.fillText(label, p.x, below ? p.y + r + 18 : p.y - r - 10);
    };

    const line = (a: Vec, b: Vec, alpha: number, color: string) => {
      ctx.strokeStyle = `rgba(${color},${alpha})`;
      ctx.lineWidth = 1.2;
      ctx.beginPath();
      for (let k = 0; k <= 20; k++) {
        const q = project(arc(a, b, k / 20, 0.12));
        if (k) ctx.lineTo(q.x, q.y); else ctx.moveTo(q.x, q.y);
      }
      ctx.stroke();
    };

    /** Vòng tròn quanh lõi SmartRoute, xoay chậm. */
    const ring = (radius: number, tiltA: number, tiltB: number, alpha: number, color: string) => {
      ctx.strokeStyle = `rgba(${color},${alpha})`;
      ctx.lineWidth = 1.3;
      ctx.beginPath();
      for (let k = 0; k <= 64; k++) {
        const a = (k / 64) * Math.PI * 2;
        let x = Math.cos(a) * radius, y = Math.sin(a) * radius, z = 0;
        const y1 = y * Math.cos(tiltA) - z * Math.sin(tiltA); z = y * Math.sin(tiltA) + z * Math.cos(tiltA); y = y1;
        const x1 = x * Math.cos(tiltB) + z * Math.sin(tiltB); z = -x * Math.sin(tiltB) + z * Math.cos(tiltB); x = x1;
        const q = project([HUB[0] + x, HUB[1] + y, HUB[2] + z]);
        if (k) ctx.lineTo(q.x, q.y); else ctx.moveTo(q.x, q.y);
      }
      ctx.stroke();
    };

    const update = (dt: number, s: number) => {
      const target = CAMERAS[s];
      const ease = reduce ? 1 : 1 - Math.pow(0.0025, dt / 1000);
      cam.yaw = lerp(cam.yaw, target.yaw, ease);
      cam.pitch = lerp(cam.pitch, target.pitch, ease);
      cam.zoom = lerp(cam.zoom, target.zoom, ease);
      cam.cx = lerp(cam.cx, target.cx, ease);
      glow.apps = lerp(glow.apps, s === 0 ? 1 : 0.6, ease);
      glow.models = lerp(glow.models, s === 1 ? 1 : 0.4, ease);
      if (reduce) return;
      spawn -= dt;
      if (spawn <= 0) {
        spawn = 380;
        packets.push({ app: Math.floor(Math.random() * APPS.length), model: Math.floor(Math.random() * MODELS.length), t: 0 });
      }
      // Bước 1 gói tin dừng ở SmartRoute; bước 2 đi tiếp tới mô hình.
      packets = packets.filter((p) => (p.t += dt / 1500) < (s === 0 ? 1 : 2));
    };

    const draw = () => {
      const names = labelsRef.current;
      ctx.clearRect(0, 0, width, height);
      ctx.lineWidth = 1;
      ctx.strokeStyle = "rgba(139,108,240,0.11)";
      for (let i = -6; i <= 6; i++) {
        const a = project([i * 0.5, FLOOR, -2.2]), b = project([i * 0.5, FLOOR, 2.2]);
        ctx.beginPath(); ctx.moveTo(a.x, a.y); ctx.lineTo(b.x, b.y); ctx.stroke();
      }
      for (let k = -4; k <= 4; k++) {
        const a = project([-3, FLOOR, k * 0.55]), b = project([3, FLOOR, k * 0.55]);
        ctx.beginPath(); ctx.moveTo(a.x, a.y); ctx.lineTo(b.x, b.y); ctx.stroke();
      }
      APPS.forEach((a) => line(a, HUB, 0.12 + 0.3 * glow.apps, "167,139,250"));
      MODELS.forEach((m) => line(HUB, m, 0.08 + 0.3 * glow.models, "103,232,249"));

      const items: { z: number; paint: () => void }[] = [];
      APPS.forEach((a, i) => items.push({ z: project(a).z, paint: () => node(a, 0.16, [34, 211, 238], glow.apps, names.apps[i]) }));
      MODELS.forEach((m, i) => items.push({ z: project(m).z, paint: () => node(m, 0.15, [167, 139, 250], glow.models, names.models[i]) }));
      items.push({
        z: project(HUB).z,
        paint: () => {
          const spin = clock * 0.0006;
          ring(0.42, 1.1, spin, 0.6, "167,139,250");
          ring(0.42, -0.6, -spin * 1.3, 0.5, "103,232,249");
          ring(0.42, 0.2, spin * 0.8 + 1, 0.4, "240,171,252");
          node(HUB, 0.26, [139, 108, 240], 1, names.hub, false);
        },
      });
      items.sort((a, b) => a.z - b.z).forEach((item) => item.paint());

      for (const packet of packets) {
        const pos = packet.t < 1 ? arc(APPS[packet.app], HUB, packet.t) : arc(HUB, MODELS[packet.model], packet.t - 1);
        const color = packet.t < 1 ? "103,232,249" : "196,181,253";
        const p = project(pos);
        const r = Math.max(2, 0.045 * p.unit * p.s);
        const halo = ctx.createRadialGradient(p.x, p.y, 0, p.x, p.y, r * 4);
        halo.addColorStop(0, `rgba(${color},0.75)`);
        halo.addColorStop(1, `rgba(${color},0)`);
        ctx.fillStyle = halo;
        ctx.beginPath(); ctx.arc(p.x, p.y, r * 4, 0, Math.PI * 2); ctx.fill();
        ctx.fillStyle = "#fff";
        ctx.beginPath(); ctx.arc(p.x, p.y, r * 0.7, 0, Math.PI * 2); ctx.fill();
      }
    };

    const loop = (now: number) => {
      const dt = Math.min(64, now - last); last = now; clock += dt;
      update(dt, stepRef.current);
      draw();
      if (visible && !reduce) frame = requestAnimationFrame(loop);
    };
    redraw.current = () => { if (reduce) { update(16, stepRef.current); draw(); } };

    const onPointer = (event: PointerEvent) => {
      pointerX = event.clientX / window.innerWidth - 0.5;
      pointerY = event.clientY / window.innerHeight - 0.5;
    };
    const observer = new IntersectionObserver(([entry]) => {
      visible = entry.isIntersecting;
      cancelAnimationFrame(frame);
      if (visible) { last = performance.now(); frame = requestAnimationFrame(loop); }
    });
    const onResize = () => { resize(); if (reduce) draw(); };
    resize();
    observer.observe(el);
    window.addEventListener("resize", onResize);
    if (!reduce) window.addEventListener("pointermove", onPointer, { passive: true });
    frame = requestAnimationFrame(loop);
    return () => {
      cancelAnimationFrame(frame);
      observer.disconnect();
      window.removeEventListener("resize", onResize);
      window.removeEventListener("pointermove", onPointer);
      redraw.current = () => {};
    };
  }, []);

  return <canvas ref={canvas} className={styles.scene} aria-hidden="true" />;
}
