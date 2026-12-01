import { View, div } from "gpui-kit";
import { roomEffects } from "chatrix";

const colors = ["#fc537d", "#55c8de", "#f7be50", "#8c78ea", "#55ce97"];

function particle(name, i, seconds, width, height) {
  const color = colors[i % colors.length];
  const speed = 0.3 + i % 5 * 0.05;
  const progress = (seconds * speed + i * 0.618) % 1;
  let x = width * ((i * 0.38197) % 1);
  let y = (height + 24) * progress - 24;
  const dot = div().absolute();
  switch (name) {
    case "confetti":
      x += 16 * Math.sin(seconds * 3 + i);
      dot.w(5 + i % 4).h(4 + i % 7).bg(color);
      break;
    case "fireworks": {
      const burst = Math.floor(i / 12);
      const age = (seconds * 0.85 + burst / 3) % 1;
      const angle = i % 12 * Math.PI / 6;
      const radius = Math.min(width, height) * 0.2 * age;
      x = width * (0.22 + 0.28 * burst) + Math.cos(angle) * radius;
      y = height * (0.26 + 0.17 * burst) + Math.sin(angle) * radius + 24 * age * age;
      dot.w(5).h(5).rounded(3).bg(colors[burst]).opacity(1 - age);
      break;
    }
    case "rainfall":
      dot.w(2).h(10 + i % 7).bg("#67acca");
      break;
    case "snowfall":
      x += 18 * Math.sin(seconds + i);
      dot.w(6).h(6).rounded(3).bg("#aed6ed");
      break;
    case "spaceinvaders":
      x += 12 * Math.floor(Math.sin(seconds * 2 + i) * 2);
      dot.text_size(16).child("👾");
      break;
    case "hearts":
      y = height - y;
      dot.text_size(15 + i % 6).text_color("#ed4979").child("♥");
      break;
  }
  return dot.left(x).top(y);
}

export class Effects extends View {
  render(cx) {
    const names = roomEffects();
    const layer = div().id("chat-effects").size_full().overflow_hidden().relative()
      .on_size_change(({width, height}, cx) => {
        this.width = width; this.height = height; cx.notify();
      });
    if (!names.length) return layer;
    if (!this.frame) {
      this.frame = cx.timer.after(32, cx => { this.frame = null; cx.notify(); });
    }
    if (this.width && this.height) {
      const seconds = Date.now() / 1000;
      for (const name of names) {
        for (let i = 0; i < (name === "fireworks" ? 36 : 24); i++) {
          layer.child(particle(name, i, seconds, this.width, this.height));
        }
      }
    }
    return layer;
  }
}
