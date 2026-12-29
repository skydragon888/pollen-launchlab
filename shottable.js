// The table of all shots, with the same tags as the shot list (see TAG_CSS in review.py). outbox.js comes before this file.
export default function ({ data, parentElement }) {
  (parentElement.launchlabTable ||= new ShotTable(parentElement)).update(data);
}

class ShotTable {
  constructor(root) {
    this.head = root.querySelector("thead tr");
    this.body = root.querySelector("tbody");
    this.tip = root.querySelector(".tip");
    this.by = null;  // {name, down}: the sorted column, or null for the order of the shots
    root.querySelector(".scroll").addEventListener("scroll", () => this.hide());
  }

  update(d) {
    const drawn = JSON.stringify(d);
    if (drawn === this.drawn) return;
    this.drawn = drawn;
    this.d = d;
    this.draw();
  }

  draw() {
    const { columns, rows } = this.d, at = columns.findIndex((c) => c.name === this.by?.name);
    this.hide();
    this.head.replaceChildren(...columns.map((c, i) => this.title(c, i === at)));
    const list = [...rows];
    if (at >= 0) list.sort((a, b) => this.compare(a[at].sort, b[at].sort));
    this.body.replaceChildren(...list.map((row) => {
      const line = make("tr");
      line.append(...row.map((cell, i) => {
        const box = make("td", columns[i].kind, cell.tags ? undefined : cell.text);
        if (cell.tags) { const tags = make("span", "tags"); tags.append(...pills(cell.tags)); box.append(tags); }
        return box;
      }));
      return line;
    }));
  }

  compare(a, b) {  // empty cells stay last
    if (a === null || b === null) return (a === null) - (b === null);
    return (a < b ? -1 : a > b ? 1 : 0) * (this.by.down ? -1 : 1);
  }

  title(c, sorted) {
    const cell = make("th", c.kind), button = make("button", "", c.name);
    cell.setAttribute("aria-sort", !sorted ? "none" : this.by.down ? "descending" : "ascending");
    button.type = "button";
    button.append(make("span", "arrow", !sorted ? "" : this.by.down ? " ↓" : " ↑"));
    button.onclick = () => {  // up, down, then back to the order of the shots
      this.by = !sorted ? { name: c.name, down: false } : this.by.down ? null : { name: c.name, down: true };
      this.draw();
      [...this.head.querySelectorAll("button")].find((b) => b.firstChild.data === c.name)?.focus();
    };
    cell.append(button);
    if (c.help) {
      const mark = make("span", "help", "?");
      mark.tabIndex = 0;
      mark.setAttribute("aria-label", c.help);
      mark.onpointerenter = mark.onfocus = () => this.show(mark, c.help);
      mark.onpointerleave = mark.onblur = () => this.hide();
      cell.append(mark);
    }
    return cell;
  }

  show(mark, words) {
    const r = mark.getBoundingClientRect();
    this.tip.textContent = words;
    this.tip.showPopover();
    this.tip.style.left = `${Math.max(8, Math.min(r.left, innerWidth - this.tip.offsetWidth - 8))}px`;
    this.tip.style.top = `${r.bottom + 6}px`;
  }

  hide() { if (this.tip.matches(":popover-open")) this.tip.hidePopover(); }
}
