// The suggested frames under the slider of step 3. A click anywhere near a mark goes to its frame. outbox.js comes first.
const NEAR = 24;  // screen pixels

export default function ({ data, parentElement, setStateValue }) {
  const view = (parentElement.launchlabMarks ||= new Marks(parentElement));
  view.update(data, (value) => setStateValue("edit", value));
  return () => {
    view.out.close();
    delete parentElement.launchlabMarks;
  };
}

class Marks {
  constructor(root) {
    this.strip = root.querySelector(".strip");
    this.out = new Outbox();
    this.strip.onpointermove = (e) => this.over(this.near(e));
    this.strip.onpointerleave = () => this.over(null);
    this.strip.onclick = (e) => {
      const b = e.detail ? this.near(e) : e.target.closest("button");  // 0 clicks: a key
      if (b) this.pick(Number(b.value));
    };
  }

  near(e) {  // marks can be closer together than a finger or a mouse is exact
    let best = null, least = NEAR;
    for (const b of this.strip.children) {
      const r = b.getBoundingClientRect(), d = Math.abs(e.clientX - r.left - r.width / 2);
      if (d < least) { least = d; best = b; }
    }
    return best;
  }

  over(mark) {
    for (const b of this.strip.children) b.classList.toggle("over", b === mark);
    this.strip.style.cursor = mark ? "pointer" : "";
  }

  pick(frame) {
    this.show(frame);
    this.out.add(frame);
  }

  show(frame) {
    for (const b of this.strip.children) {
      const on = Number(b.value) === frame;
      b.classList.toggle("on", on);
      if (on) b.setAttribute("aria-current", "true"); else b.removeAttribute("aria-current");
    }
  }

  update(d, send) {
    this.out.update(send, d.context, d.ack);
    const list = JSON.stringify(d.frames);
    if (list !== this.list) {
      this.list = list;
      this.strip.replaceChildren(...d.frames.map((f, i) => {
        const b = Object.assign(make("button"), { type: "button", value: f, title: `Suggestion ${i + 1}: Frame ${f}` });
        b.setAttribute("aria-label", b.title);
        b.style.left = `${((f - 1) / Math.max(1, d.last - 1)) * 100}%`;
        return b;
      }));
    }
    if (!this.out.pending.length) this.show(d.now);
  }
}
