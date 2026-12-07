const $ = (id) => document.getElementById(id);
const text = $("text"), songsEl = $("songs"), singBtn = $("sing"), errorEl = $("error");
const compose = $("compose"), player = $("player"), audio = $("audio"), lyrics = $("lyrics");
let selected = null;
let current = null;

function updateButton() {
  $("count").textContent = text.value.length;
  singBtn.disabled = !text.value.trim() || !selected || singBtn.classList.contains("busy");
}

async function loadSongs() {
  const res = await fetch("/api/songs");
  const songs = await res.json();
  songsEl.innerHTML = "";
  songs.forEach((s, i) => {
    const b = document.createElement("button");
    b.className = "song";
    b.type = "button";
    b.setAttribute("role", "radio");
    b.dataset.id = s.id;
    b.innerHTML = `<span class="t"></span><span class="d"></span>${s.kind === "custom" ? '<span class="k">your track</span>' : ""}`;
    b.querySelector(".t").textContent = s.title;
    b.querySelector(".d").textContent = s.description;
    b.onclick = () => select(s.id);
    songsEl.appendChild(b);
    if (i === 0) select(s.id);
  });
}

function select(id) {
  selected = id;
  songsEl.querySelectorAll(".song").forEach((b) => b.setAttribute("aria-checked", String(b.dataset.id === id)));
  updateButton();
}

function showError(msg) {
  errorEl.textContent = msg;
  errorEl.hidden = !msg;
}

function show(d, autoplay) {
  current = d;
  $("from").textContent = `“${d.song_title}”`;
  lyrics.innerHTML = "";
  // one span per word of the message; repeats of the message reuse the same spans
  d.tokens.forEach((w) => {
    const span = document.createElement("span");
    span.textContent = w;
    lyrics.appendChild(span);
  });
  audio.src = d.audio;
  $("download").href = d.audio;
  $("download").setAttribute("download", `ditty-${d.id}.mp3`);
  compose.hidden = true;
  player.hidden = false;
  if (autoplay) audio.play().catch(() => {});
}

audio.addEventListener("timeupdate", () => {
  if (!current) return;
  const t = audio.currentTime;
  const spans = lyrics.querySelectorAll("span");
  const n = spans.length;
  let idx = -1;
  current.words.forEach((w, i) => { if (t >= w.start - 0.05) idx = i; });
  spans.forEach((s, i) => {
    const pos = idx < 0 ? -1 : idx % n;
    s.classList.toggle("now", i === pos && t <= current.words[idx].end + 0.25);
    s.classList.toggle("sung", idx >= 0 && (i < pos || idx >= n));
  });
});

singBtn.onclick = async () => {
  showError("");
  singBtn.classList.add("busy");
  singBtn.textContent = "Warming up the vocal cords…";
  updateButton();
  try {
    const res = await fetch("/api/sing", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ text: text.value.trim(), song: selected }),
    });
    const data = await res.json();
    if (!res.ok) throw new Error(data.detail?.[0]?.msg || data.detail || "Something went wrong.");
    history.pushState({}, "", data.share);
    show(data, true);
  } catch (e) {
    showError(e.message);
  } finally {
    singBtn.classList.remove("busy");
    singBtn.textContent = "Sing it ♪";
    updateButton();
  }
};

$("share").onclick = async () => {
  const url = location.origin + current.share;
  if (navigator.share) {
    try { await navigator.share({ title: "A ditty for you", url }); return; } catch (_) {}
  }
  await navigator.clipboard.writeText(url);
  $("copied").hidden = false;
  setTimeout(() => ($("copied").hidden = true), 2000);
};

$("again").onclick = () => {
  audio.pause();
  history.pushState({}, "", "/");
  player.hidden = true;
  compose.hidden = false;
  text.focus();
};

text.addEventListener("input", updateButton);

(async () => {
  await loadSongs();
  if (window.SHARED_DITTY) {
    const res = await fetch(`/api/ditty/${window.SHARED_DITTY}`);
    if (res.ok) {
      const d = await res.json();
      text.value = d.text;
      select(d.song);
      show(d, false);
    }
  }
  updateButton();
})();
