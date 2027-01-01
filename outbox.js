// Sends clicks to Python. A redraw of the page can swallow a message, so each one is sent again until Python confirms it.
class Outbox {
  constructor() { this.pending = []; this.seq = 0; this.waited = 0; this.sent = 0; }

  update(send, context, ack) {
    this.send = send;
    this.seq = Math.max(this.seq, ack);
    this.pending = this.context === context ? this.pending.filter((e) => e.seq > ack) : [];
    this.context = context;
    this.retry(300);
  }

  add(value) {
    this.pending.push({ seq: ++this.seq, value });
    this.wait = 1000;
    this.submit();
  }

  submit() {  // `sent` makes every message different, as Streamlit ignores repeats. Python skips clicks it already has.
    this.send({ context: this.context, edits: this.pending, sent: ++this.sent });
    this.retry(this.wait);
    this.wait = Math.min(this.wait * 2, 8000);
  }

  retry(after) {
    clearTimeout(this.again);
    if (!this.pending.length) return;
    this.wait ||= 1000;
    this.again = setTimeout(() => {
      const busy = document.querySelector('[data-testid="stApp"]')?.getAttribute("data-test-script-state") !== "notRunning";
      if (busy && ++this.waited < 100) this.retry(300);
      else { this.waited = 0; this.submit(); }
    }, after);
  }

  close() { clearTimeout(this.again); }
}

// The full address of a file that the app serves. Online, the app is not at the top of its site.
const here = (url) => url && new URL(url.replace(/^\//, ""), (window.__streamlit?.BACKEND_BASE_URL || new URL("./", window.location.href).href).replace(/\/?$/, "/")).href;

function make(tag, className, text) {
  const e = document.createElement(tag);
  if (className) e.className = className;
  if (text !== undefined) e.textContent = text;
  return e;
}

const pills = (tags) => tags.map(([text, color]) => make("span", `tag ${color}`, text));

function loadPlotly(url) {  // once for the page. It comes from this computer, so it works without the internet
  return (window.launchlabPlotly ||= fetch(here(url)).then((r) => (r.ok ? r.text() : Promise.reject(new Error(r.status)))).then((code) =>
    new Promise((done, failed) => {
      const script = document.createElement("script"), was = window.Plotly;
      script.src = URL.createObjectURL(new Blob([code], { type: "text/javascript" }));
      script.onload = () => { const mine = window.Plotly; if (was) window.Plotly = was; done(mine); };
      script.onerror = failed;
      document.head.appendChild(script);
    })).catch((e) => { window.launchlabPlotly = null; throw e; }));
}
