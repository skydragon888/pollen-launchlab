// Online only: shows how much of a video was sent, and says what to do if it is too big. Streamlit shows neither.
const LARGE = 1 << 20; // smaller files, such as projects, are there at once

function watchRequests() {
  if (window.launchlabUploads) return window.launchlabUploads;
  const news = (window.launchlabUploads = new EventTarget());
  const send = XMLHttpRequest.prototype.send;
  XMLHttpRequest.prototype.send = function (body) {
    const file = body instanceof FormData ? [...body.values()].find((v) => v instanceof File) : null;
    if (file && file.size > LARGE) {
      const tell = (share, there = false) => news.dispatchEvent(new CustomEvent("share", { detail: { share, there } }));
      tell(0);
      this.upload.addEventListener("progress", (e) => e.lengthComputable && tell(e.loaded / e.total));
      this.addEventListener("loadend", () => (this.status >= 200 && this.status < 300 ? tell(1, true) : tell(null)));
    }
    return send.call(this, body);
  };
  return news;
}

export default function ({ data, parentElement }) {
  const get = (name) => parentElement.querySelector(`.up-${name}`);
  const box = get("box"), words = get("words"), bar = get("bar"), fill = get("fill"), large = get("large");
  const news = watchRequests();
  large.textContent = data.too_large;
  const show = (e) => {
    const { share, there } = e.detail;
    box.hidden = share === null;
    if (share === null) return;
    const percent = Math.floor(share * 100);
    words.textContent = there ? "Getting your video ready…" : share < 1 ? `Uploading: ${percent}%` : "Uploading: 100% sent, waiting for the server to have all of it…";
    bar.setAttribute("aria-valuenow", percent);
    fill.style.width = `${percent}%`;
  };
  const check = (e) => {
    const input = e.target;
    const files = e.type === "drop" ? e.dataTransfer?.files : input.files;
    if (!files?.length || !e.composedPath().some((x) => x.classList?.contains("st-key-video_upload"))) return;
    large.hidden = files[0].size <= data.most;
    if (large.hidden || e.type === "drop") return;
    e.stopImmediatePropagation(); // Streamlit would add a message of its own
    input.value = "";
  };
  news.addEventListener("share", show);
  window.addEventListener("change", check, true);
  window.addEventListener("drop", check, true);
  return () => {
    news.removeEventListener("share", show);
    window.removeEventListener("change", check, true);
    window.removeEventListener("drop", check, true);
  };
}
