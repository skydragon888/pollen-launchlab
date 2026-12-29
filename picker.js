// A pick-only list whose lines can carry colored tags. outbox.js comes before this file.
export default function ({ data, parentElement, setStateValue }) {
  const view = (parentElement.launchlabPicker ||= new Picker(parentElement));
  view.update(data, (value) => setStateValue("edit", value));
  return () => {
    view.close();
    delete parentElement.launchlabPicker;
  };
}

class Picker {
  constructor(root) {
    this.button = root.querySelector("button");
    this.list = root.querySelector(".list");
    this.out = new Outbox();
    this.button.onclick = () => (this.open ? this.hide() : this.show());
    this.button.onkeydown = (e) => {
      if (!this.open && ["ArrowDown", "ArrowUp"].includes(e.key)) { e.preventDefault(); this.show(); }
    };
    this.list.onkeydown = (e) => this.key(e);
    this.outside = (e) => { if (this.open && !e.composedPath().includes(this.list) && !e.composedPath().includes(this.button)) this.hide(); };
    this.scrolled = (e) => { if (this.open && !e.composedPath().includes(this.list)) this.place(); };
    window.addEventListener("pointerdown", this.outside, true);
    window.addEventListener("scroll", this.scrolled, true);
    window.addEventListener("resize", this.scrolled);
  }

  close() {
    this.out.close();
    window.removeEventListener("pointerdown", this.outside, true);
    window.removeEventListener("scroll", this.scrolled, true);
    window.removeEventListener("resize", this.scrolled);
  }

  update(d, send) {
    this.out.update(send, d.context, d.ack);
    const waiting = this.out.pending.at(-1);
    this.value = waiting ? waiting.value : d.value;
    this.d = d;
    const drawn = JSON.stringify([d.options, this.value]);
    if (drawn === this.drawn) return;
    this.drawn = drawn;
    const at = this.open ? this.at : null;
    this.list.replaceChildren(...d.options.map((o, i) => {
      const line = this.line(o, "div");
      line.setAttribute("role", "option");
      line.setAttribute("aria-selected", o.value === this.value);
      line.tabIndex = -1;
      line.onclick = () => this.choose(o);
      line.onpointermove = () => { if (this.at !== i) this.focus(i, false); };
      return line;
    }));
    this.head();
    if (at !== null) this.focus(Math.min(at, d.options.length - 1));
  }

  line(o, tag) {
    const line = make(tag, "line");
    const [level, ...others] = pills(o.tags), first = make("span", "level");  // a fixed width, so that the tags line up
    if (level) first.append(level);
    line.append(make("span", "name", o.name), first, ...others);
    return line;
  }

  head() {
    const o = this.d.options.find((x) => x.value === this.value) || this.d.options[0];
    this.button.replaceChildren(this.line(o, "span"), make("span", "arrow"));
    this.button.setAttribute("aria-label", [this.d.label, o.name, ...o.tags.map((t) => t[0])].join(", "));
  }

  choose(o) {
    this.hide();
    this.button.focus();
    if (o.value === this.value) return;
    this.value = o.value;
    [...this.list.children].forEach((e, i) => e.setAttribute("aria-selected", this.d.options[i].value === o.value));
    this.drawn = null;
    this.head();
    this.out.add(o.value);
  }

  show() {
    this.open = true;
    this.list.showPopover();
    this.button.setAttribute("aria-expanded", "true");
    this.place();
    this.focus(Math.max(0, this.d.options.findIndex((o) => o.value === this.value)));
  }

  hide() {
    this.open = false;
    this.list.hidePopover();
    this.button.setAttribute("aria-expanded", "false");
  }

  place() {  // under the button, or above it if there is more room
    const r = this.button.getBoundingClientRect(), below = innerHeight - r.bottom - 12, above = r.top - 12, up = below < 220 && above > below;
    const s = this.list.style;
    s.left = `${r.left}px`;
    s.width = `${r.width}px`;
    s.maxHeight = `${Math.min(380, up ? above : below)}px`;
    s.top = up ? "auto" : `${r.bottom + 4}px`;
    s.bottom = up ? `${innerHeight - r.top + 4}px` : "auto";
  }

  focus(i, scroll = true) {
    this.at = i;
    [...this.list.children].forEach((e, k) => e.classList.toggle("at", k === i));
    this.list.children[i]?.focus({ preventScroll: true });
    if (scroll) this.list.children[i]?.scrollIntoView({ block: "nearest" });
  }

  key(e) {
    const last = this.d.options.length - 1;
    const to = { ArrowDown: Math.min(this.at + 1, last), ArrowUp: Math.max(this.at - 1, 0), Home: 0, End: last }[e.key];
    if (to !== undefined) this.focus(to);
    else if (e.key === "Enter" || e.key === " ") this.choose(this.d.options[this.at]);
    else if (e.key === "Escape") { this.hide(); this.button.focus(); }
    else if (e.key === "Tab") return this.hide();
    else return;
    e.preventDefault();
    e.stopPropagation();
  }
}
